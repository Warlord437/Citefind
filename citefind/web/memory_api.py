"""HTTP API for agent memory, mounted at /memory by the web server.

Each agent gets its own URL, and the agent's name comes from the URL, never
from the request body. A model connected through one URL can only read and
change that agent's notes:

    http://127.0.0.1:8000/memory                     the default agent
    http://127.0.0.1:8000/memory/agent/research-bot  the agent "research-bot"

Every such URL is a complete OpenAPI tool server (its schema is at
``<url>/openapi.json``), so tools like Open WebUI can add it directly. Other
clients can fetch tool definitions from ``<url>/tools?format=openai`` (or
``anthropic``) and send the model's tool calls to ``<url>/call``.

Set ``memory.api_key`` in config.yaml, or the CITEFIND_API_KEY environment variable,
to require ``Authorization: Bearer <key>`` on every memory request.
"""

from __future__ import annotations

import hmac
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, Field

from citefind import __version__
from citefind.config import get_config
from citefind.memory import MemoryRequestError, check_namespace, get_memory_store
from citefind.memory_tools import (NOTES_OFF, LocalFiles, Toolbox, mark_file_text, notes_allowed, system_prompt,
                                   tools_in_format)


def _config() -> Dict[str, Any]:
    return get_config()


def api_key() -> Optional[str]:
    """The key set in memory.api_key or CITEFIND_API_KEY, or None."""
    key = (_config().get("memory", {}) or {}).get("api_key")
    return str(key) if key else None


def key_matches(request: Request, key: str) -> bool:
    auth = request.headers.get("authorization", "")
    given = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    return bool(given) and hmac.compare_digest(given.encode(), key.encode())


def require_key(request: Request) -> None:
    key = api_key()
    if not key:
        return
    if not key_matches(request, key):
        raise HTTPException(status_code=401, detail="Send the memory API key as: Authorization: Bearer <key>",
                            headers={"WWW-Authenticate": "Bearer"})


class SearchBody(BaseModel):
    query: str = Field(..., description="What to look for, in plain words.")
    limit: int = Field(5, ge=1, le=20, description="Most results of each kind.")
    include_files: bool = Field(True, description="Also search the user's indexed files.")
    tags: Optional[List[str]] = Field(None, description="Only notes with at least one of these tags.")


class SaveBody(BaseModel):
    text: str = Field(..., description="The fact to remember, in one or two sentences.")
    tags: Optional[List[str]] = Field(None, description="Optional short labels.")


class ForgetBody(BaseModel):
    ids: List[str] = Field(..., description="Ids of the notes to delete.")


class CallBody(BaseModel):
    name: str
    arguments: Any = None


def build_memory_app(agent: Optional[str] = None) -> FastAPI:
    """A memory API for one agent (None means the configured default agent)."""
    config = _config()
    ns = check_namespace(agent, (config.get("memory", {}) or {}).get("default_agent") or "default")
    app = FastAPI(
        title=f"Citefind memory ({ns})",
        version=__version__,
        description=("Long-term memory for AI models: search saved notes and the user's indexed files. "
                     "Saving and forgetting notes works only when memory.allow_notes is true in config.yaml."),
        dependencies=[Depends(require_key)],
    )

    def toolbox() -> Toolbox:
        cfg = _config()
        if not (cfg.get("memory", {}) or {}).get("enabled", True):
            raise HTTPException(status_code=403, detail="Memory is turned off (memory.enabled in config.yaml).")
        return Toolbox(get_memory_store(cfg), agent=ns, files=LocalFiles(cfg), read_only=not notes_allowed(cfg))

    def writable(name: str) -> None:
        if not notes_allowed(_config()):
            raise HTTPException(status_code=403, detail=NOTES_OFF.format(name=name))

    def run(fn):
        try:
            return fn()
        except MemoryRequestError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/search", operation_id="search_memory",
              summary="Search saved notes and the user's files")
    def search_memory(body: SearchBody) -> Dict[str, Any]:
        """Search long-term memory: notes saved in earlier conversations and the user's indexed documents.
        Use it before answering anything that may depend on the user's preferences, earlier decisions or files."""
        return run(lambda: toolbox().search(body.query, body.limit, body.include_files, body.tags))

    @app.post("/save", operation_id="save_memory", summary="Save a note for later conversations")
    def save_memory(body: SaveBody) -> Dict[str, Any]:
        """Save a fact worth remembering later: a stated preference, a decision, a result.
        Never save passwords, keys or other secrets."""
        writable("save_memory")
        return run(lambda: toolbox().save(body.text, body.tags))

    @app.post("/forget", operation_id="forget_memory", summary="Delete notes by id")
    def forget_memory(body: ForgetBody) -> Dict[str, Any]:
        """Delete saved notes by the ids that search_memory or save_memory returned."""
        writable("forget_memory")
        return run(lambda: toolbox().forget(body.ids))

    @app.get("/read-file", operation_id="read_file", summary="Read an indexed file")
    def read_file(path: str = Query(..., description="A file path from search_memory results."),
                  max_chars: int = Query(20000, ge=100, le=200000)) -> Dict[str, Any]:
        """Read the text of one of the user's indexed files, using a path that search_memory returned."""
        try:
            return mark_file_text(toolbox().files.read(path, max_chars))
        except MemoryRequestError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.get("/notes", operation_id="list_memories", summary="List saved notes, newest first")
    def list_memories(limit: int = Query(50, ge=1, le=1000), offset: int = Query(0, ge=0),
                      tag: Optional[str] = Query(None, description="Only notes with this tag")) -> Dict[str, Any]:
        """The agent's saved notes, newest first."""
        tb = toolbox()
        notes = run(lambda: tb.store.list(namespace=ns, limit=limit, offset=offset, tags=[tag] if tag else None))
        return {"agent": ns, "total": tb.store.count(ns), "notes": notes}

    @app.get("/tools", include_in_schema=False)
    def tools(format: str = "openai") -> Dict[str, Any]:
        read_only = not notes_allowed(_config())
        try:
            specs = tools_in_format(format, read_only=read_only)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        return {"agent": ns, "format": format, "system_prompt": system_prompt(read_only), "tools": specs,
                "allow_notes": not read_only}

    @app.post("/call", include_in_schema=False)
    def call(body: CallBody) -> Dict[str, Any]:
        """Run one tool call exactly as the model asked for it."""
        return {"name": body.name, "result": toolbox().call(body.name, body.arguments)}

    @app.get("/agents", include_in_schema=False)
    def agents() -> Dict[str, Any]:
        return {"agents": get_memory_store(_config()).namespaces()}

    return app


class MemoryRouter:
    """ASGI app at /memory that sends /agent/<name>/... to that agent's API."""

    def __init__(self):
        self._apps: Dict[Optional[str], FastAPI] = {}

    def _app_for(self, agent: Optional[str]) -> FastAPI:
        app = self._apps.get(agent)
        if app is None:
            app = self._apps[agent] = build_memory_app(agent)
        return app

    def reset(self) -> None:
        self._apps.clear()

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return
        root = scope.get("root_path", "")
        path = scope.get("path", "")
        # Newer Starlette keeps the full path and sets root_path; older versions strip it.
        rel = path[len(root):] if root and path.startswith(root) else path
        parts = rel.split("/")
        if len(parts) >= 3 and parts[1] == "agent":
            name = parts[2]
            try:
                check_namespace(name)
            except MemoryRequestError as e:
                await _send_json(send, 400, {"detail": str(e)})
                return
            prefix = f"/agent/{name}"
            scope = dict(scope)
            scope["root_path"] = root + prefix
            if not (root and path.startswith(root)):
                scope["path"] = rel[len(prefix):] or "/"
            await self._app_for(name)(scope, receive, send)
            return
        await self._app_for(None)(scope, receive, send)


async def _send_json(send, status: int, body: Dict[str, Any]) -> None:
    import json

    data = json.dumps(body).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(data)).encode())]})
    await send({"type": "http.response.body", "body": data})


memory_router = MemoryRouter()

"""MCP server: lets AI assistants (Claude Desktop, Claude Code, Cursor and other
MCP clients) search and read your indexed files.

    local-agent mcp            # stdio, for desktop assistants

The tools are read only: they search the index, read the text of files that
are already indexed and describe the folder tree. They cannot index new
folders, change files or open anything outside the index.

When ``local-agent serve`` is already running, the tools go through its HTTP
API, because embedded vector storage can only be opened by one process.
Otherwise the index is opened directly.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

INSTRUCTIONS = (
    "Local-Agent indexes documents on this computer (PDF, Word, HTML, Markdown, text). "
    "Use search_files to find documents by meaning or keywords, read_file to read one "
    "of the results, and list_folders to see how the indexed files are organised. "
    "Paths returned by search_files can be passed to read_file."
)


def _trim_tree(node: Dict[str, Any]) -> Dict[str, Any]:
    out = {"folder": node["path"], "files": node["files"], "size_bytes": node["size"], "types": node["types"]}
    if node.get("children"):
        out["subfolders"] = [_trim_tree(c) for c in node["children"]]
    if node.get("has_more"):
        out["has_more_subfolders"] = True
    if node.get("other"):
        out["other_subfolders"] = node["other"]
    return out


class LocalBackend:
    """Opens the index in this process."""

    def __init__(self, config: Dict[str, Any]):
        from .api import SearchAPI
        from .storage import create_storage

        self.config = config
        self.api = SearchAPI(config)
        _, self.catalog = create_storage(config)

    def search(self, query: str, limit: int, filters: Dict[str, Any]) -> List[Dict[str, Any]]:
        result = self.api.run(query=query, k=max(limit, 20), per_page=limit,
                              opts={"filters": filters, "include_snippets": True})
        if result.get("error"):
            raise RuntimeError(result["error"])
        return [{"path": h.path, "score": round(h.score, 3), "file_type": h.file_type, "snippet": h.snippet}
                for h in result["items"]]

    def read(self, path: str, max_chars: int) -> Dict[str, Any]:
        if not self.catalog.is_indexed_path(path):
            raise ValueError("Not an indexed file. Use a path returned by search_files.")
        from .indexer import BFSIndexer

        text = BFSIndexer(self.config)._extract_text(path) or ""
        return {"path": path, "text": text[:max_chars], "truncated": len(text) > max_chars, "chars": len(text)}

    def folders(self, path: Optional[str], depth: int) -> Dict[str, Any]:
        from .folders import build_folder_tree

        rows = self.catalog.file_rows(under=path) if path else self.catalog.file_rows()
        return build_folder_tree(rows, start=path, max_depth=depth)

    def status(self) -> Dict[str, Any]:
        stats = self.catalog.get_file_stats()
        return {"files_indexed": stats.get("total_files", 0), "chunks_indexed": stats.get("total_chunks", 0),
                "live_updates": "not running (start `local-agent serve --watch` or `local-agent watch`)"}


class HttpBackend:
    """Talks to a running `local-agent serve`."""

    def __init__(self, base_url: str):
        self.base = base_url.rstrip("/")

    def _get(self, endpoint: str, **params) -> Dict[str, Any]:
        query = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        with urllib.request.urlopen(f"{self.base}{endpoint}?{query}", timeout=30) as r:
            return json.loads(r.read().decode())

    def _post(self, endpoint: str, body: Dict[str, Any]) -> Dict[str, Any]:
        req = urllib.request.Request(f"{self.base}{endpoint}", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode())

    def search(self, query: str, limit: int, filters: Dict[str, Any]) -> List[Dict[str, Any]]:
        body = {"query": query, "per_page": limit,
                "file_type": ",".join(filters.get("file_ext", [])) or None,
                "path_contains": filters.get("path_contains")}
        data = self._post("/api/search", body)
        if data.get("error"):
            raise RuntimeError(data["error"])
        return [{"path": h["path"], "score": round(h["score"], 3), "file_type": h["file_type"],
                 "snippet": h["snippet"]} for h in data["items"]]

    def read(self, path: str, max_chars: int) -> Dict[str, Any]:
        try:
            return self._get("/api/file-text", path=path, max_chars=max_chars)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise ValueError("Not an indexed file. Use a path returned by search_files.")
            raise

    def folders(self, path: Optional[str], depth: int) -> Dict[str, Any]:
        return self._get("/api/folders", path=path, depth=depth)["tree"]

    def status(self) -> Dict[str, Any]:
        s = self._get("/api/status")
        w = self._get("/api/watch")
        return {"files_indexed": s.get("files_indexed", 0), "chunks_indexed": s.get("chunks_indexed", 0),
                "live_updates": "on" if w.get("running") else "off", "watched_folders": w.get("roots", []),
                "recent_changes": w.get("recent_changes", [])[:20]}


def _running_server(config: Dict[str, Any]) -> Optional[str]:
    host = config["web"]["host"]
    host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    url = f"http://{host}:{config['web']['port']}"
    try:
        with urllib.request.urlopen(url + "/api/status", timeout=1.5) as r:
            data = json.loads(r.read().decode())
        if "files_indexed" in data:
            return url
    except Exception:
        pass
    return None


def make_backend(config: Dict[str, Any]):
    url = _running_server(config)
    if url:
        logger.info("Using the running local-agent server at %s", url)
        return HttpBackend(url)
    return LocalBackend(config)


def _server_class():
    try:  # mcp 2.x
        from mcp.server.mcpserver import MCPServer
        return MCPServer
    except ImportError:  # mcp 1.x
        from mcp.server.fastmcp import FastMCP
        return FastMCP


def build_server(config: Dict[str, Any], backend=None):
    from . import __version__

    Server = _server_class()
    for kwargs in ({"instructions": INSTRUCTIONS, "version": __version__}, {"instructions": INSTRUCTIONS}, {}):
        try:
            server = Server(name="local-agent", **kwargs)
            break
        except TypeError:
            continue
    state: Dict[str, Any] = {"backend": backend}

    def get_backend():
        if state["backend"] is None:
            state["backend"] = make_backend(config)
        return state["backend"]

    @server.tool()
    def search_files(query: str, limit: int = 10, file_types: str = "", folder: str = "") -> List[Dict[str, Any]]:
        """Search the user's indexed documents by meaning and keywords.

        query: what to look for, in plain words.
        limit: number of results (1 to 50).
        file_types: optional comma-separated extensions, for example "pdf,docx".
        folder: optional text that the file path must contain, for example "Taxes".
        Returns the best match per file with its path, score and a text snippet.
        """
        filters: Dict[str, Any] = {}
        exts = [e.strip() for e in file_types.split(",") if e.strip()]
        if exts:
            filters["file_ext"] = [e if e.startswith(".") else "." + e for e in exts]
        if folder.strip():
            filters["path_contains"] = folder.strip()
        return get_backend().search(query, max(1, min(limit, 50)), filters)

    @server.tool()
    def read_file(path: str, max_chars: int = 20000) -> Dict[str, Any]:
        """Read the text of an indexed file, such as a path returned by search_files.

        Only files that are already in the index can be read.
        """
        return get_backend().read(path, max(100, min(max_chars, 200000)))

    @server.tool()
    def list_folders(path: str = "", depth: int = 2) -> Dict[str, Any]:
        """Show how the indexed files are organised in folders.

        path: optional folder to start from (default: the top of everything indexed).
        depth: how many levels of subfolders to include (1 to 6).
        Each folder lists its number of files, total size and most common file types.
        """
        return _trim_tree(get_backend().folders(path.strip() or None, max(1, min(depth, 6))))

    @server.tool()
    def index_status() -> Dict[str, Any]:
        """How many files are indexed, and whether the index is kept up to date live."""
        return get_backend().status()

    return server

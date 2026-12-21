"""
FastAPI server for Citefind web UI.

Serves the search API and static frontend.
Run with: uvicorn web.server:app --reload
"""

import json
import os
import platform
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


from contextlib import asynccontextmanager

import ipaddress

from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel
from typing import Optional, List, Dict, Any

# GraphQL
from strawberry.fastapi import GraphQLRouter
from citefind.web.graphql_schema import schema

from citefind import __version__
from citefind.config import get_config


_watcher = None  # LiveIndexer when the server keeps the index up to date
_session_roots: List[str] = []  # files and folders added since the server started


def get_watcher():
    return _watcher


def start_watcher(roots: Optional[List[str]] = None):
    """Start keeping files and folders up to date.

    With ``roots``, those are indexed now and watched. Without, the watcher
    starts with what was added since the server started (after Stop and Start),
    or empty, and indexes nothing until a file or folder is added. Folders
    indexed in an earlier session stay searchable but are not read again
    until you add them.
    """
    global _watcher
    from citefind.watcher import LiveIndexer, console_progress

    if _watcher is not None:
        for r in roots or []:
            _watcher.add_root(r)
        return _watcher
    roots = list(roots) if roots else list(_session_roots)
    _watcher = LiveIndexer(roots, get_config(), on_progress=console_progress()).start(
        initial_scan=bool(roots))
    return _watcher


def stop_watcher():
    global _watcher, _session_roots
    if _watcher is not None:
        _session_roots = list(_watcher.roots)
        _watcher.stop()
        _watcher = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Warm up the embedding model so the first search is fast, start the folder
    watcher when enabled, and close storage on exit."""
    try:
        from citefind.model_loader import get_embedding_model
        model = get_embedding_model(model_name=get_config().get("embedding", {}).get("model"))
        if model:
            model.encode(["warmup"], convert_to_tensor=False)
    except Exception:
        pass
    try:
        # Open the index now: a one-time format upgrade runs here, and the
        # in-memory vector copy starts loading before the first search.
        from citefind.api import get_api
        get_api().retriever.qdrant.preload()
    except Exception:
        pass
    if get_config().get("watch", {}).get("enabled"):
        try:
            start_watcher()  # starts empty: nothing is read until you add a path
        except Exception as e:
            print(f"Folder watching is off: {e}", file=sys.stderr)
    yield
    stop_watcher()
    _session_roots.clear()
    try:
        from citefind.storage import close_storage
        close_storage()
    except Exception:
        pass
    try:
        from citefind.memory import close_memory_stores
        close_memory_stores()
    except Exception:
        pass


app = FastAPI(
    title="Citefind Search",
    description="Hybrid document search engine - semantic + lexical",
    version=__version__,
    lifespan=lifespan,
)

# The UI is served from this same app, so no CORS headers are needed. Only
# answer requests addressed to this machine, which blocks DNS rebinding
# attacks from web pages you visit. Add names to web.allowed_hosts in
# config.yaml if you serve the UI under another host name.
_allowed_hosts = ["localhost", "127.0.0.1", "[::1]", "::1", "testserver"]
_allowed_hosts += list(get_config().get("web", {}).get("allowed_hosts") or [])
app.add_middleware(TrustedHostMiddleware, allowed_hosts=_allowed_hosts)


def _is_loopback(host: str) -> bool:
    if host in ("localhost", "testclient"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


@app.middleware("http")
async def other_machines_need_the_key(request: Request, call_next):
    """Requests from other machines need the API key on every route.

    The host-name check above stops web pages from reaching the server, but a
    program on another machine can send any host name it likes. So when the
    server listens beyond this computer (web.host 0.0.0.0, Docker), requests
    that don't come from this computer must send memory.api_key, and are
    refused when no key is set. Requests from this computer are unchanged.
    """
    from citefind.web.memory_api import api_key, key_matches

    client = request.client.host if request.client else ""
    if _is_loopback(client):
        return await call_next(request)
    key = api_key()
    if not key:
        return JSONResponse(status_code=403, content={
            "detail": "Citefind only answers this computer. To allow other machines, set "
                      "memory.api_key in config.yaml (or CITEFIND_API_KEY) and send it as "
                      "Authorization: Bearer <key>."})
    if not key_matches(request, key):
        return JSONResponse(status_code=401, headers={"WWW-Authenticate": "Bearer"},
                            content={"detail": "Send the API key as: Authorization: Bearer <key>"})
    return await call_next(request)

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
# Scripts may come only from this server and the one pinned graph library.
# Inline styles stay allowed because the page uses style attributes.
CONTENT_SECURITY_POLICY = ("script-src 'self' https://unpkg.com/3d-force-graph@1.73.3/; object-src 'none'; "
                           "base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
# The API reference pages (/docs and /redoc, the memory API's own, and GraphiQL
# at /graphql) are made by FastAPI and Strawberry: they load their scripts from
# CDNs and start them with an inline script, which the policy above blocks.
# They show no file text, so they keep every rule but the script one.
API_PAGES_POLICY = "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"


def _policy_for(path: str) -> str:
    if path.endswith(("/docs", "/redoc", "/docs/oauth2-redirect")) or path.rstrip("/") == "/graphql":
        return API_PAGES_POLICY
    return CONTENT_SECURITY_POLICY


def _same_origin(origin: str, host_header: str) -> bool:
    from urllib.parse import urlsplit

    try:
        o = urlsplit(origin)
    except ValueError:
        return False
    return bool(o.scheme in ("http", "https") and o.netloc) and o.netloc.lower() == (host_header or "").lower()


@app.middleware("http")
async def no_writes_from_other_sites(request: Request, call_next):
    """A web page on another site can't make this server index, stop or change anything.

    Browsers send ``Origin`` (and ``Sec-Fetch-Site``) with every cross-site
    POST, even a bodiless form post that needs no preflight. A request that
    changes something is refused when either says it came from another site.
    Programs that send neither, such as AI apps and scripts, are not affected.
    """
    if request.method not in _SAFE_METHODS:
        site = request.headers.get("sec-fetch-site", "")
        origin = request.headers.get("origin")
        if site == "cross-site" or (origin is not None and not _same_origin(origin, request.headers.get("host", ""))):
            return JSONResponse(status_code=403, content={"detail": "Requests from other websites are not allowed."})
    response = await call_next(request)
    response.headers.setdefault("Content-Security-Policy", _policy_for(request.url.path))
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response


# GraphQL API for metrics
graphql_app = GraphQLRouter(schema, graphql_ide="graphiql")
app.include_router(graphql_app, prefix="/graphql")

# Long-term memory for AI models: /memory (default agent) and
# /memory/agent/<name>. See web/memory_api.py.
from citefind.web.memory_api import memory_router  # noqa: E402

app.mount("/memory", memory_router)


class SearchRequest(BaseModel):
    query: str
    page: int = 1
    per_page: int = 10
    file_type: Optional[str] = None
    path_contains: Optional[str] = None
    exclude_images: bool = False  # Exclude image files when searching documents only
    expand_query: bool = False
    exact_match: bool = False
    case_sensitive: bool = False


class IndexRequest(BaseModel):
    path: str


class OpenFileRequest(BaseModel):
    path: str


@app.get("/api/status")
def get_status() -> Dict[str, Any]:
    """Get system status (files indexed, Qdrant connection, etc.)."""
    try:
        from citefind.storage import create_storage

        config = get_config()
        qdrant, catalog = create_storage(config)
        stats = catalog.get_file_stats()
        point_count = qdrant.count() if qdrant.client is not None else 0

        watcher = get_watcher()
        return {
            "status": "ok",
            "version": __version__,
            "live_updates": bool(watcher and watcher.status().get("running")),
            "qdrant_connected": qdrant.client is not None,
            "qdrant_backend": qdrant.backend,
            "files_indexed": stats.get("total_files", 0),
            "chunks_indexed": stats.get("total_chunks", 0),
            "vectors_count": point_count,
        }
    except Exception as e:
        return {
            "status": "error",
            "qdrant_connected": False,
            "files_indexed": 0,
            "chunks_indexed": 0,
            "vectors_count": 0,
            "error": str(e),
        }


@app.post("/api/search")
def search(request: SearchRequest) -> Dict[str, Any]:
    """Perform hybrid search."""
    try:
        from citefind.api import run

        filters = {}
        if request.file_type:
            exts = [f".{e.strip()}" if not e.strip().startswith(".") else e.strip()
                    for e in request.file_type.split(",")]
            filters["file_ext"] = exts
        if request.exclude_images:
            filters["exclude_file_ext"] = [".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tiff", ".webp"]
        if request.path_contains:
            filters["path_contains"] = request.path_contains

        result = run(
            query=request.query,
            page=request.page,
            per_page=request.per_page,
            opts={
                "filters": filters,
                "expand_query": request.expand_query,
                "exact_match": request.exact_match,
                "case_sensitive": request.case_sensitive,
                "include_snippets": True,
            },
        )

        # Convert dataclasses to dicts for JSON
        items = []
        for hit in result.get("items", []):
            sb = hit.score_breakdown
            items.append({
                "path": hit.path,
                "score": hit.score,
                "file_type": hit.file_type,
                "snippet": hit.snippet,
                "quote": hit.quote,
                "page": hit.page_start,
                "page_end": hit.page_end,
                "citation": hit.citation,
                "title": hit.title,
                "authors": hit.authors,
                "year": hit.year,
                "chunk_id": hit.chunk_id,
                "score_breakdown": {
                    "cosine": getattr(sb, "cosine", 0),
                    "bm25": getattr(sb, "bm25", 0),
                    "exact": getattr(sb, "exact", 0),
                },
            })

        return {
            "query": result["query"],
            "total_hits": result["total_hits"],
            "page": result["page"],
            "per_page": result["per_page"],
            "total_pages": result["total_pages"],
            "has_next": result["has_next"],
            "has_prev": result["has_prev"],
            "items": items,
            "search_time": result["search_time"],
            "cache_hit": result.get("cache_hit", False),
            "error": result.get("error"),
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/index")
def start_index(request: IndexRequest) -> Dict[str, Any]:
    """Index (or update) a file or folder.

    With live updates on, it is indexed in the background and watched from then
    on. Otherwise this waits until it is done. Unchanged files are skipped, so
    adding the same folder again is cheap.
    """
    try:
        from citefind.validation import sanitize_file_path
        from citefind.indexer import run_complete_index
        from citefind.api import get_api

        from citefind.validation import is_system_root

        resolved, err = sanitize_file_path(request.path, must_exist=True)
        if err:
            raise HTTPException(status_code=400, detail=err)
        if is_system_root(str(resolved)):
            raise HTTPException(status_code=400, detail="Choose a folder of your own, not the whole disk or a "
                                                        "system folder")
        path = Path(resolved)
        is_dir = path.is_dir()
        if not is_dir and not path.is_file():
            raise HTTPException(status_code=400, detail="Path must be a file or folder")

        watcher = get_watcher()
        if watcher is not None or get_config().get("watch", {}).get("enabled"):
            # Index in the background and keep it up to date from now on.
            if is_dir:
                from citefind.watcher import remember_watch_root
                remember_watch_root(get_config(), str(resolved))
            if watcher is None:
                start_watcher([str(resolved)])
            elif not watcher.add_root(str(resolved)):
                watcher.notify(str(resolved))
            return {"status": "queued", "path": str(resolved), "watching": True, "kind": "folder" if is_dir else "file",
                    "files_processed": 0, "files_skipped": 0, "files_removed": 0,
                    "chunks_created": 0, "errors": 0, "duration_seconds": 0}

        if not is_dir:
            import time
            from citefind.indexer import BFSIndexer

            started = time.time()
            with BFSIndexer(get_config()) as indexer:
                stats = indexer.update_paths([str(resolved)], [str(resolved)])
            stats.duration_seconds = time.time() - started
            get_api().clear_cache()
            return {"status": "ok", "path": str(resolved), "kind": "file",
                    "files_processed": stats.files_processed, "files_skipped": stats.files_skipped,
                    "files_removed": stats.files_removed, "chunks_created": stats.chunks_created,
                    "errors": stats.errors, "duration_seconds": round(stats.duration_seconds, 2)}

        stats = run_complete_index([str(resolved)], config=get_config())
        get_api().clear_cache()

        return {
            "status": "ok",
            "path": str(resolved),
            "files_processed": stats.files_processed,
            "files_skipped": stats.files_skipped,
            "files_removed": stats.files_removed,
            "chunks_created": stats.chunks_created,
            "errors": stats.errors,
            "duration_seconds": round(stats.duration_seconds, 2),
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# Human-friendly labels for known categories (before AI)
DISPLAY_LABELS = {
    "browser/bookmark": "Bookmarks",
    "browser/history": "Browsing history",
    "web": "Web links",
    "root": "Root",
    "other": "Other",
}

_ai_label_cache: Dict[str, str] = {}
_cache_path: Optional[Path] = None


def _get_label_cache_path(config: dict) -> Path:
    global _cache_path
    if _cache_path is None:
        paths = config.get("paths", {})
        cache_dir = Path(paths.get("cache") or Path(paths.get("store", "store")) / "cache")
        cache_dir.mkdir(parents=True, exist_ok=True)
        _cache_path = cache_dir / "ai_category_labels.json"
    return _cache_path


def _load_label_cache(config: dict) -> Dict[str, str]:
    try:
        p = _get_label_cache_path(config)
        if p.exists():
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return {}


def _save_label_cache(config: dict, cache: Dict[str, str]) -> None:
    try:
        p = _get_label_cache_path(config)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(cache, f, indent=0)
    except Exception:
        pass


def _heuristic_label(category: str) -> Optional[str]:
    """Fast heuristic labels for common paths - avoids Ollama call."""
    c = category.lower()
    if "documents" in c or "docs" in c:
        return "Documents"
    if "downloads" in c:
        return "Downloads"
    if "desktop" in c:
        return "Desktop"
    if "code" in c or "src" in c or "dev" in c:
        return "Code"
    if "pdf" in c or ".pdf" in c:
        return "PDFs"
    if "mail" in c or "email" in c:
        return "Email"
    return None


def _ai_category_label_impl(category: str, sample_text: str, config: dict) -> str:
    """Single Ollama call - used by worker. Optimized: shorter prompt, smaller snippet."""
    # Try heuristic first (no LLM call)
    h = _heuristic_label(category)
    if h:
        return h
    if not sample_text or len(sample_text.strip()) < 20:
        return category.replace("/", " / ")
    try:
        import ollama
        model = config.get("llm", {}).get("model", "llama3.2:3b")
        snippet = sample_text[:200].replace("\n", " ")
        prompt = f"Topic in 2-4 words: {snippet}\nLabel:"
        r = ollama.chat(model=model, messages=[{"role": "user", "content": prompt}], options={"num_predict": 10})
        label = (r.get("message", {}).get("content", "") or "").strip()
        for c in ('"', "'", "\n", "."):
            label = label.strip(c)
        if label and len(label) < 50:
            return label
    except Exception:
        pass
    return category.replace("/", " / ")


@app.get("/api/visualization")
def get_visualization(limit: int = 400, ai_labels: Optional[bool] = None) -> Dict[str, Any]:
    """Get file graph data for 3D visualization and category breakdown."""
    try:
        from citefind.storage import create_storage
        from collections import defaultdict

        config = get_config()
        if ai_labels is None:
            ai_labels = bool(config.get("llm", {}).get("use_ollama", False))
        limit = max(1, min(int(limit), 2000))
        _, catalog = create_storage(config)
        files = catalog.list_files_for_visualization(limit=limit)

        # Build nodes and links for 3D force graph
        nodes = []
        node_ids = set()
        category_to_nodes: Dict[str, List[str]] = defaultdict(list)
        category_to_paths: Dict[str, List[str]] = defaultdict(list)

        for f in files:
            fid = f["file_id"]
            if fid in node_ids:
                continue
            node_ids.add(fid)
            name = Path(f["path"]).name if "/" in f["path"] or "\\" in f["path"] else f["path"]
            if f["path"].startswith("browser:"):
                parts = f["path"].split(":", 3)
                name = parts[2][:50] + "..." if len(parts[2]) > 50 else parts[2]
            nodes.append({
                "id": fid,
                "name": name,
                "path": f["path"],
                "category": f["category"],
                "file_type": f["file_type"],
                "chunk_count": f.get("chunk_count", 0),
                "source": f.get("source", "local" if not f["path"].startswith("browser:") else "browser"),
            })
            category_to_nodes[f["category"]].append(fid)
            category_to_paths[f["category"]].append(f["path"])

        # Links: connect files in same category (creates clusters)
        links = []
        seen_links = set()
        for cat, ids in category_to_nodes.items():
            for i, a in enumerate(ids):
                for b in ids[i + 1 : i + 4]:
                    key = (min(a, b), max(a, b))
                    if key not in seen_links:
                        seen_links.add(key)
                        links.append({"source": a, "target": b})

        # Category breakdown with AI-derived or human-friendly labels
        sorted_cats = sorted(category_to_nodes.items(), key=lambda x: -len(x[1]))
        max_ai_categories = 5
        cache = _load_label_cache(config) if ai_labels else {}
        categories = []
        to_compute: List[tuple] = []  # (cat, sample)

        for i, (cat, ids) in enumerate(sorted_cats):
            label = DISPLAY_LABELS.get(cat) or cache.get(cat)
            if label is not None:
                categories.append({
                    "name": cat,
                    "label": label,
                    "count": len(ids),
                    "file_type": next((n["file_type"] for n in nodes if n["id"] == ids[0]), "file"),
                })
            else:
                default_label = cat.replace("/", " / ")
                categories.append({
                    "name": cat,
                    "label": default_label,
                    "count": len(ids),
                    "file_type": next((n["file_type"] for n in nodes if n["id"] == ids[0]), "file"),
                })
                if ai_labels and len(to_compute) < max_ai_categories:
                    paths = category_to_paths.get(cat, [])
                    sample = catalog.get_sample_texts_for_paths(paths, max_chars=400) if paths else ""
                    to_compute.append((cat, sample))

        # Run Ollama in parallel for cache misses
        if to_compute:
            cache_updated = False
            with ThreadPoolExecutor(max_workers=4) as ex:
                futures = {ex.submit(_ai_category_label_impl, cat, sample, config): cat for cat, sample in to_compute}
                results = {}
                for f in as_completed(futures, timeout=15):
                    cat = futures[f]
                    try:
                        label = f.result()
                        results[cat] = label
                        cache[cat] = label
                        cache_updated = True
                    except Exception:
                        results[cat] = cat.replace("/", " / ")
            if cache_updated:
                _save_label_cache(config, cache)
            for c in categories:
                if c["name"] in results:
                    c["label"] = results[c["name"]]

        local_count = sum(1 for n in nodes if n.get("source") == "local")
        browser_count = len(nodes) - local_count
        try:
            indexed_files = int(catalog.get_file_stats().get("total_files", 0) or 0)
        except Exception:
            indexed_files = len(nodes)
        return {
            "nodes": nodes,
            "links": links,
            "categories": categories,
            "total_files": len(nodes),
            "indexed_files": max(indexed_files, len(nodes)),
            "local_count": local_count,
            "browser_count": browser_count,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/open-file")
def open_file(request: OpenFileRequest) -> Dict[str, Any]:
    """Open a local file in the system default application."""
    try:
        from citefind.validation import sanitize_file_path

        path_str = request.path.strip()
        if not path_str:
            raise HTTPException(status_code=400, detail="Path is required")

        # Reject browser/URL paths - only allow local filesystem paths
        if path_str.lower().startswith(("browser:", "http://", "https://", "mailto:")):
            raise HTTPException(
                status_code=400,
                detail="Only local file paths can be opened. Web and email links open in the browser.",
            )

        resolved, err = sanitize_file_path(path_str, must_exist=True)
        if err:
            raise HTTPException(status_code=400, detail=err)

        # Only open files this app has indexed, and only inside your home folder.
        # This stops a malicious page or request from launching arbitrary programs.
        home = Path.home().resolve()
        try:
            resolved = Path(resolved).resolve()
        except OSError as e:
            raise HTTPException(status_code=400, detail=f"Invalid path: {e}")
        if not resolved.is_relative_to(home):
            raise HTTPException(status_code=403, detail="Path must be within your home directory")
        from citefind.storage import create_storage
        _, catalog = create_storage(get_config())
        if not (catalog.is_indexed_path(str(resolved)) or catalog.is_indexed_path(path_str)):
            raise HTTPException(status_code=403, detail="Only indexed files can be opened")

        # Open with system default app
        system = platform.system()
        if system == "Darwin":
            subprocess.run(["open", str(resolved)], check=True)
        elif system == "Linux":
            subprocess.run(["xdg-open", str(resolved)], check=True)
        elif system == "Windows":
            os.startfile(str(resolved))
        else:
            raise HTTPException(
                status_code=501,
                detail=f"Opening files not supported on {system}",
            )

        return {"status": "ok", "path": str(resolved)}
    except subprocess.CalledProcessError as e:
        raise HTTPException(status_code=500, detail=f"Failed to open file: {e}")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/index-browser")
def index_browser() -> Dict[str, Any]:
    """Index browser bookmarks and history (Chrome, Firefox)."""
    try:
        from citefind.browser_indexer import run_browser_index
        from citefind.api import get_api

        config = get_config()
        if not config.get("browser", {}).get("enabled", True):
            raise HTTPException(status_code=400, detail="Browser indexing is disabled in config")

        stats = run_browser_index(config)
        get_api().clear_cache()

        return {
            "status": "ok",
            "links_indexed": stats.chunks_created,
            "errors": stats.errors,
            "duration_seconds": round(stats.duration_seconds, 2),
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# --------------------------------------------------------------- folders

@app.get("/api/folders")
def get_folders(path: Optional[str] = None, depth: int = 4) -> Dict[str, Any]:
    """Folder tree of indexed files, with counts, sizes and file types."""
    from citefind.folders import build_folder_tree
    from citefind.storage import create_storage

    _, catalog = create_storage(get_config())
    depth = max(1, min(depth, 8))
    rows = catalog.file_rows(under=path) if path else catalog.file_rows()
    tree = build_folder_tree(rows, start=path, max_depth=depth)
    watcher = get_watcher()
    return {"tree": tree, "watch_version": watcher.version if watcher else None}


@app.get("/api/folder-files")
def get_folder_files(path: str, limit: int = 500) -> Dict[str, Any]:
    """Indexed files directly inside one folder."""
    from citefind.folders import files_in_folder
    from citefind.storage import create_storage

    _, catalog = create_storage(get_config())
    folder = os.path.abspath(os.path.expanduser(path))
    files = files_in_folder(catalog.file_rows(under=folder), folder, limit=max(1, min(limit, 2000)))
    return {"path": folder, "files": files}


@app.get("/api/file-text")
def get_file_text(path: str, max_chars: int = 20000) -> Dict[str, Any]:
    """Text of an indexed file, for AI tools. Only indexed files can be read."""
    from citefind.storage import create_storage

    from citefind.validation import regular_file

    _, catalog = create_storage(get_config())
    if not catalog.is_indexed_path(path) or not regular_file(path):
        raise HTTPException(status_code=404, detail="Not an indexed file")
    from citefind.indexer import BFSIndexer

    text = BFSIndexer(get_config())._extract_text(path) or ""
    max_chars = max(100, min(max_chars, 200000))
    return {"path": path, "text": text[:max_chars], "truncated": len(text) > max_chars, "chars": len(text)}


# ----------------------------------------------------------------- watch

class WatchRequest(BaseModel):
    paths: Optional[List[str]] = None


@app.get("/api/watch")
def watch_status() -> Dict[str, Any]:
    from citefind.watcher import earlier_roots

    watcher = get_watcher()
    if watcher is None:
        out = {"running": False, "state": "stopped", "roots": [], "recent_changes": [], "version": 0}
    else:
        out = watcher.status()
    # Folders indexed before that are not being kept up to date right now.
    out["earlier"] = earlier_roots(get_config(), skip=out["roots"])
    return out


@app.post("/api/watch/start")
def watch_start(request: WatchRequest) -> Dict[str, Any]:
    try:
        roots = None
        if request.paths:
            from citefind.validation import sanitize_file_path
            roots = []
            for p in request.paths:
                resolved, err = sanitize_file_path(p, must_exist=True)
                if err or not Path(resolved).exists():
                    raise HTTPException(status_code=400, detail=err or f"Not found: {p}")
                from citefind.validation import is_system_root
                if is_system_root(str(resolved)):
                    raise HTTPException(status_code=400, detail="Choose a folder of your own, not the whole disk "
                                                                "or a system folder")
                roots.append(str(resolved))
        return start_watcher(roots).status()
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/watch/stop")
def watch_stop() -> Dict[str, Any]:
    stop_watcher()
    return {"running": False}


# Serve static files
static_dir = Path(__file__).parent / "static"
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    @app.get("/")
    def index():
        return FileResponse(static_dir / "index.html")
else:
    @app.get("/")
    def index():
        return {"message": "Static files not found. Run from project root."}

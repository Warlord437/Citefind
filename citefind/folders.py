"""Folder tree of what is indexed, for the web UI's folder map and for AI tools."""

from __future__ import annotations

import os
from pathlib import PurePath
from typing import Any, Dict, List, Optional


def _new_node(name: str, path: str) -> Dict[str, Any]:
    return {"name": name, "path": path, "files": 0, "size": 0, "types": {}, "children": {}, "own_files": 0}


def build_folder_tree(rows: List[Dict[str, Any]], start: Optional[str] = None,
                      max_depth: int = 4, max_children: int = 60) -> Dict[str, Any]:
    """Nest indexed files into folders.

    ``rows`` holds dicts with ``path`` and ``size``. The tree starts at
    ``start`` when given, otherwise at the deepest folder that contains every
    file. Each folder reports the number and total size of files below it and
    its most common file types. Folders deeper than ``max_depth`` are cut off
    (``has_more`` is true) and only the ``max_children`` biggest subfolders of
    each folder are kept, the rest are summed into ``other``.
    """
    files = [r for r in rows if r.get("path") and not str(r["path"]).startswith("browser:")]
    if start:
        start = os.path.abspath(os.path.expanduser(start))
        prefix = start.rstrip(os.sep) + os.sep
        files = [r for r in files if r["path"].startswith(prefix)]
    if not files:
        return {"name": os.path.basename(start) if start else "", "path": start or "", "files": 0,
                "size": 0, "types": {}, "children": [], "own_files": 0, "has_more": False}

    if start:
        base = start
    else:
        base = os.path.commonpath([os.path.dirname(r["path"]) for r in files])
    root = _new_node(os.path.basename(base) or base, base)

    for r in files:
        size = int(r.get("size") or 0)
        ext = (PurePath(r["path"]).suffix.lower() or "(none)").lstrip(".") or "(none)"
        rel_dir = os.path.relpath(os.path.dirname(r["path"]), base)
        parts = [] if rel_dir == "." else PurePath(rel_dir).parts
        node = root
        _count(node, size, ext)
        current = base
        for part in parts:
            current = os.path.join(current, part)
            child = node["children"].get(part)
            if child is None:
                child = node["children"][part] = _new_node(part, current)
            node = child
            _count(node, size, ext)
        node["own_files"] += 1

    return _finish(root, 0, max_depth, max_children)


def _count(node: Dict[str, Any], size: int, ext: str) -> None:
    node["files"] += 1
    node["size"] += size
    node["types"][ext] = node["types"].get(ext, 0) + 1


def _finish(node: Dict[str, Any], depth: int, max_depth: int, max_children: int) -> Dict[str, Any]:
    children = sorted(node["children"].values(), key=lambda c: (-c["files"], c["name"].lower()))
    node["types"] = dict(sorted(node["types"].items(), key=lambda kv: -kv[1])[:6])
    node["has_more"] = False
    if depth >= max_depth and children:
        node["has_more"] = True
        node["children"] = []
        return node
    kept, rest = children[:max_children], children[max_children:]
    node["children"] = [_finish(c, depth + 1, max_depth, max_children) for c in kept]
    if rest:
        node["other"] = {"folders": len(rest), "files": sum(c["files"] for c in rest),
                         "size": sum(c["size"] for c in rest)}
    return node


def files_in_folder(rows: List[Dict[str, Any]], folder: str, limit: int = 500) -> List[Dict[str, Any]]:
    """Indexed files directly inside ``folder`` (not in its subfolders)."""
    folder = os.path.abspath(os.path.expanduser(folder))
    out = [
        {"name": os.path.basename(r["path"]), "path": r["path"], "size": r.get("size") or 0,
         "mtime": r.get("mtime"), "type": (PurePath(r["path"]).suffix.lower().lstrip(".") or "")}
        for r in rows if os.path.dirname(r["path"]) == folder
    ]
    out.sort(key=lambda f: f["name"].lower())
    return out[:limit]

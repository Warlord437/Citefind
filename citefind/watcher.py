"""Keep the index up to date while files change.

``LiveIndexer`` watches the indexed folders with the operating system's file
events (FSEvents on macOS, inotify on Linux, ReadDirectoryChangesW on
Windows, through the ``watchdog`` package):

1. Events (created, modified, moved, deleted) are collected per path.
2. After ``watch.debounce_seconds`` without new events, the batch is applied
   with ``BFSIndexer.update_paths``: new and changed files are parsed and
   indexed, unchanged ones are skipped by size and modification time, moved
   or deleted files and folders are removed, and new folders are walked.
3. Every ``watch.rescan_minutes`` a full pass runs as a safety net, because
   events can be missed (the computer slept, a network drive, a burst that
   overflowed the OS queue). A full pass also runs at start, to catch what
   changed while nothing was watching.

All index writes happen on one worker thread, so the watcher can run inside
the web server next to searches. Recent changes are kept in memory for the
web UI's activity list.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional

from .config import get_config

logger = logging.getLogger(__name__)


def watched_folders_file(config: Dict[str, Any]) -> Path:
    return Path(config["paths"]["store"]) / "watched_folders.json"


def _has_indexed_files(config: Dict[str, Any], folder: str) -> bool:
    """Whether the index already holds files from this folder."""
    import sqlite3

    db = Path(config["paths"].get("catalog") or "")
    if not db.is_file():
        return False
    root = str(Path(folder).expanduser().resolve())
    prefix = root if root.endswith(("/", "\\")) else root + os.sep
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            for (path,) in conn.execute("SELECT path FROM files WHERE path LIKE ?", (prefix + "%",)):
                if path.startswith(prefix):
                    return True
        finally:
            conn.close()
    except sqlite3.Error:
        return False
    return False


def load_watch_roots(config: Dict[str, Any]) -> List[str]:
    """Folders to watch, that exist: the ones you chose.

    That means folders you indexed by name (citefind index <folder> or the web
    UI) and index.paths from your config file. The built-in default index.paths
    (~/Documents) is left out until you index it, so starting the watcher on a
    new install doesn't index anything you didn't pick.
    """
    paths = list(config["index"].get("paths") or [])
    chosen = config.get("_index_paths_chosen", True)
    roots = [p for p in paths if chosen or _has_indexed_files(config, p)]
    f = watched_folders_file(config)
    if f.exists():
        try:
            roots += json.loads(f.read_text()).get("folders", [])
        except (OSError, ValueError):
            logger.warning("Could not read %s", f)
    out = []
    for r in roots:
        p = str(Path(r).expanduser().resolve())
        if os.path.isdir(p) and p not in out:
            out.append(p)
    return out


def _indexed_file_count(config: Dict[str, Any], folder: str) -> int:
    """How many indexed files sit under this folder (read-only, 0 on any error)."""
    import sqlite3

    db = Path(config["paths"].get("catalog") or "")
    if not db.is_file():
        return 0
    root = str(Path(folder).expanduser().resolve())
    prefix = root if root.endswith(("/", "\\")) else root + os.sep
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            return sum(1 for (path,) in conn.execute(
                "SELECT path FROM files WHERE path LIKE ?", (prefix + "%",)) if path.startswith(prefix))
        finally:
            conn.close()
    except sqlite3.Error:
        return 0


def earlier_roots(config: Dict[str, Any], skip: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """Folders indexed before (by name, or from index.paths) that still hold
    indexed files, with their file counts. The web UI offers these so you can
    update and watch one again with a click; nothing is indexed until you do."""
    skip = [str(Path(r).expanduser().resolve()) for r in (skip or [])]
    out: List[Dict[str, Any]] = []
    for root in load_watch_roots(config):
        if root in skip or any(root.startswith(s.rstrip(os.sep) + os.sep) for s in skip):
            continue
        count = _indexed_file_count(config, root)
        if count:
            out.append({"path": root, "files": count})
    return out


def remember_watch_root(config: Dict[str, Any], folder: str) -> None:
    f = watched_folders_file(config)
    folders: List[str] = []
    if f.exists():
        try:
            folders = json.loads(f.read_text()).get("folders", [])
        except (OSError, ValueError):
            folders = []
    folder = str(Path(folder).expanduser().resolve())
    if folder not in folders:
        folders.append(folder)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"folders": folders}, indent=2))


class LiveIndexer:
    def __init__(self, roots: List[str], config: Optional[Dict[str, Any]] = None,
                 on_change: Optional[Callable[[Dict[str, Any]], None]] = None,
                 on_progress: Optional[Callable[[Dict[str, Any]], None]] = None):
        self.config = config or get_config()
        self.roots = [str(Path(r).expanduser().resolve()) for r in roots]
        watch = self.config.get("watch", {})
        self.debounce = float(watch.get("debounce_seconds", 2.0))
        self.rescan_seconds = float(watch.get("rescan_minutes", 60)) * 60
        self.use_polling = bool(watch.get("use_polling", False))
        self.on_change = on_change
        self.on_progress = on_progress
        # While indexing: {"task", "folder", "started", "read", "indexed", "current"}.
        self.progress: Optional[Dict[str, Any]] = None
        # After the last full pass: {"finished", "seconds", "indexed", "removed"}.
        self.last_scan: Optional[Dict[str, Any]] = None

        self.changes: Deque[Dict[str, Any]] = deque(maxlen=200)
        self.version = 0
        self.state = "stopped"
        self.mode = None
        self.last_error: Optional[str] = None

        self._pending: Dict[str, float] = {}
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._observer = None
        self._handler = None
        self._new_roots: List[str] = []
        self._last_rescan = 0.0
        self._initial_scan = False

    # ------------------------------------------------------------- control

    def start(self, initial_scan: bool = True) -> "LiveIndexer":
        missing = [r for r in self.roots if not os.path.exists(r)]
        if missing:
            raise ValueError(f"Not found: {', '.join(missing)}")
        self._start_observer()
        self._stop.clear()
        self._last_rescan = time.time()
        self._initial_scan = initial_scan
        self._thread = threading.Thread(target=self._run, name="citefind-watch", daemon=True)
        self._thread.start()
        return self

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        self._wake.set()
        if self._observer is not None:
            try:
                self._observer.stop()
                self._observer.join(timeout)
            except Exception:
                pass
            self._observer = None
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None
        self.state = "stopped"

    def status(self) -> Dict[str, Any]:
        with self._lock:
            pending = len(self._pending)
        return {
            "running": self._thread is not None and self._thread.is_alive(),
            "state": self.state,
            "mode": self.mode,
            "roots": self.roots,
            "pending": pending,
            "version": self.version,
            "last_error": self.last_error,
            "progress": ({k: v for k, v in self.progress.items() if not k.startswith("_")}
                         if self.progress else None),
            "last_scan": self.last_scan,
            "recent_changes": list(self.changes)[-50:][::-1],
        }

    def covers(self, path: str) -> bool:
        """Whether ``path`` is one of the watched files or inside a watched folder."""
        path = os.path.abspath(path)
        return any(path == r or (os.path.isdir(r) and path.startswith(r.rstrip(os.sep) + os.sep))
                   for r in self.roots)

    def add_root(self, path: str) -> bool:
        """Index and start watching another file or folder. Returns False if it
        was already covered."""
        path = str(Path(path).expanduser().resolve())
        if self.covers(path):
            return False
        # A folder that holds watched files takes their place.
        self.roots = [r for r in self.roots if not r.startswith(path.rstrip(os.sep) + os.sep)]
        self.roots.append(path)
        self._schedule(path)
        with self._lock:
            self._new_roots.append(path)
        self._wake.set()
        return True

    def _schedule(self, root: str) -> None:
        if self._observer is None:
            return
        try:
            if os.path.isdir(root):
                self._observer.schedule(self._handler, root, recursive=True)
            else:
                # A single file: watch its folder, and pass on only events for it.
                self._observer.schedule(self._handler, os.path.dirname(root), recursive=False)
        except Exception as e:
            logger.warning("Could not watch %s: %s", root, e)

    # -------------------------------------------------------------- events

    def notify(self, path: str) -> None:
        """Queue a path that changed (also used by tests and other callers)."""
        if not path:
            return
        with self._lock:
            self._pending[os.path.abspath(path)] = time.time()
        self._wake.set()

    def _start_observer(self) -> None:
        try:
            from watchdog.events import FileSystemEventHandler
            if self.use_polling:
                from watchdog.observers.polling import PollingObserverVFS

                roots = {os.path.abspath(r) for r in self.roots}

                def no_follow(path):
                    # Polling walks with lstat, so a link inside a watched folder
                    # is not followed out of it; a watched folder may itself be a link.
                    return os.stat(path) if os.path.abspath(path) in roots else os.lstat(path)

                def Observer():
                    return PollingObserverVFS(no_follow, os.scandir)
            else:
                from watchdog.observers import Observer
        except ImportError:
            self.mode = "rescan-only"
            logger.warning("The watchdog package is not installed, so changes are picked up only by the "
                           "periodic rescan. Install it with: pip install watchdog")
            return

        watcher = self

        class Handler(FileSystemEventHandler):
            def on_any_event(self, event):
                if event.event_type in ("opened", "closed_no_write"):
                    return
                for path in (getattr(event, "src_path", ""), getattr(event, "dest_path", "")):
                    # A watched file's folder also reports its other files.
                    if path and watcher.covers(path):
                        watcher.notify(path)

        observer = Observer()
        self._handler = Handler()
        self._observer = observer
        for root in self.roots:
            self._schedule(root)
        observer.daemon = True
        observer.start()
        self.mode = "polling" if self.use_polling else "events"

    # -------------------------------------------------------------- worker

    def _run(self) -> None:
        from .indexer import BFSIndexer, run_complete_index

        indexer = BFSIndexer(self.config)
        indexer.on_progress = self._file_done
        self.state = "watching"
        while not self._stop.is_set():
            now = time.time()
            if self.roots and (self._initial_scan or (
                    self.rescan_seconds > 0 and now - self._last_rescan >= self.rescan_seconds)):
                # Catch up on anything that changed while nothing was watching.
                first = self._initial_scan
                self._initial_scan = False
                self._rescan(run_complete_index, first=first)
                continue
            with self._lock:
                new_roots, self._new_roots = self._new_roots, []
            new_files = [r for r in new_roots if not os.path.isdir(r)]
            new_roots = [r for r in new_roots if os.path.isdir(r)]
            if new_files:
                self._apply(indexer, new_files, task="new file")
            if new_roots:
                self._rescan(run_complete_index, new_roots)
            if new_files or new_roots:
                continue

            batch = self._take_ready_batch()
            if batch:
                self._apply(indexer, batch)
                continue

            with self._lock:
                waits = [self.debounce - (now - t) for t in self._pending.values()]
            timeout = min(waits) if waits else 5.0
            if self.rescan_seconds > 0:
                timeout = min(timeout, max(0.5, self._last_rescan + self.rescan_seconds - now))
            self._wake.wait(max(0.05, timeout))
            self._wake.clear()
        indexer.close()

    def _take_ready_batch(self) -> List[str]:
        now = time.time()
        with self._lock:
            if not self._pending:
                return []
            # Wait until the burst is over, so a file that is still being written
            # (a download, a save in several steps) is read once, at the end.
            if now - max(self._pending.values()) < self.debounce:
                return []
            batch = list(self._pending)
            self._pending.clear()
        return batch

    def _begin(self, task: str, folders: List[str]) -> None:
        try:
            folder = os.path.commonpath(folders) if len(folders) > 1 else folders[0]
        except (ValueError, IndexError):
            folder = ", ".join(folders)
        self.progress = {"task": task, "folder": folder, "started": time.time(),
                         "read": 0, "indexed": 0, "current": None}
        self._emit_progress()

    def _file_done(self, info: Dict[str, Any]) -> None:
        p = self.progress
        if p is None:
            return
        p["current"] = info.get("path")
        # The watcher's own indexer counts files read over its whole life, so a
        # live update subtracts the count it had when the batch started.
        p["read"] = info["read"] - p.get("_read_base", 0)
        p["indexed"] = info["indexed"]
        # Which file's passages are being turned into search vectors, how far
        # along, and the last few files that became searchable, with their times.
        p["embedding"] = info.get("embedding")
        done = info.get("finished_file")
        if done:
            p["searchable"] = p.get("searchable", 0) + 1
            p["recent"] = ([done] + (p.get("recent") or []))[:5]
            p["embedding"] = None
        self._emit_progress()

    def _emit_progress(self) -> None:
        if self.on_progress and self.progress:
            try:
                self.on_progress({k: v for k, v in self.progress.items() if not k.startswith("_")})
            except Exception:
                pass

    def _apply(self, indexer, paths: List[str], task: str = "update") -> None:
        self.state = "indexing"
        self._begin(task, [p if os.path.isdir(p) else os.path.dirname(p) for p in paths])
        self.progress["_read_base"] = indexer._files_checked
        before = {p: len(indexer.catalog.iter_files_under(p)) for p in paths}
        before_ids = {p: (indexer.catalog.get_file_row(p) or {}).get("file_id") for p in paths}
        try:
            stats = indexer.update_paths(paths, self.roots)
        except Exception as e:
            self.last_error = str(e)
            logger.error("Could not update the index for %d changed paths: %s", len(paths), e)
            self._finish()
            return
        changed = []
        for p in paths:
            if os.path.isdir(p):
                continue  # folders are reported through the files inside them
            row = indexer.catalog.get_file_row(p)
            now = row is not None
            if now and not before[p]:
                action = "added"
            elif now and row["file_id"] != before_ids[p]:
                action = "updated"
            elif now:
                continue  # unchanged
            elif before[p]:
                action = "removed" if before[p] == 1 else f"removed {before[p]} files"
            else:
                continue  # a file type that is not indexed, or a hidden or excluded path
            changed.append({"time": time.time(), "action": action, "path": p})
        reported = sum(1 for c in changed if c["action"] in ("added", "updated"))
        if stats.files_processed > reported:
            folders = [p for p in paths if os.path.isdir(p)] or paths
            try:
                where = os.path.commonpath(folders)
            except ValueError:
                where = folders[0]
            extra = stats.files_processed - reported
            changed.append({"time": time.time(), "action": "indexed", "path": where,
                            "detail": f"{extra} file{'s' if extra != 1 else ''} in {os.path.basename(where) or where}"})
        if changed:
            self._record(changed)
            self._recheck_facts([c["path"] for c in changed if c["action"] != "indexed"])
        if task != "update":
            self.last_scan = {"task": task, "finished": time.time(),
                              "seconds": round(time.time() - self.progress["started"], 1),
                              "indexed": stats.files_processed, "removed": stats.files_removed,
                              "errors": stats.errors}
        logger.info("Live update: %d indexed, %d removed, %d unchanged or skipped",
                    stats.files_processed, stats.files_removed, stats.files_skipped)
        self._finish()

    def _recheck_facts(self, paths: List[str]) -> None:
        """Re-check the facts that quote files the index just changed, so they turn stale or come back."""
        from pathlib import Path

        facts_path = self.config["paths"].get("facts") or str(Path(self.config["paths"]["store"]) / "facts.db")
        if not paths or not os.path.exists(facts_path):
            return
        try:
            if getattr(self, "_engine", None) is None:
                from .engine.library import engine_from_config

                self._engine = engine_from_config(self.config)
            totals = {"kept": 0, "moved": 0, "restored": 0, "stale": 0}
            for path in paths:
                for outcome, ids in self._engine.source_changed(path).items():
                    totals[outcome] += len(ids)
            if totals["moved"] or totals["restored"] or totals["stale"]:
                logger.info("Facts re-checked: %d moved, %d restored, %d stale",
                            totals["moved"], totals["restored"], totals["stale"])
        except Exception as e:
            logger.warning("Could not re-check facts for %d changed files: %s", len(paths), e)

    def _rescan(self, run_complete_index, roots: Optional[List[str]] = None, first: bool = False) -> None:
        self.state = "indexing a new folder" if roots else ("indexing" if first else "rescanning")
        task = "new folder" if roots else ("first scan" if first else "rescan")
        if roots is None:
            self._last_rescan = time.time()
            # Watched single files are checked as changes; a full pass walks folders.
            for f in self.roots:
                if not os.path.isdir(f):
                    self.notify(f)
            roots = [r for r in self.roots if os.path.isdir(r)] or None
            if roots is None:
                self.state = "watching"
                return
        self._begin(task, roots)
        started = time.time()
        try:
            stats = run_complete_index(roots, config=self.config, on_file=self._file_done)
            if stats.files_processed or stats.files_removed:
                where = roots[0] if len(roots) == 1 else ", ".join(roots)
                self._record([{"time": time.time(), "action": "rescanned", "path": where,
                               "detail": f"{stats.files_processed} indexed, {stats.files_removed} removed"}])
            self.last_scan = {"task": task, "finished": time.time(),
                              "seconds": round(time.time() - started, 1),
                              "indexed": stats.files_processed, "removed": stats.files_removed,
                              "errors": stats.errors}
        except Exception as e:
            self.last_error = str(e)
            logger.error("Full rescan failed: %s", e)
        self._finish()

    def _finish(self) -> None:
        if self.progress is not None:
            self.progress["done"] = True
            self._emit_progress()
        self.progress = None
        self.state = "watching"

    def _record(self, changes: List[Dict[str, Any]]) -> None:
        with self._lock:
            self.version += 1
            self.changes.extend(changes)
        for c in changes:
            if self.on_change:
                try:
                    self.on_change(c)
                except Exception:
                    pass
        try:
            from .api import clear_cache
            clear_cache()
        except Exception:
            pass


def _short_path(path: Optional[str], folder: Optional[str]) -> str:
    if not path:
        return ""
    try:
        rel = os.path.relpath(path, folder) if folder else path
    except ValueError:
        rel = path
    if rel.startswith(".."):
        rel = path.replace(str(Path.home()), "~", 1)
    return rel if len(rel) <= 60 else "..." + rel[-57:]


def console_progress(stream=None, every: float = 5.0) -> Callable[[Dict[str, Any]], None]:
    """Return an ``on_progress`` callback that prints indexing progress to the
    terminal: a line when a full pass starts, one every ``every`` seconds while
    it runs, and a summary at the end. Live updates of single files are left to
    the activity feed."""
    import sys

    out = stream or sys.stderr
    last = {"t": 0.0}

    def show(p: Dict[str, Any]) -> None:
        if p.get("task") == "update":
            return
        folder = p.get("folder") or ""
        where = folder.replace(str(Path.home()), "~", 1)
        now = time.time()
        if p.get("done"):
            secs = now - (p.get("started") or now)
            print(f"Index up to date for {where}: {p.get('indexed', 0)} new or changed files indexed "
                  f"in {secs:.0f}s. Watching for changes.", file=out, flush=True)
            return
        if p.get("read", 0) == 0 and not p.get("current"):
            print(f"Indexing {where}. The first pass reads every document once, which can take a "
                  "while; later passes skip unchanged files. Progress also shows in the web UI.",
                  file=out, flush=True)
            last["t"] = now
            return
        recent = (p.get("recent") or [None])[0]
        if recent and recent is not last.get("file"):
            last["file"] = recent
            # Name the files that took a while, so slow ones are easy to spot.
            if recent.get("seconds", 0) >= 2:
                print(f"  Done: {_short_path(recent['path'], folder)}, {recent['chunks']} passages "
                      f"in {recent['seconds']:.0f}s", file=out, flush=True)
        if now - last["t"] >= every:
            last["t"] = now
            emb = p.get("embedding")
            doing = (f"{_short_path(p.get('current'), folder)} (passage {emb['done']} of {emb['of']})"
                     if emb else _short_path(p.get("current"), folder))
            print(f"  {p.get('read', 0)} files read, {p.get('searchable', 0)} searchable. "
                  f"Now: {doing}", file=out, flush=True)

    return show

"""Live updates: incremental indexing, the folder watcher and the folder map."""

import os
import time

from citefind.api import SearchAPI
from citefind.folders import build_folder_tree, files_in_folder
from citefind.indexer import BFSIndexer, run_complete_index
from citefind.storage import create_storage


def _paths(result):
    return [hit.path for hit in result["items"]]


def _bump(path):
    st = path.stat()
    os.utime(path, (st.st_atime, st.st_mtime + 10))


def test_update_paths_adds_changes_and_removes(config, docs):
    run_complete_index([str(docs)], config=config)
    qdrant, catalog = create_storage(config)
    indexer = BFSIndexer(config)
    roots = [str(docs)]

    new = docs / "work" / "travel.txt"
    new.write_text("Flight to Lisbon and a hotel near the river.")
    stats = indexer.update_paths([str(new)], roots)
    assert stats.files_processed == 1
    assert catalog.is_indexed_path(str(new))

    new.write_text("Train to Porto with a stop in Coimbra.")
    _bump(new)
    indexer.update_paths([str(new)], roots)
    api = SearchAPI(config)
    assert str(new) in _paths(api.run("train porto coimbra"))

    new.unlink()
    stats = indexer.update_paths([str(new)], roots)
    assert stats.files_removed == 1
    assert not catalog.is_indexed_path(str(new))
    assert qdrant.count() == catalog.get_file_stats()["total_chunks"]


def test_update_paths_handles_folders_and_skips_hidden(config, docs):
    run_complete_index([str(docs)], config=config)
    _, catalog = create_storage(config)
    indexer = BFSIndexer(config)
    roots = [str(docs)]

    folder = docs / "notes"
    (folder / "deep").mkdir(parents=True)
    (folder / "a.txt").write_text("Garden plan with tomatoes and beans.")
    (folder / "deep" / "b.md").write_text("Notes about the bicycle repair.")
    hidden = docs / ".hidden" / "new.txt"
    hidden.write_text("still hidden")

    stats = indexer.update_paths([str(folder), str(hidden)], roots)
    assert stats.files_processed == 2
    assert catalog.is_indexed_path(str(folder / "deep" / "b.md"))
    assert not catalog.is_indexed_path(str(hidden))

    outside = docs.parent / "elsewhere.txt"
    outside.write_text("not under any watched folder")
    stats = indexer.update_paths([str(outside)], roots)
    assert stats.files_processed == 0
    assert not catalog.is_indexed_path(str(outside))

    # Deleting a whole folder removes everything that was inside it.
    import shutil

    shutil.rmtree(folder)
    stats = indexer.update_paths([str(folder)], roots)
    assert stats.files_removed == 2
    assert catalog.get_file_stats()["total_files"] == 3


def test_moved_file_is_reindexed_under_its_new_name(config, docs):
    run_complete_index([str(docs)], config=config)
    _, catalog = create_storage(config)
    indexer = BFSIndexer(config)
    old = docs / "work" / "budget.txt"
    new = docs / "recipes" / "budget-2027.txt"
    old.rename(new)
    indexer.update_paths([str(old), str(new)], [str(docs)])
    assert not catalog.is_indexed_path(str(old))
    assert catalog.is_indexed_path(str(new))


def _wait_for(predicate, timeout=20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def test_live_indexer_picks_up_new_files(config, docs):
    from citefind.watcher import LiveIndexer

    config.setdefault("watch", {}).update({"debounce_seconds": 0.1, "rescan_minutes": 0, "use_polling": True})
    live = LiveIndexer([str(docs)], config=config)
    live.start(initial_scan=True)
    try:
        _, catalog = create_storage(config)
        assert _wait_for(lambda: catalog.get_file_stats()["total_files"] == 3)
        assert _wait_for(lambda: live.status()["state"] == "watching")

        note = docs / "work" / "meeting.txt"
        note.write_text("Meeting notes about the robot arm prototype.")
        live.notify(str(note))  # same as a file event, without waiting for the OS
        assert _wait_for(lambda: catalog.is_indexed_path(str(note)))
        assert _wait_for(lambda: any(c["path"] == str(note) for c in live.status()["recent_changes"]))

        note.unlink()
        live.notify(str(note))
        assert _wait_for(lambda: not catalog.is_indexed_path(str(note)))
    finally:
        live.stop()
    assert not live.status()["running"]


def test_live_indexer_add_root_indexes_a_new_folder(config, docs, tmp_path):
    from citefind.watcher import LiveIndexer

    config.setdefault("watch", {}).update({"debounce_seconds": 0.1, "rescan_minutes": 0, "use_polling": True})
    extra = tmp_path / "extra"
    extra.mkdir()
    (extra / "poem.txt").write_text("Rain on the tin roof at night.")
    live = LiveIndexer([str(docs)], config=config)
    live.start(initial_scan=False)
    try:
        assert live.add_root(str(extra)) is True
        assert live.add_root(str(docs / "recipes")) is False  # already covered
        _, catalog = create_storage(config)
        assert _wait_for(lambda: catalog.is_indexed_path(str(extra / "poem.txt")))
    finally:
        live.stop()


def test_watch_roots_are_remembered(config, docs, tmp_path):
    from citefind.watcher import load_watch_roots, remember_watch_root

    extra = tmp_path / "more"
    extra.mkdir()
    remember_watch_root(config, str(extra))
    roots = load_watch_roots(config)
    assert str(docs.resolve()) in roots
    assert str(extra.resolve()) in roots


def test_folder_tree_and_files(config, docs):
    run_complete_index([str(docs)], config=config)
    _, catalog = create_storage(config)
    rows = catalog.file_rows()
    tree = build_folder_tree(rows, start=str(docs))
    assert tree["path"] == str(docs)
    assert tree["files"] == 3
    names = {child["name"]: child for child in tree["children"]}
    assert names["recipes"]["files"] == 2
    assert names["work"]["files"] == 1
    assert ".txt" in tree["types"] or "txt" in str(tree["types"])

    listed = files_in_folder(catalog.file_rows(under=str(docs / "recipes")), str(docs / "recipes"), 50)
    assert sorted(f["name"] for f in listed) == ["bread.md", "pasta.txt"]


def test_folder_tree_handles_an_empty_index():
    tree = build_folder_tree([])
    assert tree["files"] == 0
    assert tree["children"] == []


def test_live_update_clears_cached_results(config, docs):
    """A search repeated after a live update sees the new file, not a cached answer."""
    from citefind.api import get_api, reset_api
    from citefind.watcher import LiveIndexer

    reset_api()
    config.setdefault("watch", {}).update({"debounce_seconds": 0.1, "rescan_minutes": 0, "use_polling": True})
    run_complete_index([str(docs)], config=config)
    api = get_api(config)
    assert _paths(api.run("walrus iceberg expedition")) == []

    live = LiveIndexer([str(docs)], config=config)
    live.start(initial_scan=False)
    try:
        note = docs / "work" / "walrus.txt"
        note.write_text("Walrus iceberg expedition planning notes.")
        live.notify(str(note))
        assert _wait_for(lambda: str(note) in _paths(api.run("walrus iceberg expedition")))
    finally:
        live.stop()


def test_first_scan_reports_progress_and_a_summary(config, docs):
    import io

    from citefind.watcher import LiveIndexer, console_progress

    events = []
    out = io.StringIO()
    printer = console_progress(stream=out, every=0)

    def on_progress(p):
        events.append(p)
        printer(p)

    w = LiveIndexer([str(docs)], config, on_progress=on_progress).start()
    try:
        assert _wait_for(lambda: w.last_scan is not None)
        assert w.status()["progress"] is None
    finally:
        w.stop()

    assert events[0]["task"] == "first scan" and events[0]["read"] == 0
    reading = [e for e in events if e.get("current") and not e.get("done")]
    counts = [e["read"] for e in reading]
    assert counts == sorted(counts) and counts[-1] == 3
    # Each file is reported once it is searchable, with its passages and time.
    finished = {f["path"] for e in events for f in (e.get("recent") or [])}
    assert finished == {str(docs / "recipes" / "pasta.txt"), str(docs / "recipes" / "bread.md"),
                        str(docs / "work" / "budget.txt")}
    assert events[-1]["searchable"] == 3 and all(f["chunks"] >= 1 for f in events[-1]["recent"])
    assert events[-1]["done"] and events[-1]["indexed"] == 3
    assert w.last_scan["indexed"] == 3 and w.last_scan["task"] == "first scan"
    assert not any(k.startswith("_") for e in events for k in e)

    text = out.getvalue()
    assert "Indexing" in text and "files read, " in text
    assert "Index up to date" in text and "3 new or changed files indexed" in text


def test_progress_is_visible_while_a_scan_runs(config, docs, monkeypatch):
    import threading

    from citefind import indexer as indexer_mod
    from citefind.watcher import LiveIndexer

    gate = threading.Event()
    real = indexer_mod.BFSIndexer._extract_text

    def slow(self, path):
        gate.wait(10)
        return real(self, path)

    monkeypatch.setattr(indexer_mod.BFSIndexer, "_extract_text", slow)
    w = LiveIndexer([str(docs)], config).start()
    try:
        assert _wait_for(lambda: w.status()["progress"] is not None)
        p = w.status()["progress"]
        assert p["task"] == "first scan" and p["folder"] == str(docs.resolve())
        assert w.status()["state"] == "indexing"
        gate.set()
        assert _wait_for(lambda: w.status()["progress"] is None)
        assert w.status()["state"] == "watching"
    finally:
        gate.set()
        w.stop()


def test_pdfminer_warnings_are_quiet():
    import logging

    import citefind.indexer  # noqa: F401  (sets the level on import)

    assert logging.getLogger("pdfminer.pdffont").getEffectiveLevel() >= logging.ERROR


def _config_without_paths(tmp_path, monkeypatch):
    import yaml

    from citefind.config import load_config

    path = tmp_path / "plain.yaml"
    path.write_text(yaml.safe_dump({"qdrant": {"mode": "embedded"}, "paths": {"store": str(tmp_path / "store")}}))
    return load_config(str(path))


def test_default_folder_is_not_watched_until_indexed(tmp_path, monkeypatch):
    from citefind.watcher import load_watch_roots

    config = _config_without_paths(tmp_path, monkeypatch)
    assert config["_index_paths_chosen"] is False
    folder = tmp_path / "Documents"
    folder.mkdir()
    (folder / "a.txt").write_text("hello")
    # Stand in for the built-in ~/Documents default.
    config["index"]["paths"] = [str(folder)]
    assert load_watch_roots(config) == []

    # Once something from it is in the index, it is watched.
    import sqlite3
    from pathlib import Path

    db = Path(config["paths"]["catalog"])
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE files (path TEXT)")
    conn.execute("INSERT INTO files VALUES (?)", (str((folder / "a.txt").resolve()),))
    conn.commit()
    conn.close()
    assert load_watch_roots(config) == [str(folder.resolve())]


def test_folders_from_the_config_file_are_watched(config, docs):
    from citefind.watcher import load_watch_roots

    assert config["_index_paths_chosen"] is True
    assert load_watch_roots(config) == [str(docs.resolve())]


def test_index_command_remembers_named_folders(config_file, docs):
    import json

    from citefind.cli import main
    from citefind.config import get_config
    from citefind.watcher import watched_folders_file

    other = docs.parent / "notes"
    other.mkdir()
    (other / "n.txt").write_text("a short note about tomatoes")
    assert main(["index", str(other)]) == 0
    saved = json.loads(watched_folders_file(get_config()).read_text())["folders"]
    assert str(other.resolve()) in saved


def test_watching_one_file_ignores_its_neighbours(config, docs):
    from citefind.watcher import LiveIndexer

    config.setdefault("watch", {}).update({"debounce_seconds": 0.1, "rescan_minutes": 0, "use_polling": True})
    # The folder was indexed before; now only one file in it is watched.
    run_complete_index([str(docs)], config=config)
    pasta = docs / "recipes" / "pasta.txt"
    bread = docs / "recipes" / "bread.md"
    live = LiveIndexer([], config=config).start(initial_scan=False)
    try:
        assert live.add_root(str(pasta)) is True
        assert live.covers(str(pasta)) and not live.covers(str(bread))
        bread.unlink()
        _, catalog = create_storage(config)
        assert _wait_for(lambda: live.status()["last_scan"] is not None)
        time.sleep(1.5)  # give the polling watcher time to see the delete
        # The neighbour is outside what is watched, so the index keeps it.
        assert catalog.is_indexed_path(str(bread))
        assert catalog.is_indexed_path(str(pasta))
    finally:
        live.stop()


def test_empty_watcher_reads_nothing(config, docs):
    from citefind.watcher import LiveIndexer

    config.setdefault("watch", {}).update({"debounce_seconds": 0.1, "rescan_minutes": 0.001, "use_polling": True})
    live = LiveIndexer([], config=config).start(initial_scan=True)
    try:
        time.sleep(0.5)
        _, catalog = create_storage(config)
        assert catalog.get_file_stats()["total_files"] == 0
        assert live.status()["running"] and live.status()["progress"] is None
    finally:
        live.stop()

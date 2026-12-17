"""Live updates: incremental indexing, the folder watcher and the folder map."""

import os
import time

from search.api import SearchAPI
from search.folders import build_folder_tree, files_in_folder
from search.indexer import BFSIndexer, run_complete_index
from search.storage import create_storage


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
    from search.watcher import LiveIndexer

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
    from search.watcher import LiveIndexer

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
    from search.watcher import load_watch_roots, remember_watch_root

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
    from search.api import get_api, reset_api
    from search.watcher import LiveIndexer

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

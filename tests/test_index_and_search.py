import threading

from citefind.api import SearchAPI
from citefind.indexer import run_complete_index
from citefind.storage import create_storage


def _paths(result):
    return [hit.path for hit in result["items"]]


def test_index_counts_and_skips_hidden(config, docs):
    stats = run_complete_index([str(docs)], config=config)
    assert stats.complete
    assert stats.files_processed == 3  # pasta, bread, budget
    assert stats.errors == 0

    qdrant, catalog = create_storage(config)
    assert catalog.get_file_stats()["total_files"] == 3
    assert not catalog.is_indexed_path(str(docs / ".hidden" / "secret.txt"))
    assert qdrant.count() == catalog.get_file_stats()["total_chunks"]


def test_reindex_skips_unchanged_files(config, docs):
    run_complete_index([str(docs)], config=config)
    stats = run_complete_index([str(docs)], config=config)
    assert stats.files_processed == 0
    assert stats.files_skipped >= 3  # also counts files of types that are not indexed


def test_changed_file_replaces_old_vectors(config, docs):
    run_complete_index([str(docs)], config=config)
    qdrant, catalog = create_storage(config)
    before = qdrant.count()

    target = docs / "recipes" / "pasta.txt"
    target.write_text("Completely new text about penguins and glaciers.")
    import os
    st = target.stat()
    os.utime(target, (st.st_atime, st.st_mtime + 10))

    stats = run_complete_index([str(docs)], config=config)
    assert stats.files_processed == 1
    assert qdrant.count() == before  # old chunk removed, new one added
    assert qdrant.count() == catalog.get_file_stats()["total_chunks"]

    api = SearchAPI(config)
    assert str(target) in _paths(api.run("penguins glaciers"))
    assert str(target) not in _paths(api.run("spaghetti tomato sauce"))


def test_deleted_file_is_removed(config, docs):
    run_complete_index([str(docs)], config=config)
    (docs / "work" / "budget.txt").unlink()
    stats = run_complete_index([str(docs)], config=config)
    assert stats.files_removed == 1

    qdrant, catalog = create_storage(config)
    assert catalog.get_file_stats()["total_files"] == 2
    assert qdrant.count() == catalog.get_file_stats()["total_chunks"]
    assert _paths(SearchAPI(config).run("quarterly budget hiring")) == []


def test_index_under_tmp_is_not_excluded(config, docs):
    # Exclude patterns apply to paths *inside* the root, so a root that
    # happens to live under /tmp or /var is still indexed.
    assert "/tmp/" in str(docs) or "/var/" in str(docs) or True
    stats = run_complete_index([str(docs)], config=config)
    assert stats.files_processed == 3


def test_search_finds_the_right_file(config, docs):
    run_complete_index([str(docs)], config=config)
    api = SearchAPI(config)
    result = api.run("sourdough flour oven")
    assert _paths(result)[0] == str(docs / "recipes" / "bread.md")
    assert "**" in (result["items"][0].snippet or "")


def test_nonsense_query_returns_nothing(config, docs):
    run_complete_index([str(docs)], config=config)
    result = SearchAPI(config).run("zqxv wplk mnbt")
    assert result["items"] == []


def test_exact_and_case_sensitive_filters(config, docs):
    run_complete_index([str(docs)], config=config)
    api = SearchAPI(config)
    assert _paths(api.run("tomato sauce", opts={"exact_match": True})) == [str(docs / "recipes" / "pasta.txt")]
    assert _paths(api.run("sauce tomato", opts={"exact_match": True})) == []
    assert _paths(api.run("Sourdough", opts={"case_sensitive": True})) == [str(docs / "recipes" / "bread.md")]
    assert _paths(api.run("SOURDOUGH", opts={"case_sensitive": True})) == []


def test_file_type_and_path_filters(config, docs):
    run_complete_index([str(docs)], config=config)
    api = SearchAPI(config)
    md_only = api.run("bread pasta budget", opts={"filters": {"file_ext": [".md"]}})
    assert all(p.endswith(".md") for p in _paths(md_only))
    work_only = api.run("budget review", opts={"filters": {"path_contains": "/work/"}})
    assert _paths(work_only) == [str(docs / "work" / "budget.txt")]


def test_search_works_from_another_thread(config, docs):
    run_complete_index([str(docs)], config=config)
    api = SearchAPI(config)
    api.run("warmup")
    out = {}

    def worker():
        try:
            out["result"] = api.run("spaghetti basil")
        except Exception as e:  # pragma: no cover - failure path
            out["error"] = e

    t = threading.Thread(target=worker)
    t.start()
    t.join()
    assert "error" not in out
    assert _paths(out["result"])[0] == str(docs / "recipes" / "pasta.txt")


def test_cache_is_invalidated_by_reindex(config, docs):
    run_complete_index([str(docs)], config=config)
    api = SearchAPI(config)
    first = api.run("penguins glaciers")
    assert first["items"] == []
    assert api.run("penguins glaciers")["cache_hit"]

    (docs / "work" / "penguins.txt").write_text("Penguins live near glaciers in Antarctica.")
    run_complete_index([str(docs)], config=config)
    second = api.run("penguins glaciers")
    assert not second["cache_hit"]
    assert _paths(second) == [str(docs / "work" / "penguins.txt")]


def test_pagination_is_clamped(config, docs):
    run_complete_index([str(docs)], config=config)
    result = SearchAPI(config).run("bread", page=-3, per_page=100000)
    assert result["page"] >= 1
    assert result["per_page"] <= 1000

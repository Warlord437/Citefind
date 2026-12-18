"""Search speed: in-memory vectors and searches that don't wait behind indexing."""

import threading
import time

import numpy as np

from citefind.indexer import run_complete_index
from citefind.memvec import MemoryVectors
from citefind.storage import create_storage


def _wait_ready(qdrant, timeout=10):
    qdrant.preload()
    end = time.time() + timeout
    while not qdrant.memvec.ready and time.time() < end:
        time.sleep(0.02)
    assert qdrant.memvec.ready


def _qdrant_ids(qdrant, vec, k):
    with qdrant._guard():
        points = qdrant.client.query_points(qdrant.collection_name, query=vec, limit=k).points
    return [p.id for p in points]


def test_memory_index_matches_qdrant(config, docs):
    run_complete_index([str(docs)], config=config)
    qdrant, _ = create_storage(config)
    _wait_ready(qdrant)
    assert len(qdrant.memvec) == qdrant.count()

    rng = np.random.default_rng(3)
    for _ in range(5):
        vec = rng.standard_normal(qdrant.dim).tolist()
        mine = [h["chunk_id"] for h in qdrant.vector_search(vec, limit=3)]
        assert mine == _qdrant_ids(qdrant, vec, 3)


def test_memory_index_follows_changes(config, docs):
    run_complete_index([str(docs)], config=config)
    qdrant, catalog = create_storage(config)
    _wait_ready(qdrant)

    (docs / "work" / "notes.txt").write_text("Penguins live on glaciers near the south pole.")
    (docs / "recipes" / "pasta.txt").unlink()
    run_complete_index([str(docs)], config=config)
    assert len(qdrant.memvec) == qdrant.count() == catalog.get_file_stats()["total_chunks"]

    vec = np.random.default_rng(5).standard_normal(qdrant.dim).tolist()
    mine = [h["chunk_id"] for h in qdrant.vector_search(vec, limit=10)]
    assert sorted(mine) == sorted(_qdrant_ids(qdrant, vec, 10))


def test_writes_during_build_are_kept():
    mv = MemoryVectors(4)
    release = threading.Event()

    def pages():
        yield [("a", [1, 0, 0, 0], "f1", "/a"), ("b", [0, 1, 0, 0], "f2", "/b")]
        release.wait(5)

    mv.start_build(pages)
    mv.upsert([("c", [0, 0, 1, 0], "f3", "/c")])
    mv.delete_file_ids(["f1"])
    release.set()
    end = time.time() + 5
    while not mv.ready and time.time() < end:
        time.sleep(0.01)
    hits = mv.search([1, 1, 1, 0], 10)
    assert sorted(h["chunk_id"] for h in hits) == ["b", "c"]


def test_search_does_not_wait_behind_indexing(config, tmp_path, fake_model):
    """A search made during indexing waits for at most one small batch."""
    import citefind.model_loader as ml
    from citefind.api import SearchAPI

    root = tmp_path / "many"
    root.mkdir()
    for i in range(40):
        (root / f"n{i}.txt").write_text(f"Note {i}. " + "Words about budgets and travel. " * 30)

    raw = fake_model.encode

    def slow_encode(texts, **kwargs):
        time.sleep(0.01 * len(texts))  # 32 texts: 0.3 s
        return raw(texts, **kwargs)

    fake_model.encode = slow_encode
    ml._serialize_encode(fake_model)
    config["index"]["embed_batch"] = 32

    api = SearchAPI(config)
    api.run("budget", page=1, per_page=5)
    done = threading.Event()
    worker = threading.Thread(target=lambda: (run_complete_index([str(root)], config=config), done.set()))
    worker.start()
    time.sleep(0.3)
    waits = []
    while not done.is_set():
        start = time.time()
        api.retriever.embed_query(f"travel {len(waits)}")  # a new query each time
        waits.append(time.time() - start)
        time.sleep(0.05)
    worker.join()
    assert waits
    assert max(waits) < 0.6  # never more than one 32-text batch


def test_query_vectors_are_cached(config, fake_model):
    from citefind.api import SearchAPI

    calls = []
    raw = fake_model.encode
    fake_model.encode = lambda texts, **kw: (calls.append(texts), raw(texts, **kw))[1]
    retriever = SearchAPI(config).retriever
    retriever.embed_query("hello world")
    retriever.embed_query("hello world")
    assert len(calls) == 1


def _fts_rows(catalog):
    return catalog.conn.execute("SELECT rowid, chunk_id, text FROM chunks_fts").fetchall()


def test_text_rows_share_chunk_rowids(config, docs):
    run_complete_index([str(docs)], config=config)
    _, catalog = create_storage(config)
    assert catalog.conn.execute("PRAGMA user_version").fetchone()[0] == catalog.SCHEMA_VERSION
    rows = catalog.conn.execute(
        "SELECT c.chunk_id, t.chunk_id FROM chunks c JOIN chunks_fts t ON t.rowid = c.rowid").fetchall()
    assert rows and all(a == b for a, b in rows)
    assert len(rows) == len(_fts_rows(catalog))

    # Deleting a file removes its text rows through the rowid trigger.
    fid = catalog.conn.execute("SELECT file_id FROM files LIMIT 1").fetchone()[0]
    with catalog.transaction():
        catalog.delete_file_in_transaction(fid)
    assert len(_fts_rows(catalog)) == catalog.get_file_stats()["total_chunks"]


def test_old_index_is_upgraded(config, docs):
    from citefind.api import reset_api
    from citefind.storage import close_storage

    run_complete_index([str(docs)], config=config)
    _, catalog = create_storage(config)
    conn = catalog.conn
    chunks = conn.execute("SELECT chunk_id FROM chunks").fetchall()
    # Make it look like an index from before the upgrade: text rows at
    # unrelated rowids, a stale duplicate and an orphan, and the old triggers.
    with catalog.transaction():
        saved = conn.execute("SELECT chunk_id, text, path FROM chunks_fts").fetchall()
        conn.execute("DELETE FROM chunks_fts")
        conn.execute("INSERT INTO chunks_fts (rowid, chunk_id, text, path) VALUES (5000, ?, 'stale text', 'x')",
                     (chunks[0][0],))
        for i, (cid, text, path) in enumerate(saved):
            conn.execute("INSERT INTO chunks_fts (rowid, chunk_id, text, path) VALUES (?, ?, ?, ?)",
                         (9000 + i, cid, text, path))
        conn.execute("INSERT INTO chunks_fts (rowid, chunk_id, text, path) VALUES (99999, 'gone', 'orphan', 'y')")
        conn.execute("DROP TRIGGER chunks_fts_delete")
        conn.execute("""CREATE TRIGGER chunks_fts_delete AFTER DELETE ON chunks
                        BEGIN DELETE FROM chunks_fts WHERE chunk_id = OLD.chunk_id; END""")
    conn.execute("PRAGMA user_version = 0")
    reset_api()
    close_storage()

    _, catalog = create_storage(config)
    assert catalog.conn.execute("PRAGMA user_version").fetchone()[0] == catalog.SCHEMA_VERSION
    rows = _fts_rows(catalog)
    assert len(rows) == len(chunks)  # orphan dropped, duplicate merged
    assert "stale text" not in {r[2] for r in rows}  # the newest text won
    assert catalog.conn.execute("SELECT COUNT(*) FROM orphaned_fts").fetchone()[0] == 0
    assert catalog.conn.execute("SELECT COUNT(*) FROM missing_fts").fetchone()[0] == 0
    trigger = catalog.conn.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'chunks_fts_delete'").fetchone()[0]
    assert "rowid" in trigger

    from citefind.api import SearchAPI
    hits = SearchAPI(config).run("spaghetti tomato", page=1, per_page=5)["items"]
    assert hits and hits[0].path.endswith("pasta.txt")
    assert "spaghetti" in hits[0].snippet.lower()

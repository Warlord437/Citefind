"""Vectors are reused for text the index has already embedded."""

import shutil

from citefind.indexer import BFSIndexer, run_complete_index
from citefind.storage import create_storage


def _count_encoded(monkeypatch):
    """Count the texts sent to the (fake) model."""
    import citefind.indexer

    seen = []
    real = citefind.indexer.get_embedding_model

    def counting(*a, **k):
        model = real(*a, **k)
        if not getattr(model, "_counting", False):
            encode = model.encode

            def enc(texts, *args, **kwargs):
                seen.extend([texts] if isinstance(texts, str) else texts)
                return encode(texts, *args, **kwargs)

            model.encode = enc
            model._counting = True
        return model

    monkeypatch.setattr(citefind.indexer, "get_embedding_model", counting)
    return seen


def _long_text(words=900):
    return " ".join(f"Sentence {i} about soil carbon and street trees." for i in range(words // 8))


def test_a_copy_of_a_file_reuses_its_vectors(config, docs, monkeypatch):
    seen = _count_encoded(monkeypatch)
    (docs / "work" / "report.txt").write_text(_long_text())
    run_complete_index([str(docs)], config=config)
    first = len(seen)
    assert first > 3

    shutil.copy(docs / "work" / "report.txt", docs / "recipes" / "report copy.txt")
    stats = run_complete_index([str(docs)], config=config)
    assert stats.files_processed == 1
    assert len(seen) == first  # nothing new to embed
    assert stats.chunks_reused == stats.chunks_created

    # The copy is searchable through its own vectors.
    qdrant, catalog = create_storage(config)
    assert qdrant.count() == first + stats.chunks_created


def test_editing_a_long_file_embeds_only_the_changed_part(config, docs, monkeypatch):
    seen = _count_encoded(monkeypatch)
    report = docs / "work" / "report.txt"
    report.write_text(_long_text())
    run_complete_index([str(docs)], config=config)
    before = len(seen)

    report.write_text(_long_text() + " A new closing paragraph about rainfall.")
    stats = run_complete_index([str(docs)], config=config)
    assert stats.files_processed == 1
    assert 0 < len(seen) - before < stats.chunks_created  # only the changed end
    assert stats.chunks_reused == stats.chunks_created - (len(seen) - before)


def test_the_same_text_twice_in_one_batch_is_embedded_once(config, docs, monkeypatch):
    seen = _count_encoded(monkeypatch)
    text = _long_text()
    (docs / "work" / "a.txt").write_text(text)
    (docs / "work" / "b.txt").write_text(text)
    stats = run_complete_index([str(docs)], config=config)
    assert len(seen) == len(set(seen))
    assert stats.chunks_reused >= stats.chunks_created // 3


def test_vectors_from_another_model_setting_are_not_reused(config, docs, monkeypatch):
    seen = _count_encoded(monkeypatch)
    (docs / "work" / "report.txt").write_text(_long_text())
    run_complete_index([str(docs)], config=config)
    before = len(seen)

    import citefind.indexer
    # Mark the model the way model_loader marks one running in 8-bit.
    monkeypatch.setattr(citefind.indexer.get_embedding_model(), "_citefind_8bit", True, raising=False)
    shutil.copy(docs / "work" / "report.txt", docs / "recipes" / "copy.txt")
    stats = run_complete_index([str(docs)], config=config)
    assert stats.chunks_reused == 0 and len(seen) - before == stats.chunks_created


def test_old_catalog_gains_vector_keys(config):
    _, catalog = create_storage(config)
    conn = catalog.conn
    conn.execute("DROP INDEX idx_chunks_vector_key")
    conn.execute("ALTER TABLE chunks DROP COLUMN vector_key")
    conn.execute("PRAGMA user_version = 4")
    catalog._init_db()
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 5
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(chunks)")}
    assert "vector_key" in cols
    with BFSIndexer(config):
        pass

"""Chunking: every part of a long document fits what the embedding model reads."""

import copy

from citefind.config import chunk_sizes
from citefind.ids import file_id
from citefind.indexer import BFSIndexer, run_complete_index
from citefind.storage import create_storage


def _chunker(config):
    """An indexer for its chunking methods only, without opening storage."""
    ix = BFSIndexer.__new__(BFSIndexer)
    ix.config = config
    ix.chunk_words, ix.chunk_overlap = chunk_sizes(config)
    return ix


def _cfg(max_tokens=180, overlap=30, seq=256, sentences=True):
    return {
        "index": {"max_tokens": max_tokens, "overlap": overlap, "sentence_chunking": sentences},
        "embedding": {"max_seq_tokens": seq},
    }


def _long_text(n_sentences=200):
    return " ".join(f"Sentence number {i} talks about topic {i} in some detail." for i in range(n_sentences))


def test_old_large_chunk_setting_is_capped_to_the_model():
    words, overlap = chunk_sizes(_cfg(max_tokens=1200, overlap=80))
    assert words <= 256 * 0.7
    assert overlap < words


def test_bigger_model_allows_bigger_chunks():
    small, _ = chunk_sizes(_cfg(max_tokens=1000, seq=256))
    big, _ = chunk_sizes(_cfg(max_tokens=1000, seq=512))
    assert big > small


def test_no_chunk_is_longer_than_the_cap(tmp_path):
    path = tmp_path / "long.txt"
    path.write_text("x")
    for sentences in (True, False):
        ix = _chunker(_cfg(max_tokens=1200, sentences=sentences))
        chunks = ix._chunk_text(_long_text(), path, "f1")
        assert len(chunks) > 5
        assert all(len(c.text.split()) <= ix.chunk_words for c in chunks)


def test_a_sentence_longer_than_a_chunk_is_split(tmp_path):
    path = tmp_path / "table.txt"
    path.write_text("x")
    ix = _chunker(_cfg())
    text = " ".join(f"cell{i}" for i in range(1000))  # no punctuation at all
    chunks = ix._chunk_text(text, path, "f1")
    assert all(len(c.text.split()) <= ix.chunk_words for c in chunks)
    seen = set(" ".join(c.text for c in chunks).split())
    assert {f"cell{i}" for i in range(1000)} <= seen  # nothing dropped


def test_every_word_lands_in_some_chunk(tmp_path):
    path = tmp_path / "long.txt"
    path.write_text("x")
    ix = _chunker(_cfg())
    text = _long_text()
    seen = " ".join(c.text for c in ix._chunk_text(text, path, "f1")).split()
    assert set(text.split()) <= set(seen)


def test_neighbouring_chunks_overlap(tmp_path):
    path = tmp_path / "long.txt"
    path.write_text("x")
    ix = _chunker(_cfg())
    chunks = ix._chunk_text(_long_text(), path, "f1")
    for a, b in zip(chunks, chunks[1:]):
        assert set(a.text.split()[-10:]) & set(b.text.split()[:20])


def test_chunk_settings_are_part_of_the_file_id():
    assert file_id("/a.txt", 1, 2) != file_id("/a.txt", 1, 2, "chunks-v2:179:30")
    assert file_id("/a.txt", 1, 2, "x") == file_id("/a.txt", 1, 2, "x")


class TruncatingEmbedder:
    """Reads only the first 190 words of each text, like a real model with a
    256 word-piece limit, and records which words it actually saw."""

    def __init__(self, inner):
        self.inner = inner
        self.seen = set()

    def get_sentence_embedding_dimension(self):
        return self.inner.get_sentence_embedding_dimension()

    def _cut(self, text):
        words = text.split()[:190]
        self.seen.update(w.strip(".,").lower() for w in words)
        return " ".join(words)

    def encode(self, texts, **kwargs):
        if isinstance(texts, str):
            return self.inner.encode(self._cut(texts), **kwargs)
        return self.inner.encode([self._cut(t) for t in texts], **kwargs)


def _words_the_model_saw(config, docs, monkeypatch, fake_model, max_tokens, seq):
    import citefind.indexer

    model = TruncatingEmbedder(fake_model)
    monkeypatch.setattr(citefind.indexer, "get_embedding_model", lambda *a, **k: model)
    cfg = copy.deepcopy(config)
    cfg["index"]["max_tokens"] = max_tokens
    cfg["embedding"]["max_seq_tokens"] = seq
    filler = " ".join(f"Ordinary filler sentence {i} about nothing much." for i in range(400))
    (docs / "work" / "thesis.txt").write_text(filler + " The zebrafish retina regenerates after injury.")
    run_complete_index([str(docs)], config=cfg)
    return model.seen


def test_the_model_sees_every_part_of_a_long_document(config, docs, monkeypatch, fake_model):
    seen = _words_the_model_saw(config, docs, monkeypatch, fake_model, max_tokens=180, seq=256)
    assert {"zebrafish", "retina", "regenerates", "399"} <= seen


def test_old_chunk_size_left_text_unseen(config, docs, monkeypatch, fake_model):
    # What 1200-word chunks did before the cap: most of each chunk never reached the model.
    seen = _words_the_model_saw(config, docs, monkeypatch, fake_model, max_tokens=1200, seq=4096)
    assert "zebrafish" not in seen


def test_changing_chunk_settings_reindexes_existing_files(config, docs):
    run_complete_index([str(docs)], config=config)
    qdrant, catalog = create_storage(config)
    before = catalog.get_file_stats()["total_files"]

    stats = run_complete_index([str(docs)], config=config)
    assert stats.files_processed == 0  # nothing changed, nothing re-read

    changed = copy.deepcopy(config)
    changed["index"]["max_tokens"] = 40
    changed["index"]["overlap"] = 5
    stats = run_complete_index([str(docs)], config=changed)
    assert stats.files_processed == before
    assert catalog.get_file_stats()["total_files"] == before
    assert qdrant.count() == catalog.get_file_stats()["total_chunks"]

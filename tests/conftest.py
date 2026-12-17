"""Shared test fixtures.

The tests never download a real embedding model. A small deterministic
"hashed bag of words" model stands in for sentence-transformers, which keeps
the suite fast and lets it run offline and in CI.
"""

import hashlib
import re

import numpy as np
import pytest
import yaml

DIM = 384


class FakeEmbedder:
    """Deterministic stand-in for a SentenceTransformer model."""

    def get_sentence_embedding_dimension(self):
        return DIM

    def _vector(self, text):
        vec = np.zeros(DIM, dtype=np.float32)
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            h = int(hashlib.md5(word.encode()).hexdigest(), 16)
            vec[h % DIM] += 1.0
        norm = np.linalg.norm(vec)
        return vec / norm if norm else vec

    def encode(self, texts, convert_to_tensor=False, **kwargs):
        if isinstance(texts, str):
            return self._vector(texts)
        return np.stack([self._vector(t) for t in texts]) if texts else np.zeros((0, DIM))


@pytest.fixture(autouse=True)
def fake_model(monkeypatch):
    model = FakeEmbedder()

    def _get(*args, **kwargs):
        return model

    import search.indexer
    import search.model_loader
    import search.retriever

    monkeypatch.setattr(search.model_loader, "get_embedding_model", _get)
    monkeypatch.setattr(search.indexer, "get_embedding_model", _get)
    monkeypatch.setattr(search.retriever, "get_embedding_model", _get)
    try:
        import search.browser_indexer
        monkeypatch.setattr(search.browser_indexer, "get_embedding_model", _get)
    except Exception:
        pass
    return model


@pytest.fixture
def config_file(tmp_path, monkeypatch):
    """A config.yaml that keeps all data inside the test's temp folder."""
    data = {
        "index": {"paths": [str(tmp_path / "docs")]},
        "qdrant": {"mode": "embedded"},
        "search": {"min_score_threshold": 0.2},
    }
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(data))
    monkeypatch.setenv("LOCAL_AGENT_CONFIG", str(path))
    monkeypatch.setenv("LOCAL_AGENT_HOME", str(tmp_path / "home"))
    for var in ("LA_QDRANT_URL", "LA_QDRANT_MODE", "LA_STORE_PATH"):
        monkeypatch.delenv(var, raising=False)
    yield path
    from search.api import reset_api
    from search.storage import close_storage

    reset_api()
    close_storage()
    from search.memory import close_memory_stores

    close_memory_stores()
    try:
        from web.memory_api import memory_router

        memory_router.reset()
    except ImportError:
        pass


@pytest.fixture
def config(config_file):
    from search.config import get_config

    return get_config()


@pytest.fixture
def docs(tmp_path):
    """A small folder of documents to index."""
    root = tmp_path / "docs"
    (root / "recipes").mkdir(parents=True)
    (root / "work").mkdir()
    (root / ".hidden").mkdir()
    (root / "recipes" / "pasta.txt").write_text(
        "Boil the spaghetti in salted water. Add tomato sauce, garlic and basil."
    )
    (root / "recipes" / "bread.md").write_text(
        "# Sourdough bread\n\nMix flour, water and starter. Bake the loaf in a hot oven."
    )
    (root / "work" / "budget.txt").write_text(
        "Quarterly budget review: marketing spend, hiring plan and travel costs."
    )
    (root / ".hidden" / "secret.txt").write_text("This hidden note should never be indexed.")
    (root / "image.bin").write_bytes(b"\x00\x01\x02")
    return root

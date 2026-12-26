"""Find the source sentences closest in meaning to a claim, with the search model Citefind ships.

Meaning only finds candidates; it never proves or disproves a claim. The
engine certifies a sentence found this way only when the claim check says it
supports the claim, and a sentence found by meaning can't mark a claim
contradicted, because it may be about something else.

    from citefind.engine import closest_by_meaning
    closest_by_meaning(source_text, "The hero of DBZ protects our planet", k=3)

Sentence vectors are kept per source version, so asking again about the same
file costs one claim embedding.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Any, List, Optional

from .locate import MAX_SENTENCE_CHARS, _sentence_dict, sentence_spans
from .sources import SourceText, as_source

MAX_SENTENCES = 5000  # sentences compared per source; a longer source is cut, and says so
TOP_K = 3


def _encode(model, texts: List[str]):
    import numpy as np

    vecs = model.encode(texts, convert_to_tensor=False, show_progress_bar=False, normalize_embeddings=True)
    vecs = np.asarray(vecs, dtype="float32")
    if vecs.ndim == 1:
        vecs = vecs.reshape(1, -1)
    norms = np.linalg.norm(vecs, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return vecs / norms


class MeaningFinder:
    """Closest sentences by meaning, with sentence vectors kept for the last few source versions."""

    CACHE_SIZE = 8

    def __init__(self, model: Any = None, max_sentences: int = MAX_SENTENCES):
        self._model = model
        self.max_sentences = int(max_sentences)
        self._cache: "OrderedDict[tuple, tuple]" = OrderedDict()
        self._lock = threading.Lock()
        self.load_error: Optional[str] = None

    @property
    def model(self):
        if self._model is None:
            from ..model_loader import get_embedding_model, last_load_error

            self._model = get_embedding_model()
            if self._model is None:
                self.load_error = last_load_error() or "the search model could not be loaded"
        return self._model

    def _vectors(self, source: SourceText, model):
        key = (source.path, source.version)
        with self._lock:
            hit = self._cache.get(key) if source.version is not None else None
            if hit is not None:
                self._cache.move_to_end(key)
                return hit
        text = source.text or ""
        spans = [(s, e) for s, e in sentence_spans(text)
                 if e - s <= MAX_SENTENCE_CHARS and any(ch.isalpha() for ch in text[s:e])]
        cut = len(spans) > self.max_sentences
        spans = spans[: self.max_sentences]
        vecs = _encode(model, [" ".join(text[s:e].split()) for s, e in spans]) if spans else None
        out = (spans, vecs, cut)
        if source.version is not None:
            with self._lock:
                self._cache[key] = out
                while len(self._cache) > self.CACHE_SIZE:
                    self._cache.popitem(last=False)
        return out

    def closest(self, source: SourceText, claim: str, k: int = TOP_K) -> List[dict]:
        """Up to ``k`` sentences of ``source`` closest in meaning to ``claim``, closest first.

        Each has ``text``, ``start``, ``end``, ``score`` (cosine similarity,
        -1 to 1) and its page or line. Empty when the model can't load.
        """
        model = self.model
        if model is None or not (claim or "").strip():
            return []
        spans, vecs, cut = self._vectors(source, model)
        if vecs is None or not len(spans):
            return []
        q = _encode(model, [claim.strip()])[0]
        scores = vecs @ q
        order = scores.argsort()[::-1][: max(1, int(k))]
        out = []
        for i in order:
            d = _sentence_dict(source, *spans[int(i)])
            d["score"] = round(float(scores[int(i)]), 4)
            if cut:
                d["searched_first"] = self.max_sentences
            out.append(d)
        return out


_default = MeaningFinder()


def closest_by_meaning(source: Any, claim: str, k: int = TOP_K, model: Any = None) -> List[dict]:
    """The ``k`` sentences of ``source`` closest in meaning to ``claim``. See ``MeaningFinder.closest``.

    ``source`` is a ``SourceText``, plain text, or a list of sentences.
    """
    finder = _default if model is None else MeaningFinder(model)
    return finder.closest(as_source(source), claim, k)

"""The claim check: does the claim say what its source says?

A quote that is found proves the words exist, not that the claim says the
same thing: "Thomas K. Tipton was born in 1968" can quote a sentence about
Thomas Warburton. Two parts deal with that.

* :func:`differences` lines up the claim's words against the quoted words
  and returns where the claim says something the source doesn't, such as
  "evening coffee" where the source says "morning tea". It needs no model,
  runs on every fact and never blocks one: it explains.
* :class:`ClaimJudge` is optional (``engine.claim_check: contradiction``). A
  natural language inference model reads the paragraph around the quote and
  the claim and gives the probability that they can't both be true. At
  ``engine.claim_check_threshold`` or more, the fact stays a draft. A
  similarity score would not do: "evening coffee" and "morning tea" are close
  in meaning (both drinks at a time of day) but say different things.

The judge needs ``pip install "citefind[claim-check]"`` (transformers and
torch) and downloads its model on first use. The model is English, so claims
mostly in other scripts skip the judge and go through the quote check alone.
"""

from __future__ import annotations

import difflib
import importlib.util
import re
import threading
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .locate import _STOPWORDS

DEFAULT_MODEL = "MoritzLaurer/DeBERTa-v3-large-mnli-fever-anli-ling-wanli"
DEFAULT_THRESHOLD = 0.5
MODES = ("off", "contradiction")
PREMISE_CHARS = 1500  # the most of the paragraph around a quote the judge reads
MAX_DIFFERENCES = 8

_TOKEN = re.compile(r"\w+(?:[-\u2010-\u2015'\u2019.]\w+)*", re.UNICODE)


def _tokens(text: str) -> List[str]:
    return _TOKEN.findall(text or "")


def differences(claim: str, source: str) -> Dict[str, Any]:
    """Where ``claim`` says something ``source`` doesn't, word by word.

    Returns ``{"differences": [...], "reworded": bool}``. Each difference is
    ``{"claim": "evening coffee", "source": "morning tea"}`` for a swap, or
    ``{"claim": "in 2009", "source": ""}`` for words only the claim has.
    Words only the source has are left out: a quote is often longer than the
    claim. A claim word counts only when the source has it nowhere, so a claim
    that puts the source's words in another order shows nothing. When less
    than half the claim's words line up with the source, the claim is a
    rewording, a word-level comparison means little, and ``reworded`` is true
    with no differences.
    """
    c, s = _tokens(claim), _tokens(source)
    if not c or not s:
        return {"differences": [], "reworded": bool(c)}
    cl = [w.lower() for w in c]
    sl = [w.lower() for w in s]
    matcher = difflib.SequenceMatcher(None, cl, sl, autojunk=False)
    matched = sum(b.size for b in matcher.get_matching_blocks())
    if matched / len(cl) < 0.5:
        return {"differences": [], "reworded": True}
    present = set(sl)

    def new_words(words: Sequence[str]) -> bool:
        return any(w.lower() not in _STOPWORDS and w.lower() not in present for w in words)

    out: List[Dict[str, str]] = []
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "replace" and new_words(c[i1:i2]):
            out.append({"claim": " ".join(c[i1:i2]), "source": " ".join(s[j1:j2])})
        elif op == "delete" and new_words(c[i1:i2]):
            out.append({"claim": " ".join(c[i1:i2]), "source": ""})
    return {"differences": out[:MAX_DIFFERENCES], "reworded": False}


def describe(diffs: Sequence[Dict[str, str]]) -> str:
    """``claim says "evening coffee", source says "morning tea"``, joined with semicolons."""
    parts = []
    for d in diffs:
        if d.get("source"):
            parts.append(f'claim says "{d["claim"]}", source says "{d["source"]}"')
        else:
            parts.append(f'only the claim says "{d["claim"]}"')
    return "; ".join(parts)


_BOUNDARY = re.compile(r"(?<=[.!?\u3002])\s+|\n\s*\n|\f")


def paragraph_around(text: str, start: int, end: int, limit: int = PREMISE_CHARS) -> str:
    """The sentences holding ``text[start:end]``, with one more on each side, within its paragraph.

    Indexed documents come back as one run of words with no paragraph breaks,
    so "paragraph" here means the quote's sentences plus their neighbours.
    Where the text keeps blank lines, the context stops at them. The result is
    at most about ``limit`` characters, cut around the quote.
    """
    lo_win, hi_win = max(0, start - limit), min(len(text), end + limit)
    before = [lo_win] + [m.end() for m in _BOUNDARY.finditer(text, lo_win, start)]
    after = [m.start() for m in _BOUNDARY.finditer(text, end, hi_win)] + [hi_win]
    blank_before = [m.end() for m in re.finditer(r"\n\s*\n|\f", text[lo_win:start])]
    blank_after = [m.start() for m in re.finditer(r"\n\s*\n|\f", text[end:hi_win])]
    lo = before[-2] if len(before) >= 2 else before[-1]
    hi = after[1] if len(after) >= 2 else after[0]
    if blank_before:
        lo = max(lo, lo_win + blank_before[-1])
    if blank_after:
        hi = min(hi, end + blank_after[0])
    if hi - lo > limit:
        room = max(0, limit - (end - start)) // 2
        lo, hi = max(lo, start - room), min(hi, end + room)
        while lo < start and lo > 0 and not text[lo - 1].isspace():
            lo += 1
        while hi > end and hi < len(text) and not text[hi].isspace():
            hi -= 1
    return " ".join(text[lo:hi].split())


def mostly_latin(text: str) -> bool:
    """True when most letters are Latin script, the only one the default model reads."""
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return True
    return sum(1 for ch in letters if ord(ch) < 0x250 or 0x1E00 <= ord(ch) <= 0x1EFF) / len(letters) >= 0.5


def available() -> bool:
    return all(importlib.util.find_spec(m) is not None for m in ("transformers", "torch"))


class ClaimJudge:
    """An NLI model, loaded on first use and shared by every thread."""

    def __init__(self, model: str = DEFAULT_MODEL, threshold: float = DEFAULT_THRESHOLD):
        self.model_name = model or DEFAULT_MODEL
        self.threshold = float(threshold)
        self._lock = threading.Lock()
        self._model = None
        self._tok = None

    def _load(self) -> None:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        self._torch = torch
        self._tok = AutoTokenizer.from_pretrained(self.model_name)
        self._model = AutoModelForSequenceClassification.from_pretrained(self.model_name).eval()
        labels = {i: str(lbl).lower() for i, lbl in self._model.config.id2label.items()}
        self._entail = next(i for i, lbl in labels.items() if "entail" in lbl)
        self._contra = next(i for i, lbl in labels.items() if "contra" in lbl)

    def scores(self, pairs: Sequence[Tuple[str, str]]) -> List[Tuple[float, float]]:
        """(entailment, contradiction) probability for each (premise, claim)."""
        if not pairs:
            return []
        with self._lock:
            if self._model is None:
                self._load()
            enc = self._tok([p for p, _ in pairs], [c for _, c in pairs], truncation="only_first",
                            max_length=512, padding=True, return_tensors="pt")
            with self._torch.no_grad():
                probs = self._model(**enc).logits.softmax(-1)
        return [(float(p[self._entail]), float(p[self._contra])) for p in probs]


def judge_from_config(engine_config: Dict[str, Any]) -> Optional[ClaimJudge]:
    """The configured judge, or None when ``engine.claim_check`` is off."""
    mode = str(engine_config.get("claim_check") or "off").strip().lower()
    if mode in ("off", "false", "no", "0", "none"):
        return None
    if mode not in MODES:
        raise ValueError(f"engine.claim_check must be one of {', '.join(MODES)}, not {mode!r}")
    if not available():
        raise RuntimeError('engine.claim_check is on, but its model needs extra packages: '
                           'pip install "citefind[claim-check]"')
    return ClaimJudge(engine_config.get("claim_check_model") or DEFAULT_MODEL,
                      engine_config.get("claim_check_threshold", DEFAULT_THRESHOLD))

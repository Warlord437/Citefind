"""Text normalisation for quote matching.

PDF and code text rarely match a quote byte for byte: ligatures (``ﬁ``),
curly quotes, line-break hyphens (``exam- ple``), soft hyphens and runs of
spaces all differ between what a reader copies and what an extractor
returns. Both the source text and the quote go through :func:`normalize`,
and the result keeps a map from every normalised character back to the
original text, so a match can be reported at its real position.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import List

_TRANSLATE = {
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'", "\u2032": "'",
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u201f": '"', "\u2033": '"',
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-",
    "\u00a0": " ", "\u2009": " ", "\u202f": " ", "\u2007": " ",
}
_DROP = {"\u00ad", "\u200b", "\u200c", "\u200d", "\ufeff"}  # soft hyphen and zero-width marks


@dataclass
class Normalized:
    """Normalised text plus, for each of its characters, the index in the original."""

    text: str
    origin: List[int]

    def span_in_original(self, start: int, end: int) -> tuple:
        """Original ``[start, end)`` covering normalised ``[start, end)``."""
        if start >= end or not self.origin:
            return (0, 0)
        return (self.origin[start], self.origin[end - 1] + 1)


def normalize(text: str) -> Normalized:
    """Case-folded, NFKC text with quotes, dashes, spaces and hyphen breaks unified."""
    out: List[str] = []
    origin: List[int] = []
    pending_space = False
    for i, ch in enumerate(text or ""):
        if ch in _DROP:
            continue
        ch = _TRANSLATE.get(ch, ch)
        if ch.isspace():
            pending_space = bool(out)
            continue
        for piece in unicodedata.normalize("NFKC", ch).casefold():
            if piece.isspace():
                pending_space = bool(out)
                continue
            if pending_space:
                # "exam- ple" or "exam-\nple": a hyphen at a line break joins the word.
                if out and out[-1] == "-" and ch.isalpha() and ch.islower() and len(out) > 1 \
                        and out[-2].isalpha():
                    out.pop()
                    origin.pop()
                else:
                    out.append(" ")
                    origin.append(i)
                pending_space = False
            out.append(piece)
            origin.append(i)
    return Normalized("".join(out), origin)


_WORD = re.compile(r"\w+", re.UNICODE)


def words(text: str) -> List[str]:
    """Normalised word tokens, used for the fuzzy fallback and for claims."""
    return _WORD.findall(normalize(text).text)

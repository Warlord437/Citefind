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
from typing import List, Optional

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
    ends: Optional[List[int]] = None  # where each character's source ends (after combining marks)

    def span_in_original(self, start: int, end: int) -> tuple:
        """Original ``[start, end)`` covering normalised ``[start, end)``."""
        if start >= end or not self.origin:
            return (0, 0)
        last = self.ends[end - 1] if self.ends else self.origin[end - 1] + 1
        return (self.origin[start], last)


# Compatibility forms that NFKC may fold without changing what the text says:
# ligatures (U+FB01), fullwidth and halfwidth forms, no-break spaces, Arabic
# presentation forms, and styled letters. Superscripts, subscripts, fractions,
# circled and squared forms are left alone, because folding them changes the
# meaning: "10\u00b2" is 100, not 102.
_FOLDABLE_TAGS = ("<compat>", "<wide>", "<narrow>", "<noBreak>", "<font>", "<initial>", "<medial>",
                  "<final>", "<isolated>", "<small>", "<vertical>")
_KEEP_TAGS = ("<super>", "<sub>", "<fraction>", "<circle>", "<square>")


def _fold(cluster: str) -> str:
    """One character with its combining marks, composed (NFC), with safe compatibility folding."""
    cluster = unicodedata.normalize("NFC", cluster)
    out = []
    for ch in cluster:
        tag = unicodedata.decomposition(ch)
        if tag.startswith(_KEEP_TAGS):
            out.append(ch)
        elif tag.startswith("<"):
            out.append(unicodedata.normalize("NFKC", ch) if tag.startswith(_FOLDABLE_TAGS) else ch)
        else:
            out.append(ch)
    return unicodedata.normalize("NFC", "".join(out))


def _clusters(text: str):
    """(index of the first character, base character plus the combining marks after it)."""
    i, n = 0, len(text)
    while i < n:
        j = i + 1
        while j < n and unicodedata.combining(text[j]):
            j += 1
        yield i, text[i:j]
        i = j


# Stands where a hyphen at a line break was ("exam-" + newline + "ple", or the
# soft-hyphen mark some PDF extractors emit). Matching tries the text both with
# it removed ("example") and as a real hyphen ("state-of-the-art").
OPTIONAL_HYPHEN = "\ufffe"
_PDF_SOFT_HYPHEN = "\x02"  # pypdfium2 marks a hyphen at a line end this way
_MARKUP = frozenset("*`")


def normalize(text: str, *, casefold: bool = True, markup: bool = False) -> Normalized:
    """Text with case, ligatures, quotes, dashes, spaces and hyphen breaks unified.

    ``casefold=False`` keeps case, for code. ``markup=True`` drops Markdown
    emphasis and code marks (``*`` and backticks), for documents, so a quote
    copied from rendered Markdown matches the raw file. Every character keeps a
    pointer to where it came from in ``text``, so a match can be reported at
    its real position.
    """
    out: List[str] = []
    origin: List[int] = []
    ends: List[int] = []
    pending_space = False
    swallow_space = False
    for i, cluster in _clusters(text or ""):
        ch = cluster[0]
        if ch == _PDF_SOFT_HYPHEN:
            if out and out[-1].isalnum():
                out.append(OPTIONAL_HYPHEN)
                origin.append(i)
                ends.append(i + 1)
                swallow_space = True
            continue
        if ch in _DROP or (markup and ch in _MARKUP):
            continue
        ch = _TRANSLATE.get(ch, ch)
        if ch.isspace():
            pending_space = bool(out) and not swallow_space
            continue
        folded = _fold(ch + cluster[1:])
        for piece in (folded.casefold() if casefold else folded):
            if piece.isspace():
                pending_space = bool(out)
                continue
            if pending_space:
                # "exam- ple", "state-of-the-\nart": a hyphen at a line break may be
                # a printed break or a real hyphen; mark it so both readings match.
                if out and out[-1] == "-" and piece.isalnum() and len(out) > 1 and out[-2].isalnum():
                    out[-1] = OPTIONAL_HYPHEN
                else:
                    out.append(" ")
                    origin.append(i)
                    ends.append(i)
                pending_space = False
            swallow_space = False
            out.append(piece)
            origin.append(i)
            ends.append(i + len(cluster))
    return Normalized("".join(out), origin, ends)


def readings(n: Normalized) -> List[Normalized]:
    """``n`` with each optional hyphen removed, and with each one as a real hyphen."""
    if OPTIONAL_HYPHEN not in n.text:
        return [n]
    joined = [(c, o, e) for c, o, e in zip(n.text, n.origin, n.ends or n.origin) if c != OPTIONAL_HYPHEN]
    hyphen = [("-" if c == OPTIONAL_HYPHEN else c, o, e) for c, o, e in zip(n.text, n.origin, n.ends or n.origin)]
    out = []
    for rows in (joined, hyphen):
        out.append(Normalized("".join(r[0] for r in rows), [r[1] for r in rows], [r[2] for r in rows]))
    return out


def is_word_char(ch: str) -> bool:
    """Letters, digits and marks: the characters a quote must not start or end inside of."""
    return bool(ch) and (ch.isalnum() or ch == "_" or unicodedata.category(ch).startswith("M"))


_WORD = re.compile(r"\w+", re.UNICODE)


def words(text: str) -> List[str]:
    """Normalised word tokens, used for the fuzzy fallback and for claims."""
    return _WORD.findall(normalize(text).text)

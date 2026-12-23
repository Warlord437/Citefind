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
from array import array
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


_NON_SPACE = re.compile(r"\S+")


def normalize(text: str, *, casefold: bool = True, markup: bool = False, fold_quotes: bool = False) -> Normalized:
    """Text with case, ligatures, quotes, dashes, spaces and hyphen breaks unified.

    ``casefold=False`` keeps case, for code. ``markup=True`` drops Markdown
    emphasis and code marks (``*`` and backticks), for documents, so a quote
    copied from rendered Markdown matches the raw file. ``fold_quotes=True``
    turns every double quote mark into a single one, for documents, so a
    quote that says '24' matches a source that says "24": agents that write
    JSON swap one for the other to avoid escaping. Every character keeps a
    pointer to where it came from in ``text``, so a match can be reported at
    its real position.

    Plain ASCII words, which are most of any English text, take a fast path
    that handles a whole word at once; other words go character by character.
    """
    text = text or ""
    parts: List[str] = []
    origin = array("q")
    ends = array("q")
    last = ""       # the last character written
    before = ""     # the one before it
    pending_space = False
    swallow_space = False

    def join_or_space(first: str, at: int) -> None:
        # Called before writing a word's first character after whitespace.
        nonlocal last
        if last == "-" and first.isalnum() and before.isalnum():
            # "exam- ple", "state-of-the-\nart": a hyphen at a line break may be a
            # printed break or a real hyphen; mark it so both readings match.
            parts[-1] = parts[-1][:-1] + OPTIONAL_HYPHEN
            last = OPTIONAL_HYPHEN
        else:
            parts.append(" ")
            origin.append(at)
            ends.append(at)
            _push(" ")

    def _push(ch: str) -> None:
        nonlocal last, before
        before, last = last, ch

    for m in _NON_SPACE.finditer(text):
        word, start = m.group(), m.start()
        if m.start() > 0 or parts:
            # Whitespace came before this word, unless it starts the text.
            pending_space = bool(parts) and not swallow_space
        if word.isascii() and "\x02" not in word and not (markup and ("*" in word or "`" in word)) \
                and word.isprintable():
            w = word.lower() if casefold else word
            if fold_quotes and '"' in w:
                w = w.replace('"', "'")
            if pending_space:
                join_or_space(w[0], start)
                pending_space = False
            parts.append(w)
            swallow_space = False
            origin.extend(range(start, start + len(w)))
            ends.extend(range(start + 1, start + len(w) + 1))
            if len(w) >= 2:
                before, last = w[-2], w[-1]
            else:
                _push(w)
            continue
        for i, cluster in _clusters(word):
            i += start
            ch = cluster[0]
            if ch == _PDF_SOFT_HYPHEN:
                if parts and last.isalnum():
                    parts.append(OPTIONAL_HYPHEN)
                    origin.append(i)
                    ends.append(i + 1)
                    _push(OPTIONAL_HYPHEN)
                    swallow_space = True
                continue
            if ch in _DROP or (markup and ch in _MARKUP) or (not ch.isprintable() and not ch.isspace()):
                continue
            ch = _TRANSLATE.get(ch, ch)
            if fold_quotes and ch == '"':
                ch = "'"
            if ch.isspace():
                pending_space = bool(parts) and not swallow_space
                continue
            folded = _fold(ch + cluster[1:])
            for piece in (folded.casefold() if casefold else folded):
                if piece.isspace():
                    pending_space = bool(parts)
                    continue
                if pending_space:
                    join_or_space(piece, i)
                    pending_space = False
                swallow_space = False
                parts.append(piece)
                origin.append(i)
                ends.append(i + len(cluster))
                _push(piece)
    return Normalized("".join(parts), origin, ends)


def readings(n: Normalized) -> List[Normalized]:
    """``n`` with each optional hyphen removed, and with each one as a real hyphen."""
    if OPTIONAL_HYPHEN not in n.text:
        return [n]
    ends = n.ends if n.ends is not None else array("q", (o + 1 for o in n.origin))
    hyphen = Normalized(n.text.replace(OPTIONAL_HYPHEN, "-"), n.origin, ends)
    origin, new_ends = array("q"), array("q")
    pos = 0
    text = n.text
    while True:
        k = text.find(OPTIONAL_HYPHEN, pos)
        stop = len(text) if k == -1 else k
        origin.extend(n.origin[pos:stop])
        new_ends.extend(ends[pos:stop])
        if k == -1:
            break
        pos = k + 1
    joined = Normalized(text.replace(OPTIONAL_HYPHEN, ""), origin, new_ends)
    return [joined, hyphen]


def is_word_char(ch: str) -> bool:
    """Letters, digits and marks: the characters a quote must not start or end inside of."""
    return bool(ch) and (ch.isalnum() or ch == "_" or unicodedata.category(ch).startswith("M"))


_WORD = re.compile(r"\w+", re.UNICODE)


def words(text: str) -> List[str]:
    """Normalised word tokens, used for the fuzzy fallback and for claims."""
    return _WORD.findall(normalize(text).text)

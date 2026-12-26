"""Find a quote in a source's text."""

from __future__ import annotations

import re
from typing import Any, List, Optional, Sequence, Tuple

from .normalize import Normalized, is_word_char, normalize, readings
from .sources import CODE, DOCUMENT, SourceText, as_source

_QUOTE_MARKS = "\"'"


def normalize_for(kind: Optional[str], text: str) -> Normalized:
    """Normalisation for a kind of source: code keeps case, its * and backticks, and ' apart from "."""
    if kind == CODE:
        return normalize(text, casefold=False)
    return normalize(text, markup=True, fold_quotes=True)


def clean_quote(kind: Optional[str], quote: str) -> Normalized:
    """The quote as it will be matched: normalised, without quotation marks wrapped around it."""
    q = normalize_for(kind, quote)
    text = q.text
    lo, hi = 0, len(text)
    while lo < hi and text[lo] == " ":
        lo += 1
    while hi > lo and text[hi - 1] == " ":
        hi -= 1
    if kind != CODE and hi - lo >= 2 and text[lo] in _QUOTE_MARKS and text[hi - 1] == text[lo]:
        lo, hi = lo + 1, hi - 1
        while lo < hi and text[lo] == " ":
            lo += 1
        while hi > lo and text[hi - 1] == " ":
            hi -= 1
    if kind != CODE:
        # An ellipsis at either end says the sentence goes on, as in the quotes
        # cite_sources cuts from long passages; it is not part of the text.
        lo, hi = _strip_ellipsis(text, lo, hi)
    ends = q.ends or q.origin
    return Normalized(text[lo:hi], q.origin[lo:hi], ends[lo:hi])


def _strip_ellipsis(text: str, lo: int, hi: int) -> Tuple[int, int]:
    def dots(i: int, step: int, limit: int) -> int:
        n = 0
        while i != limit and text[i] in ".\u2026":
            n += 3 if text[i] == "\u2026" else 1
            i += step
        return n

    while lo < hi:
        n, i = dots(lo, 1, hi), lo
        if n < 3:
            break
        while i < hi and text[i] in ".\u2026":
            i += 1
        lo = i
        while lo < hi and text[lo] == " ":
            lo += 1
    while hi > lo:
        n, i = dots(hi - 1, -1, lo - 1), hi
        if n < 3:
            break
        while i > lo and text[i - 1] in ".\u2026":
            i -= 1
        hi = i
        while hi > lo and text[hi - 1] == " ":
            hi -= 1
    return lo, hi


def _matches(h: str, q: str) -> List[Tuple[int, int]]:
    out: List[Tuple[int, int]] = []
    edge_start, edge_end = is_word_char(q[0]), is_word_char(q[-1])
    start = h.find(q)
    while start != -1:
        end = start + len(q)
        clean_left = not (edge_start and start > 0 and is_word_char(h[start - 1]))
        clean_right = not (edge_end and end < len(h) and is_word_char(h[end]))
        # A number continues through a decimal point or a thousands comma: "10" is not in "10,000".
        if clean_right and q[-1].isdigit() and end + 1 < len(h) and h[end] in ".," and h[end + 1].isdigit():
            clean_right = False
        if clean_left and q[0].isdigit() and start > 1 and h[start - 1] in ".," and h[start - 2].isdigit():
            clean_left = False
        if clean_left and clean_right:
            out.append((start, end))
        start = h.find(q, start + 1)
    return out


def match_kind(source: SourceText) -> Optional[str]:
    """How quotes are matched in ``source``: a prose file under a code root matches like a document."""
    kind = getattr(source, "kind", None)
    return DOCUMENT if kind == CODE and getattr(source, "prose", False) else kind


def source_readings(source: SourceText) -> List[Normalized]:
    """The normalised readings of a source's text, which the engine caches per version."""
    return readings(normalize_for(match_kind(source), source.text))


def find_quote(source: SourceText, quote: str, near: Optional[dict] = None,
               hay: Optional[List[Normalized]] = None) -> List[Tuple[int, int]]:
    """Every place ``quote`` occurs in ``source``, as original-text spans.

    Matching is exact after normalisation (case for documents, ligatures,
    quote marks, dashes, spaces and line-break hyphens), never fuzzy: a fact is
    only as good as the words it can point to. A match must also start and end
    on a word boundary, so "safe to deploy" is not found in "unsafe to deploy"
    and "dose was 10" is not found in "dose was 100". Code keeps its case. When
    ``near`` names a page or line, matches there come first.
    """
    kind = match_kind(source)
    q = clean_quote(kind, quote)
    if not q.text:
        return []
    spans: List[Tuple[int, int]] = []
    seen = set()
    for h in (hay if hay is not None else source_readings(source)):
        for qr in readings(q):
            if not qr.text:
                continue
            for start, end in _matches(h.text, qr.text):
                span = h.span_in_original(start, end)
                if span not in seen:
                    seen.add(span)
                    spans.append(span)
    spans.sort()
    if near and spans:
        def distance(span):
            loc = source.locate(*span)
            for key in ("page", "line_start"):
                if key in near and key in loc:
                    return abs(int(loc[key]) - int(near[key]))
            return 0
        spans.sort(key=distance)
    return spans


_STOPWORDS = frozenset("""
a an the and or but nor so yet of in on at to for from by with without about as into onto over under
than then that this these those there here it its is are was were be been being am do does did done
have has had having i me my we our you your he him his she her they them their one ones all any some
no not only also very just more most such each other same own can could will would shall should may
might must if when while where who whom whose which what how why up down out off again further once
""".split())


def _is_cjk(ch: str) -> bool:
    o = ord(ch)
    return (0x3040 <= o <= 0x30FF or 0x3400 <= o <= 0x4DBF or 0x4E00 <= o <= 0x9FFF
            or 0xAC00 <= o <= 0xD7AF or 0xF900 <= o <= 0xFAFF or 0x20000 <= o <= 0x2FA1F)


def quote_problem(kind: Optional[str], quote: str, min_words: int) -> Optional[str]:
    """Why ``quote`` is too weak to certify anything, or None.

    Words are counted between spaces, so "1.2.3.4" is one word. In Chinese,
    Japanese and Korean text, every two characters count as a word. A code
    quote can instead be one line of at least 12 characters other than
    spaces, such as ``MAX_RETRIES = 3``. Prose needs at least two words that
    carry meaning, so "one of the best" proves nothing.
    """
    q = readings(clean_quote(kind, quote))[0].text
    tokens = q.split()
    cjk = sum(1 for ch in q if _is_cjk(ch))
    plain = [t for t in ("".join(ch for ch in tok if not _is_cjk(ch)) for tok in tokens) if t]
    n = len(plain) + (cjk + 1) // 2
    if kind == CODE:
        if n >= min_words or (len(tokens) >= 2 and sum(len(t) for t in tokens) >= 12):
            return None
        return f"quote too short: {n} words, at least {min_words} needed (or one line of 12 characters)"
    if n < min_words:
        return f"quote too short: {n} words, at least {min_words} needed"
    if not cjk:
        content = [t for t in plain if t.strip(".,;:!?()[]{}\"'").lower() not in _STOPWORDS]
        if len(content) < 2:
            return "quote is mostly common words; it needs at least two words that carry meaning"
    return None


_SENTENCE_END = re.compile(r"(?<=[.!?\u3002])\s+|\n\s*\n|\f")
MAX_SENTENCE_CHARS = 600


def _meaningful(text: str) -> set:
    return {w for w in re.findall(r"\w+", (text or "").lower()) if w not in _STOPWORDS}


def best_sentence(source: SourceText, wanted: Sequence[str], min_share: float = 0.5) -> Optional[dict]:
    """The source sentence holding the largest share of the meaningful words of any text in ``wanted``.

    Returns its ``text`` (spaces collapsed), ``share``, ``start`` and ``end``
    (offsets in the source's text) and its page or line, or None when no
    sentence holds ``min_share`` of any of them. Texts with fewer than two
    meaningful words are ignored.
    """
    wants = [w for w in (_meaningful(x) for x in wanted) if len(w) >= 2]
    if not wants:
        return None
    text = source.text or ""
    best, best_score, pos = None, 0.0, 0
    for m in list(_SENTENCE_END.finditer(text)) + [None]:
        end = m.start() if m else len(text)
        start = pos
        pos = m.end() if m else len(text)
        piece = text[start:end]
        if not piece.strip() or len(piece) > MAX_SENTENCE_CHARS:
            continue
        have = set(re.findall(r"\w+", piece.lower()))
        score = max(len(w & have) / len(w) for w in wants)
        if score > best_score:
            best, best_score = (start, end), score
    if best is None or best_score < min_share:
        return None
    start, end = best
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    out = {"text": " ".join(text[start:end].split()), "share": round(best_score, 2), "start": start, "end": end}
    loc = source.locate(start, end)
    for key in ("page", "line_start"):
        if loc.get(key):
            out[key] = loc[key]
    return out


def sentence_spans(text: str) -> List[tuple]:
    """(start, end) of every sentence in ``text``, with the spaces around it trimmed."""
    out, pos = [], 0
    for m in list(_SENTENCE_END.finditer(text or "")) + [None]:
        end = m.start() if m else len(text or "")
        start = pos
        pos = m.end() if m else len(text or "")
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end - 1].isspace():
            end -= 1
        if end > start:
            out.append((start, end))
    return out


def _sentence_dict(source: SourceText, start: int, end: int) -> dict:
    text = source.text or ""
    out = {"text": " ".join(text[start:end].split()), "start": start, "end": end}
    loc = source.locate(start, end)
    for key in ("page", "line_start"):
        if loc.get(key):
            out[key] = loc[key]
    return out


def sentence_around(source: Any, start: int, end: int, claim: Optional[str] = None) -> Optional[dict]:
    """The whole sentence holding ``source.text[start:end]``, so a quoted fragment keeps its subject.

    ``source`` is a ``SourceText`` or plain text.

    With ``claim``, the sentence before or after is taken instead when it
    holds more of the claim's meaningful words (the claim check reads all
    three), and ``neighbour`` says which was taken. Returns ``text``,
    ``start``, ``end`` and the page or line, or None for an empty source.
    """
    source = as_source(source)
    spans = sentence_spans(source.text or "")
    if not spans:
        return None
    hold = [i for i, (s, e) in enumerate(spans) if s < max(end, start + 1) and e > start]
    if not hold:
        return None
    lo, hi = hold[0], hold[-1]
    best = (spans[lo][0], spans[hi][1])
    which = "same"
    if claim:
        want = _meaningful(claim)
        if want:
            text = source.text or ""

            def share(span):
                return len(want & set(re.findall(r"\w+", text[span[0]:span[1]].lower()))) / len(want)

            top = share(best)
            for label, i in (("before", lo - 1), ("after", hi + 1)):
                if 0 <= i < len(spans) and len(text[spans[i][0]:spans[i][1]]) <= MAX_SENTENCE_CHARS \
                        and share(spans[i]) > top:
                    best, top, which = spans[i], share(spans[i]), label
    out = _sentence_dict(source, *best)
    out["neighbour"] = which
    return out


def closest_sentence(source: SourceText, quote: str) -> Optional[dict]:
    """The source sentence sharing the most of ``quote``'s meaningful words, if it shares half or more.

    Offered when a quote isn't found, so an agent can quote the real words
    instead. It is a sentence to read, not proof.
    """
    out = best_sentence(source, [quote], 0.5)
    if out:
        out.pop("start")
        out.pop("end")
    return out

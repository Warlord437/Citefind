"""Find a quote in a source's text."""

from __future__ import annotations

from typing import List, Optional, Tuple

from .normalize import is_word_char, normalize
from .sources import SourceText


def find_quote(source: SourceText, quote: str, near: Optional[dict] = None) -> List[Tuple[int, int]]:
    """Every place ``quote`` occurs in ``source``, as original-text spans.

    Matching is exact after normalisation (case, ligatures, quote marks,
    dashes, spaces and line-break hyphens), never fuzzy: a fact is only as
    good as the words it can point to. A match must also start and end on a
    word boundary, so "safe to deploy" is not found in "unsafe to deploy" and
    "dose was 10" is not found in "dose was 100". When ``near`` names a page
    or line, matches there come first.
    """
    q = normalize(quote).text.strip()
    if not q:
        return []
    hay = normalize(source.text)
    spans: List[Tuple[int, int]] = []
    h = hay.text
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
            spans.append(hay.span_in_original(start, end))
        start = h.find(q, start + 1)
    if near and spans:
        def distance(span):
            loc = source.locate(*span)
            for key in ("page", "line_start"):
                if key in near and key in loc:
                    return abs(int(loc[key]) - int(near[key]))
            return 0
        spans.sort(key=distance)
    return spans

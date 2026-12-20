"""Find a quote in a source's text."""

from __future__ import annotations

from typing import List, Optional, Tuple

from .normalize import normalize
from .sources import SourceText


def find_quote(source: SourceText, quote: str, near: Optional[dict] = None) -> List[Tuple[int, int]]:
    """Every place ``quote`` occurs in ``source``, as original-text spans.

    Matching is exact after normalisation (case, ligatures, quote marks,
    dashes, spaces and line-break hyphens), never fuzzy: a fact is only as
    good as the words it can point to. When ``near`` names a page or line,
    matches there come first.
    """
    q = normalize(quote).text.strip()
    if not q:
        return []
    hay = normalize(source.text)
    spans: List[Tuple[int, int]] = []
    start = hay.text.find(q)
    while start != -1:
        spans.append(hay.span_in_original(start, start + len(q)))
        start = hay.text.find(q, start + 1)
    if near and spans:
        def distance(span):
            loc = source.locate(*span)
            for key in ("page", "line_start"):
                if key in near and key in loc:
                    return abs(int(loc[key]) - int(near[key]))
            return 0
        spans.sort(key=distance)
    return spans

"""Words and sentences in any script.

Python's ``\\w`` leaves out combining marks, so it cuts Bengali, Hindi and
other Indic words apart at every vowel sign ("বাংলা" would become "ব", "ংল").
These patterns keep a word's marks with it, and count the danda (।, ॥) and
the CJK full stops as sentence ends.
"""

import re
import sys
import unicodedata


def _mark_class() -> str:
    marks = [chr(c) for c in range(sys.maxunicode + 1)
             if not 0xD800 <= c <= 0xDFFF and unicodedata.category(chr(c)).startswith("M")]
    # Collapse runs of code points into ranges to keep the pattern short.
    out, start, prev = [], None, None
    for ch in marks:
        c = ord(ch)
        if start is None:
            start = prev = c
        elif c == prev + 1:
            prev = c
        else:
            out.append((start, prev))
            start = prev = c
    if start is not None:
        out.append((start, prev))
    return "".join(re.escape(chr(a)) if a == b else f"{re.escape(chr(a))}-{re.escape(chr(b))}" for a, b in out)


MARKS = _mark_class()
# Letters, digits, underscore and combining marks.
WORD = re.compile(rf"[\w{MARKS}]+")
# The same, plus apostrophes and hyphens inside a word ("don't", "state-of-the-art").
WORD_WITH_JOINERS = re.compile(rf"[\w{MARKS}'-]+")
# Sentence ends: . ! ? and the danda, double danda and CJK full stops.
SENTENCE_END_CHARS = ".!?\u0964\u0965\u3002\uff01\uff1f"
SENTENCE_END = re.compile(rf"(?<=[{re.escape(SENTENCE_END_CHARS)}])\s+")
# Anything that is not part of a word or a space.
NOT_WORD = re.compile(rf"[^\w{MARKS}\s]")


def word_tokens(text: str):
    """The words of ``text``, with their marks."""
    return WORD.findall(text or "")

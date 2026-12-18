"""Paper details (title, authors, year) for search results.

Two sources, best first:

1. Zotero, read from your Zotero library when you search (see ``zotero.py``).
2. The PDF's own Title and Author fields, saved when the PDF is indexed.

With an author and a year, a citation reads "Okafor et al. 2021, p. 3"
instead of the file name.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, Iterable, List, Optional

logger = logging.getLogger(__name__)

# Titles that PDF writers fill in on their own and that say nothing about the paper.
_JUNK_TITLE = re.compile(
    r"^(untitled|title|document\d*|slide \d+|presentation\d*|microsoft (word|powerpoint) ?-.*|"
    r"powerpoint presentation|.*\.(docx?|pdf|tex|dvi|rtf|odt|pptx?|indd|qxd))$",
    re.I,
)
_JUNK_AUTHOR = {"admin", "administrator", "user", "owner", "unknown", "author", "anonymous",
                "default", "guest", "windows user", "microsoft office user"}


def clean_title(title: Optional[str]) -> Optional[str]:
    """The title, or None when it is empty or one a PDF writer filled in by itself."""
    title = re.sub(r"\s+", " ", str(title or "")).strip().strip("\x00")
    if len(title) < 4 or title.isdigit() or _JUNK_TITLE.match(title):
        return None
    return title[:300]


def split_authors(raw: Optional[str]) -> List[str]:
    """Author names from a PDF Author field such as "Ada Okafor; Wei Chen".

    Separators understood: ";", "&", " and ", and commas between full names.
    "Okafor, Ada" on its own is read as one name, surname first.
    """
    raw = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not raw:
        return []
    parts = re.split(r"\s*;\s*|\s*&\s*|\s+and\s+", raw)
    if len(parts) == 1 and "," in raw:
        pieces = [p.strip() for p in raw.split(",") if p.strip()]
        # "Okafor, Ada" or "Okafor, A." is one person; "Ada Okafor, Wei Chen" is two.
        if not (len(pieces) == 2 and " " not in pieces[0] and len(pieces[1].split()) <= 2):
            parts = pieces
    names = []
    for part in parts:
        part = part.strip(" ,.")
        if part and part.lower() not in _JUNK_AUTHOR and not re.fullmatch(r"[\w.-]+@[\w.-]+", part):
            names.append(part)
    return names[:50]


def surname(name: str) -> str:
    """Surname of "Ada Okafor" or "Okafor, Ada"."""
    name = name.strip()
    if "," in name:
        return name.split(",", 1)[0].strip()
    words = name.split()
    return words[-1] if words else name


def author_year(authors: Iterable[str], year: Optional[int]) -> Optional[str]:
    """"Okafor et al. 2021", "Mehta and Duarte 2019", "Silva 2020", or None."""
    names = [surname(a) for a in authors if a and a.strip()]
    if not names or not year:
        return None
    if len(names) == 1:
        who = names[0]
    elif len(names) == 2:
        who = f"{names[0]} and {names[1]}"
    else:
        who = f"{names[0]} et al."
    return f"{who} {year}"


def pdf_details(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Title and authors from a PDF's metadata dict (keys Title and Author).

    The year is not taken from the PDF: its dates say when the file was made,
    which is often not when the paper came out.
    """
    title = clean_title(raw.get("Title") or raw.get("title"))
    authors = split_authors(raw.get("Author") or raw.get("author"))
    if not title and not authors:
        return None
    return {"title": title, "authors": authors, "year": None, "source": "pdf"}


def details_for(paths: List[str], catalog=None, config: Optional[Dict[str, Any]] = None
                ) -> Dict[str, Dict[str, Any]]:
    """Paper details for each of ``paths`` that has them. Zotero wins over the PDF."""
    out: Dict[str, Dict[str, Any]] = {}
    if catalog is not None:
        try:
            out.update(catalog.get_doc_meta(paths))
        except Exception as e:  # an old catalog without the table, or a closed one
            logger.debug("No stored paper details: %s", e)
    try:
        from .zotero import lookup

        out.update(lookup(paths, config))
    except Exception as e:
        logger.debug("Zotero lookup failed: %s", e)
    return out


def add_details(hits: List[Any], catalog=None, config: Optional[Dict[str, Any]] = None) -> None:
    """Fill title, authors and year on search hits, in place."""
    files = [h.path for h in hits if h.path and not h.path.startswith("browser:")]
    if not files:
        return
    found = details_for(files, catalog, config)
    for hit in hits:
        meta = found.get(hit.path)
        if meta:
            hit.title = meta.get("title") or None
            hit.authors = list(meta.get("authors") or [])
            hit.year = meta.get("year") or None

"""Read paper details from a Zotero library.

Citefind opens ``zotero.sqlite`` read-only and never writes to it, so it is
safe while Zotero is running. For each attached file it finds the parent
item's title, authors, year, journal and DOI. Results are looked up when you
search, so a fix you make in Zotero shows in the next search, with no
re-index.

Where the library is: ``zotero.data_dir`` in config.yaml, else ``~/Zotero``
(Zotero's default on macOS, Windows and Linux). ``zotero.enabled`` can be
``auto`` (use it when found), ``true`` or ``false``.

Files Zotero keeps itself live in ``<data dir>/storage/<key>/``. Linked files
keep their own path. Links relative to a "linked attachment base directory"
are skipped, because that setting lives in Zotero's preferences, not in the
database.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger(__name__)

_cache: Dict[str, Tuple[Tuple[float, int], Dict[str, Dict[str, Any]]]] = {}
_lock = threading.Lock()


def data_dir(config: Optional[Dict[str, Any]] = None) -> Optional[Path]:
    """The Zotero data folder to read, or None when there is none or it is turned off."""
    z = (config or {}).get("zotero") or {}
    enabled = z.get("enabled", "auto")
    if enabled is False or str(enabled).lower() in ("false", "no", "off", "0"):
        return None
    folder = Path(os.path.expanduser(str(z.get("data_dir") or "~/Zotero")))
    if (folder / "zotero.sqlite").is_file():
        return folder
    if enabled is True or str(enabled).lower() in ("true", "yes", "on", "1"):
        logger.warning("Zotero is turned on but %s has no zotero.sqlite", folder)
    return None


def _key(path: str) -> str:
    try:
        return os.path.normcase(os.path.realpath(path))
    except OSError:
        return os.path.normcase(os.path.abspath(path))


def _year(date: Optional[str]) -> Optional[int]:
    # Zotero stores dates as "2021-03-00 March 2021"; the first four-digit year wins.
    m = re.search(r"\b(1[5-9]\d\d|20\d\d)\b", date or "")
    return int(m.group(1)) if m else None


def _open(db: Path) -> sqlite3.Connection:
    # immutable=1 reads without taking a lock, so a running Zotero does not
    # block us and we never block it.
    uri = db.resolve().as_uri() + "?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def _attachment_path(folder: Path, key: str, raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    if raw.startswith("storage:"):
        return str(folder / "storage" / key / raw[len("storage:"):])
    if raw.startswith("attachments:"):
        return None  # relative to a base folder set in Zotero's preferences
    return raw


def read_library(folder: Path) -> Dict[str, Dict[str, Any]]:
    """Map each attached file (by real path) to its item's details. Cached until
    zotero.sqlite changes."""
    db = folder / "zotero.sqlite"
    st = db.stat()
    stamp = (st.st_mtime, st.st_size)
    name = str(db)
    with _lock:
        hit = _cache.get(name)
        if hit and hit[0] == stamp:
            return hit[1]
    files = _read(folder, db)
    with _lock:
        _cache[name] = (stamp, files)
    return files


def _read(folder: Path, db: Path) -> Dict[str, Dict[str, Any]]:
    conn = _open(db)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        deleted = "AND i.itemID NOT IN (SELECT itemID FROM deletedItems)" if "deletedItems" in tables else ""
        rows = conn.execute(f"""
            SELECT i.key AS key, a.path AS path, COALESCE(a.parentItemID, a.itemID) AS item
            FROM itemAttachments a JOIN items i ON i.itemID = a.itemID
            WHERE a.path IS NOT NULL {deleted}
        """).fetchall()
        items = sorted({r["item"] for r in rows})
        fields = _fields(conn, items)
        creators = _creators(conn, items, "creatorTypes" in tables)
    finally:
        conn.close()

    out: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        path = _attachment_path(folder, r["key"], r["path"])
        if not path:
            continue
        f = fields.get(r["item"], {})
        out[_key(path)] = {
            "title": f.get("title") or None,
            "authors": creators.get(r["item"], []),
            "year": _year(f.get("date")),
            "venue": f.get("publicationTitle") or f.get("proceedingsTitle") or f.get("bookTitle") or None,
            "doi": f.get("DOI") or None,
            "source": "zotero",
            "path": path,
        }
    return out


def _chunks(ids: List[int], size: int = 500) -> Iterable[List[int]]:
    for i in range(0, len(ids), size):
        yield ids[i:i + size]


def _fields(conn, items: List[int]) -> Dict[int, Dict[str, str]]:
    out: Dict[int, Dict[str, str]] = {}
    wanted = ("title", "date", "publicationTitle", "proceedingsTitle", "bookTitle", "DOI")
    for batch in _chunks(items):
        rows = conn.execute(f"""
            SELECT d.itemID AS item, f.fieldName AS field, v.value AS value
            FROM itemData d JOIN fields f ON f.fieldID = d.fieldID
            JOIN itemDataValues v ON v.valueID = d.valueID
            WHERE d.itemID IN ({','.join('?' * len(batch))})
              AND f.fieldName IN ({','.join('?' * len(wanted))})
        """, [*batch, *wanted])
        for r in rows:
            out.setdefault(r["item"], {})[r["field"]] = str(r["value"])
    return out


def _creators(conn, items: List[int], has_types: bool) -> Dict[int, List[str]]:
    rows_by_item: Dict[int, List[Tuple[int, str, str]]] = {}
    kind = "ct.creatorType" if has_types else "'author'"
    join = "LEFT JOIN creatorTypes ct ON ct.creatorTypeID = ic.creatorTypeID" if has_types else ""
    for batch in _chunks(items):
        rows = conn.execute(f"""
            SELECT ic.itemID AS item, ic.orderIndex AS ord, c.firstName AS first,
                   c.lastName AS last, {kind} AS kind
            FROM itemCreators ic JOIN creators c ON c.creatorID = ic.creatorID {join}
            WHERE ic.itemID IN ({','.join('?' * len(batch))})
            ORDER BY ic.itemID, ic.orderIndex
        """, batch)
        for r in rows:
            first, last = (r["first"] or "").strip(), (r["last"] or "").strip()
            name = f"{first} {last}".strip() if first else last
            if name:
                rows_by_item.setdefault(r["item"], []).append((r["ord"], r["kind"] or "author", name))
    out: Dict[int, List[str]] = {}
    for item, people in rows_by_item.items():
        authors = [name for _, kind, name in people if kind == "author"]
        out[item] = authors or [name for _, _, name in people]  # editors when there are no authors
    return out


def lookup(paths: List[str], config: Optional[Dict[str, Any]] = None) -> Dict[str, Dict[str, Any]]:
    """Zotero details for each of ``paths`` that is a Zotero attachment."""
    folder = data_dir(config)
    if folder is None or not paths:
        return {}
    try:
        library = read_library(folder)
    except (OSError, sqlite3.Error) as e:
        logger.debug("Could not read the Zotero library in %s: %s", folder, e)
        return {}
    out = {}
    for path in paths:
        meta = library.get(_key(path))
        if meta:
            out[path] = meta
    return out


def attachments(folder: Path) -> List[str]:
    """Every attached file the library points to that exists on disk."""
    return sorted(m["path"] for m in read_library(folder).values() if os.path.isfile(m["path"]))


# ------------------------------------------------------------ sample library

_SCHEMA = """
CREATE TABLE items (itemID INTEGER PRIMARY KEY, itemTypeID INT, libraryID INT DEFAULT 1, key TEXT UNIQUE);
CREATE TABLE itemAttachments (itemID INTEGER PRIMARY KEY, parentItemID INT, linkMode INT,
                              contentType TEXT, path TEXT);
CREATE TABLE fields (fieldID INTEGER PRIMARY KEY, fieldName TEXT UNIQUE);
CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value UNIQUE);
CREATE TABLE itemData (itemID INT, fieldID INT, valueID INT, PRIMARY KEY (itemID, fieldID));
CREATE TABLE creators (creatorID INTEGER PRIMARY KEY, firstName TEXT, lastName TEXT, fieldMode INT);
CREATE TABLE creatorTypes (creatorTypeID INTEGER PRIMARY KEY, creatorType TEXT);
CREATE TABLE itemCreators (itemID INT, creatorID INT, creatorTypeID INT, orderIndex INT,
                           PRIMARY KEY (itemID, creatorID, creatorTypeID, orderIndex));
CREATE TABLE deletedItems (itemID INTEGER PRIMARY KEY, dateDeleted TEXT);
"""


def build_sample_library(folder: Path, papers: List[Dict[str, Any]], pdf_dir: Path) -> Path:
    """Write a small library with the same tables Zotero uses, for the demo and tests.

    Each paper is a dict with file, key, title, authors, year and venue. Its
    PDF is copied from ``pdf_dir`` into ``storage/<attachment key>/``, the way
    Zotero keeps files it stores itself.
    """
    folder.mkdir(parents=True, exist_ok=True)
    db = folder / "zotero.sqlite"
    if db.exists():
        db.unlink()
    conn = sqlite3.connect(db)
    try:
        conn.executescript(_SCHEMA)
        names = ["title", "date", "publicationTitle", "DOI"]
        conn.executemany("INSERT INTO fields (fieldID, fieldName) VALUES (?, ?)",
                         list(enumerate(names, 1)))
        conn.executemany("INSERT INTO creatorTypes VALUES (?, ?)", [(1, "author"), (2, "editor")])
        field_id = {n: i for i, n in enumerate(names, 1)}
        values: Dict[str, int] = {}

        def value_id(v: str) -> int:
            if v not in values:
                values[v] = len(values) + 1
                conn.execute("INSERT INTO itemDataValues VALUES (?, ?)", (values[v], v))
            return values[v]

        creator_id = 0
        for n, paper in enumerate(papers, 1):
            parent, attachment = 2 * n - 1, 2 * n
            key = str(paper["key"])
            att_key = (key[:4] + "PDF" + key[-1])[:8]
            conn.execute("INSERT INTO items (itemID, itemTypeID, key) VALUES (?, 22, ?)", (parent, key))
            conn.execute("INSERT INTO items (itemID, itemTypeID, key) VALUES (?, 3, ?)", (attachment, att_key))
            name = paper["file"]
            conn.execute("INSERT INTO itemAttachments VALUES (?, ?, 0, 'application/pdf', ?)",
                         (attachment, parent, f"storage:{name}"))
            for field, value in (("title", paper.get("title")), ("publicationTitle", paper.get("venue")),
                                 ("date", f"{paper['year']}-00-00 {paper['year']}" if paper.get("year") else None),
                                 ("DOI", paper.get("doi"))):
                if value:
                    conn.execute("INSERT INTO itemData VALUES (?, ?, ?)",
                                 (parent, field_id[field], value_id(str(value))))
            for order, person in enumerate(paper.get("authors") or []):
                creator_id += 1
                first, _, last = str(person).rpartition(" ")
                conn.execute("INSERT INTO creators VALUES (?, ?, ?, 0)", (creator_id, first, last))
                conn.execute("INSERT INTO itemCreators VALUES (?, ?, 1, ?)", (parent, creator_id, order))
            target = folder / "storage" / att_key / name
            target.parent.mkdir(parents=True, exist_ok=True)
            data = (pdf_dir / name).read_bytes()
            if not target.is_file() or target.read_bytes() != data:  # unchanged files skip re-indexing
                target.write_bytes(data)
        conn.commit()
    finally:
        conn.close()
    with _lock:
        _cache.pop(str(db), None)
    return db

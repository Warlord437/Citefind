"""Sources: where a fact's quote must be found.

A *source* is anything Citefind can read the current text of and fingerprint:
a page of an indexed document, or lines of a code file. Each kind is an
adapter with the same small interface, so the engine never needs to know
whether a quote lives in a PDF or in ``client.py``. New kinds (a web page
snapshot, a Zotero note, a database row) are new adapters, not new engines.

Every adapter returns a :class:`SourceText`: the text as Citefind sees it now,
a ``version`` that changes whenever that text changes, and a way to turn a
character span into a human location (page, or line range).
"""

from __future__ import annotations

import bisect
import difflib
import hashlib
import json
import os
import re
import sqlite3
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

from ..ids import file_id as _file_id

DOCUMENT = "document"
CODE = "code"

# Files that are code for the code adapter. Anything else under a code root is
# still readable as plain text, located by line.
CODE_EXTENSIONS = frozenset(
    ".py .pyi .js .jsx .ts .tsx .mjs .cjs .java .kt .kts .scala .go .rs .rb .php .c .h .cc .cpp .hpp .cs "
    ".swift .m .mm .sh .bash .zsh .sql .r .jl .lua .dart .ex .exs .erl .hs .ml .clj .vue .svelte "
    ".toml .yaml .yml .json .ini .cfg .md .rst .txt .html .css .scss Dockerfile Makefile".split()
)
MAX_CODE_BYTES = 2_000_000

# Prose files under a code root: a repository's README, docs and notes. They
# are still read from disk and located by line, but quotes match them the way
# they match documents (case, quote marks, Markdown marks), and the claim
# check reads them, because they are written in sentences, not code.
PROSE_EXTENSIONS = frozenset(".txt .text .md .markdown .mdx .rst .adoc .asciidoc .tex .org .textile".split())


def is_prose(path: str) -> bool:
    """True for a file written in sentences rather than code, judged by its extension."""
    return Path(str(path)).suffix.lower() in PROSE_EXTENSIONS

# Folders under a code root that never back a fact: version-control data,
# installed packages, caches and build output. Anything a root's .gitignore
# names is skipped too.
IGNORED_DIRS = frozenset(
    ".git .hg .svn node_modules .venv venv env __pycache__ .mypy_cache .pytest_cache .ruff_cache .tox "
    "dist build .eggs site-packages .idea .vscode".split()
)


def canonical(path: str) -> str:
    """The absolute, normalised form of ``path`` (``~`` expanded, ``..`` and ``//`` removed)."""
    return os.path.normpath(os.path.abspath(os.path.expanduser(str(path))))


class SourceUnavailable(LookupError):
    """The source can't be read now: deleted, not indexed, or outside every trusted root."""


@dataclass
class SourceText:
    """The current text of one source and how to locate a span in it."""

    kind: str
    path: str
    version: str
    text: str
    mtime: Optional[float] = None
    # When the file last changed in a way no program can fake: the inode change
    # time (ctime) on Linux and macOS, which os.utime can't set back. None when
    # Citefind can't tell (a document whose file is gone from disk).
    changed_at: Optional[float] = None
    # True for a prose file read by the code adapter (see PROSE_EXTENSIONS):
    # located by line like code, matched like a document.
    prose: bool = False
    # Character offsets where each page (documents) or line (code) starts.
    _unit_starts: List[int] = field(default_factory=list, repr=False)
    _first_unit: int = 1

    def locate(self, start: int, end: int) -> Dict[str, Any]:
        """Page or line range for the original-text span ``[start, end)``."""
        if not self._unit_starts:
            return {}
        a = self._first_unit + max(0, bisect.bisect_right(self._unit_starts, start) - 1)
        b = self._first_unit + max(0, bisect.bisect_right(self._unit_starts, max(start, end - 1)) - 1)
        if self.kind == CODE:
            return {"line_start": a, "line_end": b}
        return {"page": a, "page_end": b} if b != a else {"page": a}


def changed_at(path: str) -> Optional[float]:
    """The time ``path`` last changed, from a clock programs can't set back, or None."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    if os.name == "nt":  # Windows has no inode change time; st_mtime is the best there is
        return max(st.st_mtime, getattr(st, "st_birthtime", st.st_ctime))
    return max(st.st_ctime, st.st_mtime)


def _under(path: str, roots: Iterable[str]) -> bool:
    p = os.path.realpath(path)
    for root in roots:
        r = os.path.realpath(root)
        if p == r or p.startswith(r.rstrip(os.sep) + os.sep):
            return True
    return False


class DocumentSource:
    """Indexed documents (PDF, Word, Markdown...), read back from Citefind's own index.

    The index stores each passage's words, their word offset in the whole
    document and the page breaks inside the passage. Laying the passages back
    on their offsets rebuilds the document's extracted text, which is exactly
    the text search and citations already use, without parsing the PDF again.
    ``version`` is the hash of that extracted text, which the indexer updates
    whenever the file is re-indexed.
    """

    kind = DOCUMENT

    def __init__(self, catalog_path: str, trusted_roots: Optional[Iterable[str]] = None,
                 chunk_salt: Optional[Callable[[str], str]] = None):
        self.catalog_path = catalog_path
        self.trusted_roots = [str(r) for r in (trusted_roots or [])]
        # How the indexer splits files now (see citefind.config.chunk_salt). A
        # file indexed another way, such as by a release whose word offsets were
        # wrong for long passages, is refused until it is indexed again.
        self.chunk_salt = chunk_salt
        # One read-only connection per thread, reused, instead of one per call.
        self._local = threading.local()
        self._all: List[sqlite3.Connection] = []
        self._all_lock = threading.Lock()

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            return conn
        if not Path(self.catalog_path).exists():
            raise SourceUnavailable("No index yet: run `citefind index <folder>` first.")
        conn = sqlite3.connect(f"file:{self.catalog_path}?mode=ro", uri=True, timeout=10,
                               check_same_thread=False, isolation_level=None)
        conn.row_factory = sqlite3.Row
        self._local.conn = conn
        with self._all_lock:
            self._all.append(conn)
        return conn

    def close(self) -> None:
        with self._all_lock:
            conns, self._all = self._all, []
        for conn in conns:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        self._local = threading.local()

    def trusted(self, path: str) -> bool:
        return not self.trusted_roots or _under(path, self.trusted_roots)

    def names(self) -> List[tuple]:
        """(path, title) for every indexed file you trust. The title is None when none was read."""
        try:
            stamp = os.stat(self.catalog_path).st_mtime_ns
            wal = self.catalog_path + "-wal"
            if os.path.exists(wal):
                stamp = (stamp, os.stat(wal).st_mtime_ns)
        except OSError:
            stamp = None
        cached = getattr(self, "_names", None)
        if cached is not None and stamp is not None and cached[0] == stamp:
            return cached[1]
        conn = self._conn()
        try:
            rows = conn.execute("SELECT f.path, m.title FROM files f LEFT JOIN doc_meta m ON m.path = f.path")
            out = [(r["path"], r["title"]) for r in rows]
        except sqlite3.OperationalError:  # an index made before doc_meta existed
            out = [(r["path"], None) for r in conn.execute("SELECT path FROM files")]
        out = [(p, title) for p, title in out if self.trusted(p)]
        self._names = (stamp, out)
        return out

    def version(self, path: str) -> Optional[str]:
        """The indexed text hash for ``path``, or None when it isn't indexed. Cheap: one row."""
        row = self._conn().execute("SELECT sha256 FROM files WHERE path = ?", (path,)).fetchone()
        return row["sha256"] if row else None

    def read(self, path: str) -> SourceText:
        conn = self._conn()
        conn.execute("BEGIN")  # both reads see the same version of the index
        try:
            frow = conn.execute("SELECT file_id, sha256, mtime, size FROM files WHERE path = ?", (path,)).fetchone()
            if frow is None:
                if os.path.isfile(path):
                    raise SourceUnavailable(
                        f"Not indexed, or no text could be read from it (a scanned PDF needs OCR): {path}")
                raise SourceUnavailable(f"Not indexed: {path}")
            if self.chunk_salt is not None and frow["file_id"] != _file_id(
                    path, frow["mtime"], frow["size"], self.chunk_salt(path)):
                raise SourceUnavailable(
                    "Indexed by an older version of Citefind or with other chunk settings, so its text "
                    f"can't be checked yet. Run `citefind index` on its folder once to refresh it: {path}")
            rows = conn.execute(
                """SELECT c.idx, c.token_start, c.page_start, c.page_breaks, t.text
                   FROM chunks c JOIN chunks_fts t ON t.rowid = c.rowid
                   WHERE c.file_id = ? ORDER BY c.idx""",
                (frow["file_id"],),
            ).fetchall()
        finally:
            conn.execute("COMMIT")
        placed: Dict[int, tuple] = {}
        for r in rows:
            breaks = json.loads(r["page_breaks"]) if r["page_breaks"] else []
            for i, w in enumerate((r["text"] or "").split()):
                page = None
                if r["page_start"]:
                    page = r["page_start"] + sum(1 for b in breaks if b <= i)
                placed.setdefault(r["token_start"] + i, (w, page))
        parts: List[str] = []
        unit_starts: List[int] = []
        first_page = None
        last_page = None
        pos = 0
        for offset in sorted(placed):
            w, page = placed[offset]
            if page is not None:
                if first_page is None:
                    first_page = last_page = page
                    unit_starts.append(pos)
                while last_page is not None and page > last_page:
                    last_page += 1
                    unit_starts.append(pos)
            parts.append(w)
            pos += len(w) + 1
        return SourceText(DOCUMENT, path, frow["sha256"], " ".join(parts), mtime=frow["mtime"],
                          changed_at=changed_at(path), _unit_starts=unit_starts, _first_unit=first_page or 1)


class CodeSource:
    """Code and other text files under the repositories you choose, read from disk.

    Only files under ``roots`` count, and ``version`` is the SHA-256 of the
    file's bytes, so any edit to the file is seen on the next read.
    """

    kind = CODE

    def __init__(self, roots: Optional[Iterable[str]] = None):
        self.roots = [str(Path(r).expanduser()) for r in (roots or [])]
        self._ignores: Dict[str, List[str]] = {}
        self._versions: Dict[str, tuple] = {}

    def _root_of(self, path: str) -> Optional[str]:
        p = os.path.realpath(path)
        for root in self.roots:
            r = os.path.realpath(root)
            if p == r or p.startswith(r.rstrip(os.sep) + os.sep):
                return r
        return None

    def _gitignore(self, root: str) -> List[str]:
        if root not in self._ignores:
            patterns: List[str] = []
            try:
                with open(os.path.join(root, ".gitignore"), encoding="utf-8", errors="replace") as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith(("#", "!")):
                            patterns.append(line)
            except OSError:
                pass
            self._ignores[root] = patterns
        return self._ignores[root]

    def ignored(self, path: str) -> bool:
        """True for files in version-control, package, cache or build folders, or named by .gitignore."""
        import fnmatch

        root = self._root_of(path)
        if root is None:
            return True
        rel = os.path.relpath(os.path.realpath(path), root).replace(os.sep, "/")
        parts = rel.split("/")
        if any(part in IGNORED_DIRS for part in parts[:-1]):
            return True
        for pat in self._gitignore(root):
            anchored = pat.startswith("/")
            pat = pat.strip("/")
            if not pat:
                continue
            if anchored or "/" in pat:
                if fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(rel, pat + "/*") or rel.startswith(pat + "/"):
                    return True
            elif any(fnmatch.fnmatch(part, pat) for part in parts):
                return True
        return False

    def trusted(self, path: str) -> bool:
        return bool(self.roots) and _under(path, self.roots) and not self.ignored(path)

    NAMES_TTL = 30.0       # seconds a listing of the code roots is reused for name lookups
    MAX_NAMED_FILES = 200_000

    def names(self, fresh: bool = False) -> List[tuple]:
        """(path, None) for every text file under the code roots that can back a fact.

        Used only when a source is named by file name or title rather than by
        path, and kept for NAMES_TTL seconds, so saves that give a path never
        walk the folders.
        """
        import time as _time

        cached = getattr(self, "_names", None)
        if cached is not None and not fresh and _time.monotonic() - cached[0] < self.NAMES_TTL:
            return cached[1]
        out: List[tuple] = []
        for root in self.roots:
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if d not in IGNORED_DIRS and not d.startswith(".")]
                for f in filenames:
                    path = os.path.join(dirpath, f)
                    if not self.ignored(path):
                        out.append((canonical(path), None))
                if len(out) >= self.MAX_NAMED_FILES:
                    break
        self._names = (_time.monotonic(), out)
        return out

    def handles(self, path: str) -> bool:
        return self.trusted(path)

    def _bytes(self, path: str) -> bytes:
        if not self.trusted(path):
            raise SourceUnavailable(f"Not under a code folder you chose: {path}")
        p = Path(path)
        if not p.is_file():
            raise SourceUnavailable(f"File not found: {path}")
        if p.stat().st_size > MAX_CODE_BYTES:
            raise SourceUnavailable(f"File is larger than {MAX_CODE_BYTES} bytes: {path}")
        data = p.read_bytes()
        if b"\x00" in data[:8192]:
            raise SourceUnavailable(f"Binary file, not text: {path}")
        return data

    def version(self, path: str) -> Optional[str]:
        """SHA-256 of the file's bytes, hashed again only when the file's stat changes."""
        try:
            st = os.stat(path)
        except OSError:
            return None
        key = (st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        hit = self._versions.get(path)
        if hit and hit[0] == key:
            return hit[1]
        try:
            digest = hashlib.sha256(self._bytes(path)).hexdigest()
        except SourceUnavailable:
            return None
        if len(self._versions) > 10_000:
            self._versions.clear()
        self._versions[path] = (key, digest)
        return digest

    def read(self, path: str) -> SourceText:
        data = self._bytes(path)
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("cp1252", errors="replace")  # older Windows and Latin-1 files
        starts = [0]
        for i, ch in enumerate(text):
            # A line ends at \n, at \r\n, or at a lone \r (old Mac files).
            if (ch == "\n" or (ch == "\r" and text[i + 1:i + 2] != "\n")) and i + 1 < len(text):
                starts.append(i + 1)
        return SourceText(CODE, path, hashlib.sha256(data).hexdigest(), text,
                          mtime=os.path.getmtime(path), changed_at=changed_at(path), prose=is_prose(path),
                          _unit_starts=starts, _first_unit=1)


class SourceRegistry:
    """Picks the adapter for a path: code roots first, then the document index."""

    def __init__(self, document: Optional[DocumentSource] = None, code: Optional[CodeSource] = None,
                 extra: Optional[Dict[str, Any]] = None):
        self.adapters: Dict[str, Any] = {}
        if code is not None:
            self.adapters[CODE] = code
        if document is not None:
            self.adapters[DOCUMENT] = document
        self.adapters.update(extra or {})
        self._pickers: List[Callable[[str], Optional[str]]] = []

    def kind_for(self, path: str, kind: Optional[str] = None) -> str:
        """The adapter for ``path``. A file under a code folder is always checked on disk.

        Asking for ``kind="document"`` can't make Citefind check a code file
        against an older copy in the index.
        """
        code = self.adapters.get(CODE)
        if code is not None and code.handles(path):
            return CODE
        if kind:
            if kind not in self.adapters:
                raise SourceUnavailable(f"No source of kind {kind!r} is set up.")
            return kind
        if DOCUMENT in self.adapters:
            return DOCUMENT
        raise SourceUnavailable(f"No source can read {path}")

    def get(self, kind: str):
        return self.adapters[kind]

    def resolve(self, name: str, _relisted: bool = False, _whole: bool = False) -> "Resolved":
        """The trusted source that ``name`` means: a path, a file name, or a document's title.

        Models name sources the way people do ("Title: Evil Con Carne",
        "budget.pdf"), so a path that isn't indexed or
        under a code folder is looked up by name among the files you trust.
        It resolves only when exactly one file fits; otherwise ``path`` is None
        and ``candidates`` lists the files that came closest.
        """
        raw = str(name or "").strip()
        if not raw:
            return Resolved(None, raw, [], "no source given")
        bare = _LOCATION_SUFFIX.sub("", raw).strip()
        if bare and bare != raw and not _whole:
            # "notes.txt, line 12" or "report.pdf (p. 3)": the file is the part before the place
            got = self.resolve(raw, _relisted, _whole=True)
            if got.path is not None:
                return got
            got = self.resolve(bare, _relisted)
            return Resolved(got.path, raw, got.candidates, got.reason) if got.path is not None else got
        path = canonical(raw)
        code = self.adapters.get(CODE)
        if code is not None and code.handles(path):
            return Resolved(path, raw)
        doc = self.adapters.get(DOCUMENT)
        if doc is not None:
            try:
                if doc.version(path) is not None:
                    return Resolved(path, raw)
            except SourceUnavailable:
                pass  # no index yet; code roots may still have it
        if os.path.isfile(path):
            return Resolved(path, raw)  # a real file that isn't indexed: the read says why
        if code is not None and not os.path.isabs(os.path.expanduser(raw)):
            hits = [canonical(os.path.join(r, raw)) for r in code.roots]
            hits = [h for h in hits if os.path.isfile(h) and code.handles(h)]
            if len(hits) == 1:
                return Resolved(hits[0], raw)
        key = name_key(raw)
        if not key:
            return Resolved(None, raw, [], f"no trusted source is named {raw!r}")
        names: List[tuple] = []
        if doc is not None:
            try:
                names += doc.names()
            except SourceUnavailable:
                if code is None:
                    return Resolved(path, raw)  # no index yet: let the read say so
        if code is not None:
            names += code.names()
        if doc is None and code is None:
            return Resolved(path, raw)
        exact: List[str] = []
        scored: List[tuple] = []
        sm = difflib.SequenceMatcher(None, "", key)  # key is seq2, which SequenceMatcher prepares once

        def alike(k: str) -> float:
            sm.set_seq1(k)
            if sm.real_quick_ratio() < NAME_MATCH or sm.quick_ratio() < NAME_MATCH:
                return 0.0
            return sm.ratio()

        for p, title in names:
            keys = {name_key(Path(p).name), name_key(Path(p).stem)}
            if title:
                keys.add(name_key(title))
            keys.discard("")
            if key in keys:
                exact.append(p)
            else:
                scored.append((max(map(alike, keys)) if keys else 0.0, p))
        if len(exact) == 1:
            return Resolved(exact[0], raw)
        if len(exact) > 1:
            return Resolved(None, raw, sorted(exact)[:5],
                            f"{len(exact)} trusted sources are named {raw!r}; give the file's path")
        scored.sort(reverse=True)
        close = [p for s, p in scored if s >= NAME_MATCH]
        if len(close) == 1:
            return Resolved(close[0], raw)
        if len(close) > 1:
            return Resolved(None, raw, close[:5], f"several trusted sources have names like {raw!r}; give the file's path")
        if code is not None and not _relisted:
            import time as _time

            listed_at = getattr(code, "_names", (0.0, None))[0]
            if _time.monotonic() - listed_at > RELIST_AFTER:  # the listing may predate this file
                code.names(fresh=True)
                return self.resolve(name, _relisted=True)
        if not names and doc is not None:
            return Resolved(path, raw)  # nothing indexed yet: let the read say so
        return Resolved(None, raw, [], f"no trusted source is named {raw!r}")


RELIST_AFTER = 10.0  # a name not found is looked for again in a fresh listing at most this often
NAME_MATCH = 0.85  # how alike a name must be to a file's name or title to count as the same
_NAME_PREFIX = re.compile(r"^\s*(title|source|file|document|doc|path)\s*[:=-]\s*", re.I)


def name_key(name: str) -> str:
    """A source's name as compared: no "Title:" in front, no extension, lower case, words only."""
    s = _NAME_PREFIX.sub("", str(name or "")).strip().strip("\"'[]()<>")
    s = re.sub(r"\.(pdf|txt|md|markdown|docx?|html?|rtf|epub|odt)$", "", s, flags=re.I)
    return " ".join(re.findall(r"[^\W_]+", s.lower()))  # "Evil_Con_Carne.txt" and "Evil Con Carne" match


# A place written after a file name: ", line 12", ", lines 3-5", " (p. 3)", ", page 4", ":12".
_LOCATION_SUFFIX = re.compile(
    r"(?:\s*[,;(]\s*(?:lines?|l\.|pages?|pp?\.)\s*\d+(?:\s*[-\u2013]\s*\d+)?\s*\)?|:\d+(?:-\d+)?)\s*$",
    re.IGNORECASE)


@dataclass
class Resolved:
    """What a source name resolved to. ``path`` is None when no single trusted source fits."""

    path: Optional[str]
    given: str
    candidates: List[str] = field(default_factory=list)
    reason: Optional[str] = None


def as_source(text_or_source: Any, path: str = "") -> "SourceText":
    """A ``SourceText`` as is, or plain text (or a list of sentences, kept apart) wrapped as a document."""
    if isinstance(text_or_source, SourceText):
        return text_or_source
    if isinstance(text_or_source, (list, tuple)):
        text_or_source = "\n\n".join(" ".join(str(s).split()) for s in text_or_source)
    return SourceText(kind=DOCUMENT, path=path, version=None, text=str(text_or_source or ""))

"""Long-term memory for AI models and agents.

Any model (Claude, OpenAI, Groq, Ollama or another local model) can save
short notes here and find them again later by meaning or by keywords. Notes
are kept apart per agent in a *namespace*, so two agents never see or delete
each other's notes. Search can also include the user's indexed files, so one
call answers from both what the agent remembered and what is on disk.

Notes live in their own SQLite file (``<store>/memory.db`` by default), next
to the file index but separate from it. Saving or forgetting a note never
touches the user's files or the file index.

    store = MemoryStore(config)
    note = store.save("Tathagata prefers short answers", namespace="assistant", tags=["preference"])
    store.search("how should replies be written?", namespace="assistant")
    store.forget(ids=[note["id"]], namespace="assistant")
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

import numpy as np

from . import model_loader

logger = logging.getLogger(__name__)

NAMESPACE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_STOPWORDS = frozenset(
    "a an and are as at be but by do does for from had has have how i if in into is it its me my "
    "of on or our so than that the their them then there these they this to was we were what when "
    "where which who why will with you your".split()
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY,
    namespace TEXT NOT NULL,
    text TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '[]',
    source TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    model TEXT,
    vector BLOB
);
CREATE INDEX IF NOT EXISTS memories_ns ON memories(namespace, created_at);
CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(text, tags, tokenize='porter unicode61');
CREATE TABLE IF NOT EXISTS memory_meta (key TEXT PRIMARY KEY, value INTEGER NOT NULL);
INSERT OR IGNORE INTO memory_meta(key, value) VALUES ('version', 0);
"""


class MemoryRequestError(ValueError):
    """A request the memory store can't carry out (bad namespace, empty text...)."""


def check_namespace(namespace: Optional[str], default: str = "default") -> str:
    ns = (namespace or default or "default").strip()
    if not NAMESPACE_RE.match(ns):
        raise MemoryRequestError(
            "Agent names may use letters, digits, dot, dash and underscore (up to 64 characters), "
            f"and must start with a letter or digit: {namespace!r}"
        )
    return ns


def _clean_tags(tags: Optional[Iterable[str]]) -> List[str]:
    if tags is None:
        return []
    if isinstance(tags, str):
        tags = tags.split(",")
    out: List[str] = []
    for t in tags:
        t = str(t).strip().lower()
        if t and t not in out:
            out.append(t[:40])
    return out[:20]


def fts_query(text: str) -> Optional[str]:
    """Words of a question joined with OR, so a note matches even when it
    doesn't contain every word (small words like "the" are left out)."""
    from .textutil import word_tokens

    words = [w for w in word_tokens(text.lower()) if w not in _STOPWORDS]
    if not words:
        words = word_tokens(text.lower())
    words = list(dict.fromkeys(words))[:32]
    if not words:
        return None
    return " OR ".join('"' + w.replace('"', "") + '"' for w in words)


class MemoryStore:
    """Notes for AI agents, searchable by meaning and by keywords."""

    def __init__(self, config: Dict[str, Any], path: Optional[str] = None):
        self.config = config
        mem = config.get("memory", {}) or {}
        self.default_namespace = mem.get("default_agent") or "default"
        self.max_chars = int(mem.get("max_note_chars", 8000))
        self.min_score = float(mem.get("min_score", 0.15))
        self.path = Path(path or config.get("paths", {}).get("memory")
                         or Path(config["paths"]["store"]) / "memory.db")
        from .validation import make_private_dir, make_private_store

        make_private_store(config["paths"]["store"])
        make_private_dir(self.path.parent)
        emb = config.get("embedding", {}) or {}
        from .config import embedding_model_name

        model_name = embedding_model_name(config) if emb.get("model") else None
        self.model_name = model_name
        self.normalize = emb.get("normalize_embeddings", True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=30)
        from .validation import make_private_files

        make_private_files(self.path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA busy_timeout=30000")
        self._conn.executescript(_SCHEMA)
        self._conn.commit()
        # namespace -> (version, ids, matrix)
        self._vec_cache: Dict[str, Any] = {}

    # ------------------------------------------------------------ helpers

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except Exception:
                pass

    def _embed(self, texts: Sequence[str], query: bool = False) -> Optional[np.ndarray]:
        try:
            model = model_loader.get_embedding_model(model_name=self.model_name)
        except Exception as e:  # the model may be missing offline
            logger.warning("Memory search works by keywords only: embedding model unavailable (%s)", e)
            return None
        if model is None:
            return None
        with model_loader.query_priority():
            from .config import embedding_prefixes

            prefix = embedding_prefixes(self.config)[0 if query else 1]
            vecs = model.encode([prefix + t for t in texts], convert_to_tensor=False, show_progress_bar=False,
                                normalize_embeddings=self.normalize)
        vecs = np.asarray(vecs, dtype=np.float32)
        if vecs.ndim == 1:
            vecs = vecs[None, :]
        norms = np.linalg.norm(vecs, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return vecs / norms

    def _version(self) -> int:
        row = self._conn.execute("SELECT value FROM memory_meta WHERE key='version'").fetchone()
        return int(row[0]) if row else 0

    def _bump(self) -> None:
        self._conn.execute("UPDATE memory_meta SET value = value + 1 WHERE key='version'")

    @staticmethod
    def _row(r: sqlite3.Row, score: Optional[float] = None) -> Dict[str, Any]:
        out = {
            "id": r["id"],
            "agent": r["namespace"],
            "text": r["text"],
            "tags": json.loads(r["tags"] or "[]"),
            "source": r["source"],
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }
        if score is not None:
            out["score"] = round(float(score), 3)
        return out

    # ------------------------------------------------------------- writes

    def save(self, text: str, namespace: Optional[str] = None, tags: Optional[Iterable[str]] = None,
             source: Optional[str] = None, id: Optional[str] = None) -> Dict[str, Any]:
        """Save a note. Saving the same text again in the same namespace updates
        its tags instead of storing a copy. Passing ``id`` replaces that note."""
        ns = check_namespace(namespace, self.default_namespace)
        text = (text or "").strip()
        if not text:
            raise MemoryRequestError("Nothing to save: the note is empty.")
        if len(text) > self.max_chars:
            raise MemoryRequestError(f"Notes can be up to {self.max_chars} characters; this one has {len(text)}. "
                              "Save a shorter summary, or several notes.")
        tag_list = _clean_tags(tags)
        source = (source or "").strip()[:200] or None
        vec = self._embed([text])
        blob = vec[0].tobytes() if vec is not None else None
        now = time.time()
        with self._lock:
            cur = self._conn.cursor()
            if id:
                row = cur.execute("SELECT rowid, * FROM memories WHERE id=? AND namespace=?", (id, ns)).fetchone()
                if row is None:
                    raise MemoryRequestError(f"No note with id {id} for agent {ns}.")
            else:
                row = cur.execute("SELECT rowid, * FROM memories WHERE namespace=? AND text=?", (ns, text)).fetchone()
            if row is not None:
                merged = tag_list if id else _clean_tags(json.loads(row["tags"] or "[]") + tag_list)
                cur.execute(
                    "UPDATE memories SET text=?, tags=?, source=COALESCE(?, source), updated_at=?, model=?, vector=? "
                    "WHERE rowid=?",
                    (text, json.dumps(merged), source, now, self.model_name, blob, row["rowid"]),
                )
                cur.execute("DELETE FROM memories_fts WHERE rowid=?", (row["rowid"],))
                cur.execute("INSERT INTO memories_fts(rowid, text, tags) VALUES (?, ?, ?)",
                            (row["rowid"], text, " ".join(merged)))
                note_id, created = row["id"], False
            else:
                note_id = uuid.uuid4().hex[:16]
                cur.execute(
                    "INSERT INTO memories(id, namespace, text, tags, source, created_at, updated_at, model, vector) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (note_id, ns, text, json.dumps(tag_list), source, now, now, self.model_name, blob),
                )
                cur.execute("INSERT INTO memories_fts(rowid, text, tags) VALUES (?, ?, ?)",
                            (cur.lastrowid, text, " ".join(tag_list)))
                created = True
            self._bump()
            self._conn.commit()
            saved = cur.execute("SELECT * FROM memories WHERE id=?", (note_id,)).fetchone()
        out = self._row(saved)
        out["created"] = created
        return out

    def forget(self, ids: Optional[Iterable[str]] = None, namespace: Optional[str] = None,
               all: bool = False) -> int:
        """Delete notes by id, or every note of the namespace with ``all=True``.
        Returns how many notes were deleted."""
        ns = check_namespace(namespace, self.default_namespace)
        with self._lock:
            cur = self._conn.cursor()
            if all:
                rows = cur.execute("SELECT rowid FROM memories WHERE namespace=?", (ns,)).fetchall()
            else:
                id_list = [i for i in (ids or []) if i]
                if not id_list:
                    raise MemoryRequestError("Say which notes to forget: pass their ids.")
                marks = ",".join("?" * len(id_list))
                rows = cur.execute(f"SELECT rowid FROM memories WHERE namespace=? AND id IN ({marks})",
                                   (ns, *id_list)).fetchall()
            rowids = [r[0] for r in rows]
            for i in range(0, len(rowids), 500):
                part = rowids[i:i + 500]
                marks = ",".join("?" * len(part))
                cur.execute(f"DELETE FROM memories WHERE rowid IN ({marks})", part)
                cur.execute(f"DELETE FROM memories_fts WHERE rowid IN ({marks})", part)
            if rowids:
                self._bump()
            self._conn.commit()
        return len(rowids)

    # -------------------------------------------------------------- reads

    def get(self, id: str, namespace: Optional[str] = None) -> Optional[Dict[str, Any]]:
        ns = check_namespace(namespace, self.default_namespace)
        with self._lock:
            row = self._conn.execute("SELECT * FROM memories WHERE id=? AND namespace=?", (id, ns)).fetchone()
        return self._row(row) if row else None

    def list(self, namespace: Optional[str] = None, limit: int = 50, offset: int = 0,
             tags: Optional[Iterable[str]] = None) -> List[Dict[str, Any]]:
        """Newest notes first."""
        ns = check_namespace(namespace, self.default_namespace)
        want = set(_clean_tags(tags))
        limit = max(1, min(int(limit), 1000))
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM memories WHERE namespace=? ORDER BY created_at DESC, rowid DESC",
                (ns,),
            ).fetchall()
        notes = [self._row(r) for r in rows]
        if want:
            notes = [n for n in notes if want & set(n["tags"])]
        return notes[max(0, int(offset)):max(0, int(offset)) + limit]

    def namespaces(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT namespace, COUNT(*) AS n, MAX(updated_at) AS last FROM memories GROUP BY namespace "
                "ORDER BY namespace"
            ).fetchall()
        return [{"agent": r["namespace"], "notes": r["n"], "last_updated": r["last"]} for r in rows]

    def count(self, namespace: Optional[str] = None) -> int:
        with self._lock:
            if namespace:
                ns = check_namespace(namespace)
                return int(self._conn.execute("SELECT COUNT(*) FROM memories WHERE namespace=?", (ns,)).fetchone()[0])
            return int(self._conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0])

    def _vectors(self, ns: str):
        """(ids, matrix) for one namespace, cached until any note changes.
        Notes saved with another model, or without a vector, are embedded again."""
        with self._lock:
            version = self._version()
            cached = self._vec_cache.get(ns)
            if cached and cached[0] == version:
                return cached[1], cached[2]
            rows = self._conn.execute(
                "SELECT rowid, id, text, model, vector FROM memories WHERE namespace=?", (ns,)
            ).fetchall()
        if not rows:
            return [], None
        dim = None
        stale = []
        vecs: List[Optional[np.ndarray]] = []
        for r in rows:
            v = np.frombuffer(r["vector"], dtype=np.float32) if r["vector"] else None
            if v is None or r["model"] != self.model_name:
                stale.append(len(vecs))
                vecs.append(None)
            else:
                vecs.append(v)
                dim = dim or v.shape[0]
        if stale:
            fresh = self._embed([rows[i]["text"] for i in stale])
            if fresh is None:
                return [], None
            with self._lock:
                for j, i in enumerate(stale):
                    vecs[i] = fresh[j]
                    self._conn.execute("UPDATE memories SET vector=?, model=? WHERE rowid=?",
                                       (fresh[j].tobytes(), self.model_name, rows[i]["rowid"]))
                self._conn.commit()
            dim = fresh.shape[1]
        keep = [i for i, v in enumerate(vecs) if v is not None and v.shape[0] == dim]
        ids = [rows[i]["id"] for i in keep]
        matrix = np.stack([vecs[i] for i in keep]) if keep else None
        with self._lock:
            self._vec_cache[ns] = (version, ids, matrix)
        return ids, matrix

    def search(self, query: str, namespace: Optional[str] = None, limit: int = 5,
               tags: Optional[Iterable[str]] = None, min_score: Optional[float] = None) -> List[Dict[str, Any]]:
        """Notes that match the query by meaning or by keywords, best first."""
        ns = check_namespace(namespace, self.default_namespace)
        query = (query or "").strip()
        if not query:
            raise MemoryRequestError("Say what to look for.")
        limit = max(1, min(int(limit), 100))
        threshold = self.min_score if min_score is None else float(min_score)
        want = set(_clean_tags(tags))

        cosine: Dict[str, float] = {}
        ids, matrix = self._vectors(ns)
        if matrix is not None:
            q = self._embed([query], query=True)
            if q is not None and q.shape[1] == matrix.shape[1]:
                sims = matrix @ q[0]
                top = np.argsort(-sims)[: max(limit * 5, 50)]
                cosine = {ids[i]: float(max(sims[i], 0.0)) for i in top}

        lexical: Dict[str, float] = {}
        match = fts_query(query)
        if match:
            with self._lock:
                try:
                    rows = self._conn.execute(
                        "SELECT m.id, bm25(memories_fts) AS s FROM memories_fts "
                        "JOIN memories m ON m.rowid = memories_fts.rowid "
                        "WHERE memories_fts MATCH ? AND m.namespace = ? ORDER BY s LIMIT ?",
                        (match, ns, max(limit * 5, 50)),
                    ).fetchall()
                except sqlite3.OperationalError:
                    rows = []
            if rows:
                raw = {r["id"]: -float(r["s"]) for r in rows}
                top = max(raw.values()) or 1.0
                lexical = {k: max(v, 0.0) / top for k, v in raw.items()}

        scores: Dict[str, float] = {}
        for k in set(cosine) | set(lexical):
            c, lx = cosine.get(k, 0.0), lexical.get(k, 0.0)
            # Keywords alone count for less than meaning, but a note that
            # matches both ranks above one that matches either.
            scores[k] = 0.7 * c + 0.3 * lx if cosine else lx
        ranked = sorted((k for k, s in scores.items() if s >= threshold), key=lambda k: -scores[k])
        if not ranked:
            return []
        with self._lock:
            marks = ",".join("?" * len(ranked))
            rows = {r["id"]: r for r in self._conn.execute(
                f"SELECT * FROM memories WHERE id IN ({marks})", ranked).fetchall()}
        out = []
        for k in ranked:
            r = rows.get(k)
            if r is None:
                continue
            note = self._row(r, scores[k])
            if want and not (want & set(note["tags"])):
                continue
            out.append(note)
            if len(out) >= limit:
                break
        return out


_stores: Dict[str, MemoryStore] = {}
_stores_lock = threading.Lock()


def get_memory_store(config: Dict[str, Any]) -> MemoryStore:
    """One store per database file in this process."""
    path = str(config.get("paths", {}).get("memory") or Path(config["paths"]["store"]) / "memory.db")
    with _stores_lock:
        store = _stores.get(path)
        if store is None:
            store = _stores[path] = MemoryStore(config, path=path)
        return store


def close_memory_stores() -> None:
    with _stores_lock:
        for store in _stores.values():
            store.close()
        _stores.clear()

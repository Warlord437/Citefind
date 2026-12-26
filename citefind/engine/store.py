"""SQLite storage for facts, their lineage and their history.

One file, ``<store>/facts.db``, next to the search index but separate from
it, so the engine can be reset, copied or moved without touching the index.
Every state change is written to ``fact_events``, which makes each fact's
history auditable ("certified from page 4 on Dec 22, stale when the file
changed on Jan 3").

The schema is plain SQL with no SQLite-only tricks outside the optional text
index, so the same tables can move to Postgres when one server serves a team.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence

SCHEMA_VERSION = 4  # 2: differences and claim_check (2.3.0); 3: verdict, quote_given, quote_by (2.4.0);
# 4: sentence, corrects, corrected_by, closest (2.5.0)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS facts (
    id TEXT PRIMARY KEY,
    text TEXT NOT NULL,
    state TEXT NOT NULL,
    scope TEXT NOT NULL,
    agent TEXT NOT NULL,
    task TEXT,
    tags TEXT NOT NULL DEFAULT '[]',
    reason TEXT,
    quote TEXT,
    source_kind TEXT,
    source_path TEXT,
    source_version TEXT,
    span_start INTEGER,
    span_end INTEGER,
    page INTEGER,
    page_end INTEGER,
    line_start INTEGER,
    line_end INTEGER,
    needs_review INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    checked_at REAL,
    seal TEXT,
    differences TEXT,
    claim_check TEXT,
    verdict TEXT,
    quote_given TEXT,
    quote_by TEXT,
    sentence TEXT,
    corrects TEXT,
    corrected_by TEXT,
    closest TEXT
);
CREATE INDEX IF NOT EXISTS facts_source ON facts(source_path);
CREATE INDEX IF NOT EXISTS facts_state ON facts(state, scope);
CREATE INDEX IF NOT EXISTS facts_task ON facts(task);
CREATE TABLE IF NOT EXISTS fact_parents (
    child_id TEXT NOT NULL,
    parent_id TEXT NOT NULL,
    PRIMARY KEY (child_id, parent_id)
);
CREATE INDEX IF NOT EXISTS fact_parents_parent ON fact_parents(parent_id);
CREATE TABLE IF NOT EXISTS fact_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    fact_id TEXT NOT NULL,
    at REAL NOT NULL,
    event TEXT NOT NULL,
    state_from TEXT,
    state_to TEXT,
    detail TEXT
);
CREATE INDEX IF NOT EXISTS fact_events_fact ON fact_events(fact_id, seq);
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    agent TEXT,
    started_at REAL NOT NULL,
    ended_at REAL,
    seen_at REAL
);
CREATE TABLE IF NOT EXISTS engine_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

COLUMNS = (
    "id", "text", "state", "scope", "agent", "task", "tags", "reason", "quote", "source_kind", "source_path",
    "source_version", "span_start", "span_end", "page", "page_end", "line_start", "line_end", "needs_review",
    "created_at", "updated_at", "checked_at", "seal", "differences", "claim_check", "verdict", "quote_given",
    "quote_by", "sentence", "corrects", "corrected_by", "closest",
)
JSON_COLUMNS = ("differences", "claim_check", "closest")


class FactStore:
    """Thread-safe access to ``facts.db``."""

    def __init__(self, path: str):
        self.path = str(path)
        if self.path != ":memory:":
            from ..validation import make_private_dir

            make_private_dir(Path(self.path).parent)
        self._lock = threading.RLock()
        self._depth = 0
        self._conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        from ..validation import make_private_files

        make_private_files(self.path)
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(_SCHEMA)
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(facts)")}
        if "seal" not in cols:  # facts.db made before seals existed
            self._conn.execute("ALTER TABLE facts ADD COLUMN seal TEXT")
        for col in ("differences", "claim_check", "verdict", "quote_given", "quote_by",  # before 2.3.0 / 2.4.0
                    "sentence", "corrects", "corrected_by", "closest"):  # before 2.5.0
            if col not in cols:
                self._conn.execute(f"ALTER TABLE facts ADD COLUMN {col} TEXT")
        if "seen_at" not in {r["name"] for r in self._conn.execute("PRAGMA table_info(tasks)")}:
            self._conn.execute("ALTER TABLE tasks ADD COLUMN seen_at REAL")
        self._key = self._load_key()
        self._conn.execute(
            "INSERT INTO engine_meta(key, value) VALUES ('schema_version', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value WHERE CAST(value AS INTEGER) < ?",
            (str(SCHEMA_VERSION), SCHEMA_VERSION)
        )

    def _load_key(self) -> bytes:
        """The secret that seals Certified rows, kept in ``facts.db.key`` (mode 0600)."""
        if self.path == ":memory:":
            return secrets.token_bytes(32)
        key_path = self.path + ".key"
        try:
            fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            with open(key_path, "rb") as f:
                key = f.read()
            if len(key) >= 32:
                return key
            raise RuntimeError(f"The seal key {key_path} is damaged; move it away to start a new one.")
        key = secrets.token_bytes(32)
        with os.fdopen(fd, "wb") as f:
            f.write(key)
        return key

    SEALED = ("id", "text", "quote", "source_kind", "source_path", "source_version", "span_start", "span_end",
              "state")

    def seal_for(self, row: Dict[str, Any]) -> str:
        """A keyed hash of what a Certified row claims. A row edited outside the engine fails it."""
        msg = json.dumps([row.get(k) for k in self.SEALED], ensure_ascii=False, default=str)
        return hmac.new(self._key, msg.encode("utf-8"), hashlib.sha256).hexdigest()

    def seal_ok(self, row: Dict[str, Any]) -> bool:
        return bool(row.get("seal")) and hmac.compare_digest(str(row["seal"]), self.seal_for(row))

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """One write transaction. Nested calls join the outer one, so a batch commits once."""
        with self._lock:
            if self._depth:
                self._depth += 1
                try:
                    yield self._conn
                finally:
                    self._depth -= 1
                return
            self._conn.execute("BEGIN IMMEDIATE")
            self._depth = 1
            try:
                yield self._conn
            except BaseException:
                self._depth = 0
                self._conn.execute("ROLLBACK")
                raise
            self._depth = 0
            self._conn.execute("COMMIT")

    # rows -----------------------------------------------------------------
    @staticmethod
    def new_id() -> str:
        return "f_" + uuid.uuid4().hex[:16]

    def insert(self, row: Dict[str, Any], parents: Sequence[str] = (), event: str = "created",
               detail: Optional[Dict[str, Any]] = None) -> None:
        values = {k: row.get(k) for k in COLUMNS}
        values["tags"] = json.dumps(list(row.get("tags") or []))
        for k in JSON_COLUMNS:
            values[k] = json.dumps(row[k]) if row.get(k) else None
        values["needs_review"] = int(bool(row.get("needs_review")))
        with self.transaction() as c:
            c.execute(
                f"INSERT INTO facts({', '.join(COLUMNS)}) VALUES ({', '.join('?' for _ in COLUMNS)})",
                [values[k] for k in COLUMNS],
            )
            for p in parents:
                c.execute("INSERT OR IGNORE INTO fact_parents(child_id, parent_id) VALUES (?, ?)", (row["id"], p))
            self._event(c, row["id"], event, None, row["state"], detail)

    def update(self, fact_id: str, changes: Dict[str, Any], event: Optional[str],
               detail: Optional[Dict[str, Any]] = None) -> None:
        changes = dict(changes)
        changes.setdefault("updated_at", time.time())
        if "tags" in changes:
            changes["tags"] = json.dumps(list(changes["tags"] or []))
        for k in JSON_COLUMNS:
            if k in changes:
                changes[k] = json.dumps(changes[k]) if changes[k] else None
        cols = [k for k in changes if k in COLUMNS and k != "id"]
        with self.transaction() as c:
            before = c.execute("SELECT state FROM facts WHERE id = ?", (fact_id,)).fetchone()
            if before is None:
                return
            c.execute(f"UPDATE facts SET {', '.join(f'{k} = ?' for k in cols)} WHERE id = ?",
                      [changes[k] for k in cols] + [fact_id])
            if event:
                self._event(c, fact_id, event, before["state"], changes.get("state", before["state"]), detail)

    def touch(self, fact_id: str, at: Optional[float] = None) -> None:
        with self._lock:
            self._conn.execute("UPDATE facts SET checked_at = ? WHERE id = ?", (at or time.time(), fact_id))

    @staticmethod
    def _event(c: sqlite3.Connection, fact_id: str, event: str, state_from: Optional[str],
               state_to: Optional[str], detail: Optional[Dict[str, Any]]) -> None:
        c.execute(
            "INSERT INTO fact_events(fact_id, at, event, state_from, state_to, detail) VALUES (?, ?, ?, ?, ?, ?)",
            (fact_id, time.time(), event, state_from, state_to, json.dumps(detail) if detail else None),
        )

    def get(self, fact_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM facts WHERE id = ?", (fact_id,)).fetchone()
        return self._with_parents([self._row(row)])[0] if row else None

    def _with_parents(self, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Add ``built_on``, the ids each fact was built on, with one query for all of them."""
        if not rows:
            return rows
        links: Dict[str, List[str]] = {}
        ids = [r["id"] for r in rows]
        with self._lock:
            for i in range(0, len(ids), 500):
                part = ids[i:i + 500]
                for r in self._conn.execute(
                        f"SELECT child_id, parent_id FROM fact_parents WHERE child_id IN "
                        f"({', '.join('?' for _ in part)}) ORDER BY rowid", part):
                    links.setdefault(r["child_id"], []).append(r["parent_id"])
        for r in rows:
            r["built_on"] = links.get(r["id"], [])
        return rows

    def select(self, where: str = "", params: Sequence[Any] = (), order: str = "created_at DESC",
               limit: Optional[int] = None, offset: int = 0) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM facts" + (f" WHERE {where}" if where else "") + f" ORDER BY {order}"
        args = list(params)
        if limit is not None or offset:
            sql += " LIMIT ? OFFSET ?"
            args += [-1 if limit is None else int(limit), int(offset)]
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        return self._with_parents([self._row(r) for r in rows])

    def count(self, where: str = "", params: Sequence[Any] = ()) -> int:
        sql = "SELECT COUNT(*) FROM facts" + (f" WHERE {where}" if where else "")
        with self._lock:
            return int(self._conn.execute(sql, list(params)).fetchone()[0])

    def ids_for_source(self, path: str) -> List[str]:
        with self._lock:
            rows = self._conn.execute("SELECT id FROM facts WHERE source_path = ?", (path,)).fetchall()
        return [r["id"] for r in rows]

    def ids_under(self, root: str) -> List[str]:
        prefix = root.rstrip("/\\") + os.sep
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, source_path FROM facts WHERE source_path = ? OR substr(source_path, 1, ?) = ?",
                (root, len(prefix), prefix),
            ).fetchall()
        return [r["id"] for r in rows]

    def parents(self, fact_id: str) -> List[str]:
        with self._lock:
            rows = self._conn.execute("SELECT parent_id FROM fact_parents WHERE child_id = ?", (fact_id,)).fetchall()
        return [r["parent_id"] for r in rows]

    def children(self, fact_ids: Iterable[str]) -> List[str]:
        ids = list(fact_ids)
        if not ids:
            return []
        with self._lock:
            rows = self._conn.execute(
                f"SELECT DISTINCT child_id FROM fact_parents WHERE parent_id IN ({', '.join('?' for _ in ids)})", ids
            ).fetchall()
        return [r["child_id"] for r in rows]

    def history(self, fact_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT at, event, state_from, state_to, detail FROM fact_events WHERE fact_id = ? ORDER BY seq",
                (fact_id,),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["detail"] = json.loads(d["detail"]) if d["detail"] else None
            out.append(d)
        return out

    # tasks ----------------------------------------------------------------
    def start_task(self, task: str, agent: Optional[str]) -> float:
        """Open ``task`` if it isn't open yet and return when it started. Safe when two agents race."""
        with self.transaction() as c:
            c.execute("INSERT OR IGNORE INTO tasks(id, agent, started_at) VALUES (?, ?, ?)", (task, agent, time.time()))
            row = c.execute("SELECT started_at FROM tasks WHERE id = ?", (task,)).fetchone()
        return float(row["started_at"])

    def task_ended(self, task: str) -> bool:
        with self._lock:
            row = self._conn.execute("SELECT ended_at FROM tasks WHERE id = ?", (task,)).fetchone()
        return bool(row and row["ended_at"] is not None)

    def agent_work_at(self, when: float, margin: float = 0.02) -> Optional[str]:
        """The id of a task that was open at ``when`` (within ``margin`` seconds), or None.

        Clocks that filesystems use for change times can run a few milliseconds
        behind ``time.time()``, so a change just before a task's start counts
        as during it.
        """
        with self._lock:
            row = self._conn.execute(
                "SELECT id FROM tasks WHERE started_at <= ? AND "
                "COALESCE(ended_at, seen_at + ?, ?) >= ? LIMIT 1",
                (when + margin, self.HEARTBEAT_GRACE, float("inf"), when),
            ).fetchone()
        return row["id"] if row else None

    # A session task (an MCP server's) sends a heartbeat. If its process dies
    # without ending it, its window closes this many seconds after the last one,
    # so a crash doesn't hold every later edit back for ever.
    HEARTBEAT_GRACE = 300.0

    def heartbeat(self, task: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE tasks SET seen_at = ? WHERE id = ? AND ended_at IS NULL", (time.time(), task))

    def any_open_task(self) -> Optional[str]:
        with self._lock:
            row = self._conn.execute(
                "SELECT id FROM tasks WHERE ended_at IS NULL AND (seen_at IS NULL OR seen_at + ? >= ?) LIMIT 1",
                (self.HEARTBEAT_GRACE, time.time())).fetchone()
        return row["id"] if row else None

    def task_started(self, task: str) -> Optional[float]:
        with self._lock:
            row = self._conn.execute("SELECT started_at FROM tasks WHERE id = ?", (task,)).fetchone()
        return float(row["started_at"]) if row else None

    def end_task_row(self, task: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE tasks SET ended_at = ? WHERE id = ?", (time.time(), task))

    @staticmethod
    def _row(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        d["tags"] = json.loads(d.get("tags") or "[]")
        for k in JSON_COLUMNS:
            d[k] = json.loads(d[k]) if d.get(k) else None
        d["needs_review"] = bool(d.get("needs_review"))
        return d

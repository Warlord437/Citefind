"""Django-style queries over facts.

    lib.certified.filter(source__path__startswith="/papers", agent="writer")
    lib.facts.filter(state__in=["stale", "draft"]).exclude(task="t1").order_by("-created")[:10]

Field names are checked against a fixed list, so no caller text ever reaches
SQL except as a bound value.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Tuple

FIELDS: Dict[str, str] = {
    "id": "id",
    "text": "text",
    "state": "state",
    "scope": "scope",
    "agent": "agent",
    "task": "task",
    "quote": "quote",
    "reason": "reason",
    "source__kind": "source_kind",
    "source__path": "source_path",
    "source__version": "source_version",
    "page": "page",
    "line": "line_start",
    "line_start": "line_start",
    "line_end": "line_end",
    "needs_review": "needs_review",
    "created": "created_at",
    "updated": "updated_at",
    "checked": "checked_at",
    "tags": "tags",
    "differences": "differences",
}

LOOKUPS = ("exact", "iexact", "in", "contains", "icontains", "startswith", "endswith", "under",
           "gt", "gte", "lt", "lte", "isnull")
STATES = ("draft", "certified", "stale", "archived")
_SCALARS = (str, int, float, bool, type(None))


class QueryError(ValueError):
    pass


def _like_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _condition(key: str, value: Any) -> Tuple[str, List[Any]]:
    lookup = "exact"
    field = key
    for name in LOOKUPS:
        if key.endswith("__" + name):
            field, lookup = key[: -(len(name) + 2)], name
            break
    if field not in FIELDS:
        raise QueryError(f"Unknown field {field!r}. Fields: {', '.join(sorted(FIELDS))}")
    col = FIELDS[field]
    if lookup == "in":
        if isinstance(value, (str, bytes)) or not hasattr(value, "__iter__"):
            raise QueryError(f"{key} needs a list of values, not {type(value).__name__}")
        value = list(value)
        bad = [v for v in value if not isinstance(v, _SCALARS)]
        if bad:
            raise QueryError(f"{key} values must be text or numbers")
    elif lookup != "isnull" and not isinstance(value, _SCALARS):
        raise QueryError(f"{key} needs a single value, not {type(value).__name__}")
    if field == "state":
        for v in (value if lookup == "in" else [value]):
            if lookup in ("exact", "in") and v not in STATES:
                raise QueryError(f"Unknown state {v!r}. States: {', '.join(STATES)}")
    if field == "tags":
        if lookup not in ("contains", "exact"):
            raise QueryError("tags supports only tags=... or tags__contains=...")
        return "EXISTS (SELECT 1 FROM json_each(facts.tags) WHERE json_each.value = ?)", [value]
    if lookup == "under":
        root = str(value).rstrip("/\\")
        return f"({col} = ? OR substr({col}, 1, ?) IN (?, ?))", [root, len(root) + 1, root + "/", root + "\\"]
    if field == "needs_review" and isinstance(value, bool):
        value = int(value)
    if lookup == "exact":
        if value is None:
            return f"{col} IS NULL", []
        return f"{col} = ?", [value]
    if lookup == "iexact":
        return f"lower({col}) = lower(?)", [value]
    if lookup == "in":
        if not value:
            return "0", []
        # One JSON parameter, so a list of any length stays under SQLite's variable limit.
        return f"{col} IN (SELECT value FROM json_each(?))", [json.dumps(value)]
    if lookup in ("contains", "icontains"):
        # SQLite LIKE ignores ASCII case; "contains" adds an exact instr check.
        cond = f"{col} LIKE ? ESCAPE '\\'"
        args = [f"%{_like_escape(str(value))}%"]
        if lookup == "contains":
            cond += f" AND instr({col}, ?) > 0"
            args.append(str(value))
        return cond, args
    if lookup == "startswith":
        return f"substr({col}, 1, ?) = ?", [len(str(value)), str(value)]
    if lookup == "endswith":
        return f"substr({col}, length({col}) - ? + 1) = ?", [len(str(value)), str(value)]
    if lookup in ("gt", "gte", "lt", "lte"):
        op = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<="}[lookup]
        return f"{col} {op} ?", [value]
    if lookup == "isnull":
        return (f"{col} IS NULL", []) if value else (f"{col} IS NOT NULL", [])
    raise QueryError(f"Unknown lookup {lookup!r}")


class QuerySet:
    """A lazy, chainable query. Iterating it runs it; certified rows are checked on read."""

    def __init__(self, store, wrap: Callable[[Dict[str, Any]], Any], check: Optional[Callable] = None,
                 conds: Sequence[Tuple[str, List[Any]]] = (), order: str = "created_at DESC",
                 limit: Optional[int] = None, offset: int = 0, states: Optional[frozenset] = None,
                 unchecked: bool = False):
        self._store = store
        self._unchecked = unchecked
        # Rows can change state when they are checked on read; a query that asked for
        # certified facts must not return one that just turned stale.
        self._states = states
        self._wrap = wrap
        self._check = check
        self._conds = list(conds)
        self._order = order
        self._limit = limit
        self._offset = offset

    def _clone(self, **kw) -> "QuerySet":
        args = dict(store=self._store, wrap=self._wrap, check=self._check, conds=self._conds,
                    order=self._order, limit=self._limit, offset=self._offset, states=self._states,
                    unchecked=self._unchecked)
        args.update(kw)
        return QuerySet(**args)

    def filter(self, **lookups) -> "QuerySet":
        states = self._states
        for k, v in lookups.items():
            if k in ("state", "state__exact"):
                wanted = frozenset([v])
            elif k == "state__in":
                wanted = frozenset(v)
            else:
                continue
            states = wanted if states is None else states & wanted
        return self._clone(conds=self._conds + [_condition(k, v) for k, v in lookups.items()], states=states)

    def exclude(self, **lookups) -> "QuerySet":
        conds = []
        for k, v in lookups.items():
            sql, args = _condition(k, v)
            conds.append((f"NOT ({sql})", args))
        return self._clone(conds=self._conds + conds)

    def order_by(self, *fields: str) -> "QuerySet":
        parts = []
        for f in fields:
            desc = f.startswith("-")
            name = f.lstrip("-")
            if name not in FIELDS or name == "tags":
                raise QueryError(f"Can't order by {name!r}")
            parts.append(f"{FIELDS[name]} {'DESC' if desc else 'ASC'}")
        return self._clone(order=", ".join(parts) or "created_at DESC")

    def checked(self, on: bool = True) -> "QuerySet":
        """Turn the check against the source on read off (``False``) for bulk exports.

        Rows read this way were not checked, so a Certified row comes back with
        ``verified`` False and ``.certified`` False: it may have gone stale.
        """
        return self._clone(check=self._check if on else None, unchecked=not on)

    def _where(self) -> Tuple[str, List[Any]]:
        sql = " AND ".join(f"({c})" for c, _ in self._conds)
        args = [a for _, xs in self._conds for a in xs]
        return sql, args

    def count(self) -> int:
        """How many facts the query returns. Certified rows are checked first, as when iterating."""
        if self._check is not None and (self._states is None or "certified" in self._states):
            return len(self.all())
        where, args = self._where()
        total = max(0, self._store.count(where, args) - self._offset)
        return total if self._limit is None else min(total, self._limit)

    def exists(self) -> bool:
        return self[:1].first() is not None

    def all(self) -> List[Any]:
        where, args = self._where()
        rows = self._store.select(where, args, order=self._order, limit=self._limit, offset=self._offset)
        if self._check is not None:
            rows = [self._check(r) for r in rows]
            if self._states is not None:
                rows = [r for r in rows if r["state"] in self._states]
        elif self._unchecked:
            rows = [dict(r, verified=False) if r["state"] == "certified" else r for r in rows]
        return [self._wrap(r) for r in rows]

    def first(self) -> Optional[Any]:
        items = self._clone(limit=1).all()
        return items[0] if items else None

    def get(self, **lookups) -> Any:
        items = self.filter(**lookups)._clone(limit=2).all()
        if len(items) != 1:
            raise LookupError(f"Expected one fact, found {len(items)}")
        return items[0]

    def __iter__(self) -> Iterator[Any]:
        return iter(self.all())

    def __len__(self) -> int:
        return self.count()

    def __getitem__(self, key):
        if isinstance(key, slice):
            if key.step not in (None, 1):
                raise QueryError("Slices with a step are not supported")
            start = key.start or 0
            stop = key.stop
            if start < 0 or (stop is not None and stop < 0):
                raise QueryError("Negative indexes are not supported; use order_by() to reverse")
            limit = None if stop is None else max(0, stop - start)
            if self._limit is not None:  # slicing a slice stays inside it
                room = max(0, self._limit - start)
                limit = room if limit is None else min(limit, room)
            return self._clone(offset=self._offset + start, limit=limit)
        index = int(key)
        if index < 0:
            raise QueryError("Negative indexes are not supported; use order_by() to reverse")
        if self._limit is not None and index >= self._limit:
            raise IndexError(key)
        items = self._clone(offset=self._offset + index, limit=1).all()
        if not items:
            raise IndexError(key)
        return items[0]

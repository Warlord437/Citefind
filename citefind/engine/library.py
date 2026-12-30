"""``Library``: the engine as an importable Python API.

    from citefind.engine import Library

    lib = Library()                                   # uses your Citefind config
    fact = lib.save("Retries stop after 3 attempts",
                    quote="MAX_RETRIES = 3", source="/repo/client.py")
    fact.state, fact.location                         # 'certified', '/repo/client.py:40'

    lib.certified.filter(source__path__startswith="/repo", agent="reviewer")

    board = lib.whiteboard("pr-128", agent="reviewer")
    board.note("Probably flaky on Windows")           # draft, this task only
    board.note("Docs say the limit is 3", quote="limit of 3 retries", source="/repo/README.md")
    board.end()                                       # quoted notes move up, the rest are archived

The same calls back the CLI, the MCP tools and the HTTP API, so people and
agents read and write one set of facts.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from .core import ARCHIVED, CERTIFIED, DRAFT, STALE, Engine, Fact
from .query import QuerySet
from .sources import CodeSource, DocumentSource, SourceRegistry
from .store import FactStore


def engine_from_config(config: Optional[Dict[str, Any]] = None) -> Engine:
    from ..config import chunk_salt, get_config

    if config is None:
        config = get_config()
    eng = config.get("engine") or {}
    paths = config["paths"]
    facts_path = paths.get("facts") or str(Path(paths["store"]) / "facts.db")
    from ..validation import make_private_store

    make_private_store(paths["store"])
    document = DocumentSource(paths["catalog"], trusted_roots=eng.get("trusted_roots") or [],
                              chunk_salt=lambda path: chunk_salt(config, path))
    code = CodeSource(eng.get("code_roots") or [])
    from .claimcheck import judge_from_config

    return Engine(FactStore(facts_path), SourceRegistry(document=document, code=code),
                  min_quote_words=eng.get("min_quote_words", 4), claim_judge=judge_from_config(eng),
                  correct=bool(eng.get("correct", True)), meaning=bool(eng.get("meaning_search", False)))


class Whiteboard:
    """Rough notes for one task. Only this task sees its drafts; ``end()`` sorts them."""

    def __init__(self, library: "Library", task: str, agent: str = "default"):
        self.library = library
        self.task = task
        self.agent = agent
        library.engine.start_task(task, agent)

    def note(self, text: str, *, quote: Optional[str] = None, source: Optional[str] = None,
             page: Optional[int] = None, line: Optional[int] = None, parents: Sequence[str] = (),
             tags: Iterable[str] = ()) -> Fact:
        return self.library.save(text, quote=quote, source=source, page=page, line=line, agent=self.agent,
                                 task=self.task, parents=parents, tags=tags)

    @property
    def facts(self) -> QuerySet:
        return self.library.all.filter(task=self.task)

    @property
    def drafts(self) -> QuerySet:
        return self.facts.filter(state=DRAFT)

    def end(self) -> Dict[str, List[str]]:
        return self.library.engine.end_task(self.task)

    def handoff(self) -> Dict[str, Any]:
        """What the next agent should read from this task: proven facts, corrected lines, closest lines."""
        return self.library.engine.handoff(self.task)


class Library:
    def __init__(self, config: Optional[Dict[str, Any]] = None, *, engine: Optional[Engine] = None):
        self.engine = engine or engine_from_config(config)

    # queries ---------------------------------------------------------------
    @property
    def all(self) -> QuerySet:
        """Every fact, including the drafts on every task's whiteboard. Newest first."""
        return QuerySet(self.engine.store, wrap=Fact, check=self.engine.check_row)

    @property
    def facts(self) -> QuerySet:
        """Every fact except other tasks' whiteboard drafts, newest first.

        Certified ones are checked against their source on read. A task's
        drafts are seen through its whiteboard, or through ``lib.all``.
        """
        return self.all.exclude(scope="task")

    @property
    def certified(self) -> QuerySet:
        return self.facts.filter(state=CERTIFIED)

    @property
    def drafts(self) -> QuerySet:
        return self.facts.filter(state=DRAFT)

    @property
    def stale(self) -> QuerySet:
        return self.facts.filter(state=STALE)

    @property
    def archived(self) -> QuerySet:
        return self.facts.filter(state=ARCHIVED)

    def get(self, fact_id: str) -> Optional[Fact]:
        return self.engine.get(fact_id)

    def history(self, fact_id: str) -> List[Dict[str, Any]]:
        return self.engine.store.history(fact_id)

    # writes ----------------------------------------------------------------
    def save(self, text: str, **kwargs) -> Fact:
        return self.engine.propose(text, **kwargs)

    def whiteboard(self, task: str, agent: str = "default") -> Whiteboard:
        return Whiteboard(self, task, agent)

    def source_changed(self, path: str) -> Dict[str, List[str]]:
        return self.engine.source_changed(path)

    def archive(self, fact_id: str, reason: str = "archived by request") -> Optional[Fact]:
        return self.engine.archive(fact_id, reason)

    def handoff(self, task) -> Dict[str, Any]:
        """What the next agent should read from ``task`` (an id or a list of ids). See ``Engine.handoff``."""
        return self.engine.handoff(task)

    def close(self) -> None:
        self.engine.close()

    def __enter__(self) -> "Library":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

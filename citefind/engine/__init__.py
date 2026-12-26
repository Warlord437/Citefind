"""Citefind's fact engine: Certified facts that stay tied to their sources.

One engine for people and agents, for documents and code. See
``docs/ENGINE.md`` for the design.
"""

from .core import ARCHIVED, CERTIFIED, DRAFT, STALE, Engine, EngineError, Fact
from .handoff import format_handoff
from .locate import sentence_around
from .meaning import MeaningFinder, closest_by_meaning
from .library import Library, Whiteboard, engine_from_config
from .query import QueryError, QuerySet
from .sources import CODE, DOCUMENT, CodeSource, DocumentSource, SourceRegistry, SourceText, SourceUnavailable, as_source
from .store import FactStore

__all__ = [
    "as_source",
    "ARCHIVED", "CERTIFIED", "DRAFT", "STALE", "CODE", "DOCUMENT",
    "Engine", "EngineError", "Fact", "Library", "Whiteboard", "engine_from_config",
    "QueryError", "QuerySet", "CodeSource", "DocumentSource", "SourceRegistry", "SourceText",
    "SourceUnavailable", "FactStore", "format_handoff",
    "sentence_around", "closest_by_meaning", "MeaningFinder",
]

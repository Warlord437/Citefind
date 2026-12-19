"""Citefind: a private research memory over your own files.

Combines semantic vector search (sentence-transformers + Qdrant) with keyword
search (SQLite FTS5 / BM25), with incremental, checkpointed indexing.
"""

__version__ = "2.1.0"

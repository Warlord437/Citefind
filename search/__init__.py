"""local-agent: private, local hybrid search over your own files.

Combines semantic vector search (sentence-transformers + Qdrant) with keyword
search (SQLite FTS5 / BM25), with incremental, checkpointed indexing.
"""

__version__ = "1.2.0"

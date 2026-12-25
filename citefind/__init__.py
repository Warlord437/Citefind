"""Citefind: a private research memory over your own files.

Combines semantic vector search (an embedding model + Qdrant) with keyword
search (SQLite FTS5 / BM25), with incremental, checkpointed indexing, and a
fact engine that certifies a claim only when a trusted file backs it.

    import citefind
    cf = citefind.open()
    cf.search("sleep and memory")
    cf.check("Sleep helps memory.", source="Title: Sleep study")
"""

__version__ = "2.4.0"


def open(*args, **kwargs):  # noqa: A001 - citefind.open() reads naturally
    """Open Citefind for code and agents. See :func:`citefind.client.open`."""
    from .client import open as _open

    return _open(*args, **kwargs)


def __getattr__(name):
    if name in ("Citefind", "Check", "AnswerCheck", "Hit", "Task", "CitefindError"):
        from . import client

        return getattr(client, name)
    raise AttributeError(f"module 'citefind' has no attribute {name!r}")

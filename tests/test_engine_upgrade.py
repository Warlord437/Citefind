"""Upgrading from a release whose index may hold wrong word offsets.

Before 2.2.0 the indexer counted the overlapping windows of a long passage
with no sentence punctuation as new words, so the text the fact engine
rebuilds from the index repeated words. The chunk format is part of every
file ID, so files indexed the old way are read again by the next index run,
and until then the engine refuses to check quotes against them.
"""

import os
import time

import citefind.config
from citefind.config import chunk_salt
from citefind.engine import CERTIFIED, DRAFT, engine_from_config
from citefind.engine.library import Library
from citefind.indexer import run_complete_index


def _long_file(docs):
    path = docs / "long.txt"
    path.write_text(" ".join(f"alpha{i}" for i in range(400)) + "\n")
    old = time.time() - 3600
    os.utime(path, (old, old))
    return path


def test_chunk_format_is_part_of_the_salt(config):
    assert chunk_salt(config, "a.txt").startswith(citefind.config.CHUNK_FORMAT + ":")
    assert chunk_salt(config, "a.pdf").endswith(":pages1")


def test_file_indexed_the_old_way_is_refused_then_reindexed(config, docs, monkeypatch):
    path = _long_file(docs)
    with monkeypatch.context() as m:
        m.setattr(citefind.config, "CHUNK_FORMAT", "chunks-v2")
        run_complete_index([str(docs)], config=config)

    lib = Library(engine=engine_from_config(config))
    try:
        f = lib.save("x", quote="alpha176 alpha177 alpha178 alpha179 alpha180", source=str(path))
        assert f.state == DRAFT
        assert "older version" in f.reason

        stats = run_complete_index([str(docs)], config=config)
        assert stats.files_processed >= 1  # read again, not skipped as unchanged

        g = lib.save("x", quote="alpha176 alpha177 alpha178 alpha179 alpha180", source=str(path))
        assert g.state == CERTIFIED
        # Words from both sides of a window seam that are not next to each other in the file.
        h = lib.save("x", quote="alpha177 alpha178 alpha149 alpha150 alpha151", source=str(path))
        assert not h.certified
    finally:
        lib.close()


def test_current_index_is_accepted(config, docs):
    path = _long_file(docs)
    run_complete_index([str(docs)], config=config)
    lib = Library(engine=engine_from_config(config))
    try:
        assert lib.save("x", quote="alpha10 alpha11 alpha12 alpha13", source=str(path)).state == CERTIFIED
    finally:
        lib.close()

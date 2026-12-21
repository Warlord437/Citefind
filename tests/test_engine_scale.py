"""The fact engine reads each source once per version, however many facts quote it (QA report H4, H5, H7)."""

import time

import pytest

from citefind.engine import CodeSource, DocumentSource, Engine, FactStore, Library, SourceRegistry
from citefind.indexer import run_complete_index


@pytest.fixture
def counted(config, tmp_path, monkeypatch):
    docs = tmp_path / "papers"
    docs.mkdir()
    sentences = [f"Sentence {i} reports measurement alpha{i} under condition beta{i} carefully." for i in range(3000)]
    (docs / "long.txt").write_text(" ".join(sentences))
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "big.py").write_text("".join(f"VALUE_{i} = {i}  # setting number {i}\n" for i in range(3000)))
    run_complete_index([str(docs)], config=config)
    time.sleep(0.05)
    reads = {"document": 0, "code": 0}
    for cls, kind in ((DocumentSource, "document"), (CodeSource, "code")):
        original = cls.read

        def read(self, path, _original=original, _kind=kind):
            reads[_kind] += 1
            return _original(self, path)

        monkeypatch.setattr(cls, "read", read)
    document = DocumentSource(config["paths"]["catalog"])
    engine = Engine(FactStore(str(tmp_path / "facts.db")), SourceRegistry(document=document, code=CodeSource([str(repo)])))
    lib = Library(engine=engine)
    yield lib, docs, repo, reads, document, sentences
    lib.close()


def test_many_saves_against_one_document_read_it_once(counted):
    lib, docs, _, reads, _, sentences = counted
    for i in range(0, 600, 3):
        assert lib.save("x", quote=sentences[i].rstrip("."), source=str(docs / "long.txt")).certified
    assert reads["document"] == 1


def test_a_changed_file_is_read_once_for_all_its_facts(counted):
    lib, _, repo, reads, _, _ = counted
    path = repo / "big.py"
    ids = [lib.save("x", quote=f"VALUE_{i} = {i}  # setting number {i}", source=str(path)).id for i in range(0, 600, 3)]
    path.write_text("# header\n" + path.read_text())
    before = reads["code"]
    result = lib.source_changed(str(path))
    assert sorted(result["moved"]) == sorted(ids)
    assert reads["code"] - before == 1


def test_reading_a_long_list_uses_one_connection_and_writes_nothing(counted):
    lib, docs, _, _, document, sentences = counted
    for i in range(300):
        lib.save("x", quote=sentences[i].rstrip("."), source=str(docs / "long.txt"))
    writes_before = lib.engine.store._conn.total_changes
    assert len(list(lib.certified)) == 300
    assert len(document._all) == 1
    assert lib.engine.store._conn.total_changes == writes_before


def test_end_of_task_with_many_drafts_is_quick(counted):
    lib, _, _, _, _, _ = counted
    board = lib.whiteboard("big-task", agent="a")
    for i in range(2000):
        board.note(f"draft {i}")
    started = time.perf_counter()
    result = board.end()
    assert len(result["archived"]) == 2000
    assert time.perf_counter() - started < 5

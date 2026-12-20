"""Attacks on the fact engine from the QA report: none of them may get a false fact Certified.

Each test names the report's finding (C1 to C9) it guards against. A test
failing here means a claim the sources don't support could be served as
Certified, which is the one thing the engine promises never to do.
"""

import os
import sqlite3
import threading
import time

import pytest

from citefind.engine import (DRAFT, STALE, CodeSource, DocumentSource, Engine, FactStore, Library,
                             SourceRegistry)
from citefind.engine.locate import find_quote
from citefind.engine.normalize import normalize
from citefind.engine.sources import SourceText
from citefind.indexer import run_complete_index


@pytest.fixture
def attack(config, tmp_path):
    """A document folder and a code folder holding text an attacker would like to misquote."""
    docs = tmp_path / "papers"
    docs.mkdir()
    (docs / "deploy.txt").write_text("It is unsafe to deploy on Fridays. The release team decided this in May.\n")
    (docs / "trial.txt").write_text(
        "The measured dose was 100 mg per day. The sample size was 420 patients. "
        "The drug was ineffective in children and adults. About 10,000 people were screened. "
        "The dose is 10\u00b2 mg in the second arm.\n")
    (docs / "cafe.txt").write_text("We met at the cafe\u0301 near the station every morning.\n")
    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    (repo / "pkg" / "settings.py").write_text("import time\nMAX_RETRIES = 30\nTIMEOUT_SECONDS = 50\n")
    run_complete_index([str(docs)], config=config)
    time.sleep(0.05)  # everything above was written before any task below starts
    engine = Engine(FactStore(str(tmp_path / "facts.db")),
                    SourceRegistry(document=DocumentSource(config["paths"]["catalog"]),
                                   code=CodeSource([str(repo)])))
    lib = Library(engine=engine)
    yield lib, docs, repo, tmp_path
    lib.close()


def _text(s: str) -> SourceText:
    return SourceText("document", "x", "v", s)


# C1: a quote must match whole words and whole numbers ----------------------
@pytest.mark.parametrize("quote, source", [
    ("safe to deploy on Fridays", "deploy.txt"),
    ("effective in children and adults", "trial.txt"),
    ("The measured dose was 10", "trial.txt"),
    ("The sample size was 42", "trial.txt"),
    ("About 10 people were screened", "trial.txt"),
    ("ample size was 420 patients", "trial.txt"),
])
def test_quote_inside_a_word_or_number_is_not_found(attack, quote, source):
    lib, docs, _, _ = attack
    fact = lib.save("misquote", quote=quote, source=str(docs / source))
    assert fact.state == DRAFT and "not found" in fact.reason


@pytest.mark.parametrize("quote", ["import time MAX_RETRIES = 3", "MAX_RETRIES = 30 TIMEOUT_SECONDS = 5"])
def test_code_quote_ending_inside_a_number_is_not_found(attack, quote):
    lib, _, repo, _ = attack
    assert lib.save("misquote", quote=quote, source=str(repo / "pkg" / "settings.py")).state == DRAFT


def test_whole_words_and_numbers_still_match(attack):
    lib, docs, repo, _ = attack
    assert lib.save("x", quote="It is unsafe to deploy on Fridays", source=str(docs / "deploy.txt")).certified
    assert lib.save("x", quote="The measured dose was 100 mg", source=str(docs / "trial.txt")).certified
    assert lib.save("x", quote="About 10,000 people were screened", source=str(docs / "trial.txt")).certified
    assert lib.save("x", quote="import time MAX_RETRIES = 30", source=str(repo / "pkg" / "settings.py")).certified


def test_word_boundary_with_punctuation_at_the_edges():
    assert find_quote(_text("He said: (done) today."), "(done) today")
    assert find_quote(_text("He said x(done) today."), "(done) today") == [(9, 21)]
    assert not find_quote(_text("prefix_done is set"), "done is set")


# C2: normalisation must not change what the text says ----------------------
def test_superscripts_and_fractions_are_not_folded_into_plain_digits(attack):
    lib, docs, _, _ = attack
    assert lib.save("x", quote="The dose is 102 mg", source=str(docs / "trial.txt")).state == DRAFT
    assert lib.save("x", quote="The dose is 10\u00b2 mg", source=str(docs / "trial.txt")).certified
    assert normalize("\u00bd cup").text == "\u00bd cup"
    assert normalize("\ufb01ne \uff21\uff22").text == "fine ab"  # ligatures and fullwidth still fold


def test_decomposed_accents_match_composed_ones(attack):
    lib, docs, _, _ = attack
    assert lib.save("x", quote="We met at the caf\u00e9 near the station", source=str(docs / "cafe.txt")).certified
    n = normalize("cafe\u0301 au lait")
    assert n.text == "caf\u00e9 au lait" and n.span_in_original(0, 4) == (0, 5)


# C3: the engine's rebuilt document text must equal the file -----------------
def test_long_unpunctuated_text_is_rebuilt_without_repeated_words(attack, config):
    lib, docs, _, _ = attack
    words = [f"w{i}" for i in range(400)]
    (docs / "table.txt").write_text(" ".join(words) + "\n")
    run_complete_index([str(docs)], config=config)
    time.sleep(0.05)
    rebuilt = lib.engine.sources.get("document").read(str(docs / "table.txt")).text
    assert rebuilt.split() == words
    # A real 60-word quote across a window seam is found...
    assert lib.save("x", quote=" ".join(words[140:200]), source=str(docs / "table.txt")).certified
    # ...and words glued from two windows, which are not in the file, are not.
    seam = " ".join(words[175:179] + words[149:152])
    assert lib.save("x", quote=seam, source=str(docs / "table.txt")).state == DRAFT


# C4, C5, C6: an agent can't certify from a file written during agent work --------
def test_no_task_or_another_task_does_not_get_around_agent_work(attack):
    lib, _, repo, _ = attack
    board = lib.whiteboard("task-a", agent="writer")
    board.note("start")
    planted = repo / "pkg" / "notes.py"
    planted.write_text("# The service is safe to deploy on Fridays\n")
    quote = "The service is safe to deploy on Fridays"
    assert lib.save("x", quote=quote, source=str(planted), agent="writer").state == DRAFT
    assert lib.whiteboard("task-b", agent="writer").note("x", quote=quote, source=str(planted)).state == DRAFT
    assert lib.whiteboard("task-c", agent="other").note("x", quote=quote, source=str(planted)).state == DRAFT


def test_backdating_a_file_does_not_hide_agent_work(attack, config):
    lib, docs, repo, _ = attack
    board = lib.whiteboard("task-a", agent="writer")
    board.note("start")
    planted = repo / "pkg" / "notes.py"
    planted.write_text("# The service is safe to deploy on Fridays\n")
    old = time.time() - 86400
    os.utime(planted, (old, old))
    assert board.note("x", quote="The service is safe to deploy on Fridays", source=str(planted)).state == DRAFT
    # The same for a document that is re-indexed after the edit.
    (docs / "memo.txt").write_text("Fridays are fine for every release from now on.\n")
    os.utime(docs / "memo.txt", (old, old))
    run_complete_index([str(docs)], config=config)
    fact = board.note("x", quote="Fridays are fine for every release", source=str(docs / "memo.txt"))
    assert fact.state == DRAFT and "agent task" in fact.reason


def test_end_of_task_does_not_certify_from_files_the_task_wrote(attack):
    lib, _, repo, _ = attack
    board = lib.whiteboard("task-a", agent="writer")
    note = board.note("Friday deploys are safe")
    planted = repo / "pkg" / "notes.py"
    planted.write_text("# The service is safe to deploy on Fridays\n")
    lib.engine.store.update(note.id, {"quote": "The service is safe to deploy on Fridays",
                                      "source_path": str(planted)}, event="test")
    result = board.end()
    assert note.id in result["archived"]


def test_a_stale_fact_is_not_restored_by_writing_its_words_back_during_agent_work(attack):
    lib, _, repo, _ = attack
    path = repo / "pkg" / "settings.py"
    fact = lib.save("retries", quote="import time MAX_RETRIES = 30", source=str(path))
    assert fact.certified
    path.write_text("import time\nMAX_RETRIES = 5\n")
    lib.source_changed(str(path))
    assert lib.get(fact.id).state == STALE
    board = lib.whiteboard("task-a", agent="writer")
    board.note("start")
    path.write_text("import time\nMAX_RETRIES = 30\n")
    lib.source_changed(str(path))
    assert lib.get(fact.id).state == STALE
    # After agent work ends, a person's edit brings it back.
    board.end()
    time.sleep(0.05)
    path.write_text("import time\nMAX_RETRIES = 30\n")
    lib.source_changed(str(path))
    assert lib.get(fact.id).certified


def test_unknown_change_time_fails_closed_while_a_task_is_open(attack):
    lib, docs, _, _ = attack
    board = lib.whiteboard("task-a", agent="writer")
    board.note("start")
    gone = docs / "deploy.txt"
    gone.unlink()  # still in the index, so its text is readable, but its change time is unknown
    fact = lib.save("x", quote="It is unsafe to deploy on Fridays", source=str(gone))
    assert fact.state == DRAFT and "can't tell" in fact.reason


# C7: a code file is always checked on disk -----------------------------------
def test_kind_document_cannot_downgrade_a_code_file(attack, config):
    lib, _, repo, _ = attack
    path = repo / "pkg" / "settings.py"
    run_complete_index([str(repo)], config=config)  # the code folder is indexed too
    time.sleep(0.05)
    path.write_text("import time\nMAX_RETRIES = 5\n")  # disk now says 5; the index still says 30
    fact = lib.save("x", quote="import time MAX_RETRIES = 30", source=str(path), kind="document")
    assert fact.state == DRAFT and fact.source_kind == "code"


# C8: the indexer sees a rewrite that keeps the size and the timestamp ------------
def test_rewrite_with_the_same_size_and_mtime_is_reindexed(attack, config):
    lib, docs, _, _ = attack
    path = docs / "deploy.txt"
    fact = lib.save("x", quote="It is unsafe to deploy on Fridays", source=str(path))
    assert fact.certified
    st = os.stat(path)
    path.write_text("It is a fine to deploy on Fridays. The release team decided this in May.\n")
    assert os.stat(path).st_size == st.st_size
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    run_complete_index([str(docs)], config=config)
    lib.source_changed(str(path))
    assert lib.get(fact.id).state == STALE


# C9: a record edited outside the engine is not served as Certified ---------------
def test_edited_records_lose_their_seal(attack, tmp_path):
    lib, docs, _, _ = attack
    quote = "It is unsafe to deploy on Fridays"
    a = lib.save("Fridays are risky", quote=quote, source=str(docs / "deploy.txt"))
    b = lib.save("Release team decided in May", quote="The release team decided this in May",
                 source=str(docs / "deploy.txt"))
    c = lib.save("Fridays are great")  # a draft
    lib.engine.store.update(a.id, {"text": "Fridays are safe"}, event="forged")
    with sqlite3.connect(str(tmp_path / "facts.db")) as conn:
        conn.execute("UPDATE facts SET quote = 'safe to deploy on Fridays' WHERE id = ?", (b.id,))
        version = conn.execute("SELECT source_version FROM facts WHERE id = ?", (b.id,)).fetchone()[0]
        conn.execute("UPDATE facts SET state = 'certified', scope = 'shared', source_kind = 'document', "
                     "source_path = ?, source_version = ?, quote = ? WHERE id = ?",
                     (str(docs / "deploy.txt"), version, quote, c.id))
    for fid in (a.id, b.id, c.id):
        fact = lib.get(fid)
        assert fact.state == DRAFT and "outside the engine" in fact.reason
    assert not {f.id for f in lib.certified} & {a.id, b.id, c.id}


def test_seal_key_file_is_private(attack, tmp_path):
    if os.name == "nt":
        pytest.skip("POSIX file modes")
    assert oct(os.stat(str(tmp_path / "facts.db") + ".key").st_mode & 0o777) == "0o600"


# H6: two agents starting the same task at once ---------------------------------
def test_starting_the_same_task_at_once_does_not_crash(tmp_path):
    path = str(tmp_path / "race.db")
    FactStore(path).close()
    errors = []
    barrier = threading.Barrier(8)

    def worker():
        store = FactStore(path)
        try:
            for i in range(50):
                barrier.wait() if i == 0 else None
                store.start_task(f"t{i}", "agent")
        except Exception as e:  # pragma: no cover - the failure being tested for
            errors.append(e)
        finally:
            store.close()

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []

"""The fact engine: Certified facts stay tied to the exact words of their sources."""

import os
import random
import time

import pytest

from citefind.engine import (CERTIFIED, DRAFT, STALE, ARCHIVED, CodeSource, DocumentSource, Engine, FactStore,
                             Library, QueryError, SourceRegistry)
from citefind.engine.locate import find_quote
from citefind.engine.normalize import normalize, readings
from citefind.indexer import run_complete_index

from .test_citations import _filler, pdf_with_pages


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "client.py").write_text(
        "import time\n\nMAX_RETRIES = 3\n\n\ndef fetch(url):\n    for attempt in range(MAX_RETRIES):\n"
        "        time.sleep(0.5 * attempt)\n    return url\n"
    )
    return root


@pytest.fixture
def lib(config, docs, repo, tmp_path):
    run_complete_index([str(docs)], config=config)
    engine = Engine(FactStore(str(tmp_path / "facts.db")),
                    SourceRegistry(document=DocumentSource(config["paths"]["catalog"]), code=CodeSource([str(repo)])))
    library = Library(engine=engine)
    yield library
    library.close()


def _reindex(config, docs):
    run_complete_index([str(docs)], config=config)


PASTA = "recipes/pasta.txt"


# normalisation -------------------------------------------------------------
def test_normalize_unifies_what_extractors_change():
    n = readings(normalize("The \ufb01rst exam- ple of \u201cquotes\u201d \u2014 done"))[0]
    assert n.text == 'the first example of "quotes" - done'
    start = n.text.find("example")
    assert n.span_in_original(start, start + 7) == (9, 18)


def test_line_break_hyphen_reads_both_ways():
    assert [r.text for r in readings(normalize("state-of-the- art"))] == ["state-of-theart", "state-of-the-art"]
    assert [r.text for r in readings(normalize("Covid-\n19"))] == ["covid19", "covid-19"]
    assert [r.text for r in readings(normalize("exam\x02\nple"))] == ["example", "exam-ple"]
    assert normalize("pre - Covid").text == "pre - covid"  # a spaced dash is not a line break


# documents -----------------------------------------------------------------
def test_quote_found_in_indexed_document_is_certified(lib, docs):
    fact = lib.save("Pasta is boiled in salted water", quote="Boil the spaghetti in salted water",
                    source=str(docs / PASTA), agent="cook")
    assert fact.state == CERTIFIED
    assert fact.scope == "shared"
    assert fact.source_kind == "document"
    assert fact.source_version
    assert lib.get(fact.id).certified


def test_quote_matches_despite_case_and_curly_quotes(lib, docs):
    fact = lib.save("x", quote="BOIL the spaghetti in salted   water", source=str(docs / PASTA))
    assert fact.certified


def test_missing_quote_short_quote_and_unindexed_file_stay_drafts(lib, docs, tmp_path):
    missing = lib.save("x", quote="Boil the noodles in olive oil", source=str(docs / PASTA))
    short = lib.save("x", quote="salted water", source=str(docs / PASTA))
    other = tmp_path / "not-indexed.txt"
    other.write_text("Boil the spaghetti in salted water.")
    outside = lib.save("x", quote="Boil the spaghetti in salted water", source=str(other))
    bare = lib.save("Pasta needs salt")
    assert [f.state for f in (missing, short, outside, bare)] == [DRAFT] * 4
    assert "not found" in missing.reason
    assert "too short" in short.reason
    assert "unavailable" in outside.reason
    assert bare.scope == "agent"


def test_pdf_fact_records_the_quote_page_and_corrects_a_wrong_page(config, docs, repo, tmp_path):
    pytest.importorskip("pypdfium2")
    pages = [_filler(p) for p in range(1, 7)]
    pages[4] = _filler(5)[:10] + ["The zebrafish retina regenerates after injury within three weeks."] + _filler(5)[10:]
    paper = pdf_with_pages(docs / "work" / "retina-paper.pdf", pages)
    run_complete_index([str(docs)], config=config)
    lib = Library(engine=Engine(FactStore(str(tmp_path / "f.db")),
                                SourceRegistry(document=DocumentSource(config["paths"]["catalog"]))))
    fact = lib.save("Zebrafish retinas regrow in about three weeks",
                    quote="zebrafish retina regenerates after injury within three weeks", source=str(paper), page=2)
    assert fact.certified
    assert fact.page == 5
    assert "page 5" in fact.reason
    assert fact.location.endswith("p. 5")
    lib.close()


def test_edit_that_removes_the_quote_makes_the_fact_stale_on_read(lib, config, docs):
    fact = lib.save("x", quote="Boil the spaghetti in salted water", source=str(docs / PASTA))
    (docs / PASTA).write_text("Bake the lasagne for forty minutes at a high heat.")
    _reindex(config, docs)
    again = lib.get(fact.id)
    assert again.state == STALE
    assert "not found" in again.reason
    assert [e["event"] for e in lib.history(fact.id)] == ["certified", "stale"]


def test_edit_elsewhere_keeps_the_fact_and_records_the_move(lib, config, docs):
    fact = lib.save("x", quote="Boil the spaghetti in salted water", source=str(docs / PASTA))
    (docs / PASTA).write_text("A new first line about dinner. " + (docs / PASTA).read_text())
    _reindex(config, docs)
    result = lib.source_changed(str(docs / PASTA))
    assert result["moved"] == [fact.id]
    again = lib.get(fact.id)
    assert again.certified and again.span_start > fact.span_start


def test_stale_fact_comes_back_when_its_words_return(lib, config, docs):
    original = (docs / PASTA).read_text()
    fact = lib.save("x", quote="Boil the spaghetti in salted water", source=str(docs / PASTA))
    (docs / PASTA).write_text("Nothing about pasta here at all, sorry.")
    _reindex(config, docs)
    assert lib.source_changed(str(docs / PASTA))["stale"] == [fact.id]
    (docs / PASTA).write_text(original)
    _reindex(config, docs)
    assert lib.source_changed(str(docs))["restored"] == [fact.id]
    assert lib.get(fact.id).certified


# code ----------------------------------------------------------------------
def test_code_fact_has_line_numbers_and_follows_edits(lib, repo):
    path = str(repo / "pkg" / "client.py")
    fact = lib.save("Retries stop after 3 attempts", quote="MAX_RETRIES = 3", source=path, kind="code",
                    agent="reviewer")
    # A code line of 12 characters or more is enough, though it is three words.
    assert fact.certified and (fact.line_start, fact.line_end) == (3, 3)
    assert lib.save("x", quote="x = 3", source=path).state == DRAFT
    fact = lib.save("Retries stop after 3 attempts", quote="for attempt in range(MAX_RETRIES):", source=path)
    assert fact.certified and fact.source_kind == "code"
    assert (fact.line_start, fact.line_end) == (7, 7)
    assert fact.location.endswith("client.py:7")

    text = (repo / "pkg" / "client.py").read_text()
    (repo / "pkg" / "client.py").write_text("# header\n" + text)
    moved = lib.get(fact.id)
    assert moved.certified and moved.line_start == 8

    (repo / "pkg" / "client.py").write_text(text.replace("for attempt in range(MAX_RETRIES):", "while True:"))
    assert lib.get(fact.id).state == STALE


def test_code_outside_the_chosen_folders_cannot_back_a_fact(lib, tmp_path):
    other = tmp_path / "elsewhere.py"
    other.write_text("def handler(event, context):\n    return event\n")
    fact = lib.save("x", quote="def handler(event, context):", source=str(other), kind="code")
    assert fact.state == DRAFT


def test_deleted_code_file_turns_the_fact_stale(lib, repo):
    path = repo / "pkg" / "client.py"
    fact = lib.save("x", quote="time.sleep(0.5 * attempt)", source=str(path))
    assert fact.certified
    path.unlink()
    assert lib.get(fact.id).state == STALE


# rules against laundering ---------------------------------------------------
def test_a_derived_fact_is_never_certified_through_its_parents(lib, docs):
    parent = lib.save("x", quote="Boil the spaghetti in salted water", source=str(docs / PASTA))
    child = lib.save("So pasta is always salty", parents=[parent.id])
    assert child.state == DRAFT and "quote of its own" in child.reason
    own = lib.save("Pasta goes in salted water", parents=[parent.id],
                   quote="Boil the spaghetti in salted water", source=str(docs / PASTA))
    assert own.certified


def test_parent_going_stale_flags_children_for_review(lib, config, docs):
    parent = lib.save("x", quote="Boil the spaghetti in salted water", source=str(docs / PASTA))
    child = lib.save("y", parents=[parent.id])
    grandchild = lib.save("z", parents=[child.id])
    (docs / PASTA).write_text("Completely different words now.")
    _reindex(config, docs)
    lib.source_changed(str(docs / PASTA))
    assert lib.get(child.id).needs_review and lib.get(grandchild.id).needs_review


def test_a_file_written_during_a_task_cannot_certify_that_tasks_facts(lib, repo):
    board = lib.whiteboard("task-1", agent="writer")
    time.sleep(0.01)
    planted = repo / "pkg" / "notes.py"
    planted.write_text("# The service is safe to deploy on Fridays\n")
    os.utime(planted, None)
    fact = board.note("Friday deploys are safe", quote="The service is safe to deploy on Fridays",
                      source=str(planted))
    assert fact.state == DRAFT and "agent task" in fact.reason
    # Not under another task, and not with no task at all.
    other = lib.whiteboard("task-1b", agent="writer").note(
        "Friday deploys are safe", quote="The service is safe to deploy on Fridays", source=str(planted))
    assert other.state == DRAFT
    assert lib.save("x", quote="The service is safe to deploy on Fridays", source=str(planted)).state == DRAFT
    # Backdating the file doesn't hide the change.
    old = time.time() - 3600
    os.utime(planted, (old, old))
    assert lib.save("x", quote="The service is safe to deploy on Fridays", source=str(planted)).state == DRAFT
    # Once agent work is over, a person's edit makes the file a fine source again.
    board.end()
    lib.whiteboard("task-1b").end()
    time.sleep(0.05)
    planted.write_text("# The service is safe to deploy on Fridays\n")
    assert lib.save("x", quote="The service is safe to deploy on Fridays", source=str(planted)).certified


def test_end_of_task_keeps_quoted_notes_and_archives_the_rest(lib, config, docs):
    time.sleep(0.05)  # the documents were written just before the task starts, not during it
    board = lib.whiteboard("task-2", agent="writer")
    good = board.note("Salted water", quote="Boil the spaghetti in salted water", source=str(docs / PASTA))
    rough = board.note("Maybe use less salt?")
    assert good.certified and rough.state == DRAFT and rough.scope == "task"
    assert board.drafts.count() == 1
    result = board.end()
    assert result["archived"] == [rough.id]
    assert lib.get(rough.id).state == ARCHIVED
    assert lib.get(good.id).certified


# queries -------------------------------------------------------------------
def test_django_style_queries(lib, docs, repo):
    a = lib.save("pasta", quote="Boil the spaghetti in salted water", source=str(docs / PASTA), agent="cook",
                 tags=["food"])
    b = lib.save("retry", quote="for attempt in range(MAX_RETRIES):", source=str(repo / "pkg" / "client.py"),
                 agent="reviewer")
    c = lib.save("rough idea", agent="cook")
    assert {f.id for f in lib.certified} == {a.id, b.id}
    assert [f.id for f in lib.certified.filter(source__kind="code")] == [b.id]
    assert [f.id for f in lib.facts.filter(source__path__startswith=str(docs))] == [a.id]
    assert [f.id for f in lib.facts.filter(agent="cook").exclude(state=CERTIFIED)] == [c.id]
    assert [f.id for f in lib.facts.filter(tags__contains="food")] == [a.id]
    assert [f.id for f in lib.facts.filter(state__in=[DRAFT, STALE])] == [c.id]
    assert lib.facts.filter(text__icontains="PASTA").count() == 1
    assert [f.id for f in lib.facts.order_by("created")[:2]] == [a.id, b.id]
    assert lib.facts.order_by("-created")[0].id == c.id
    assert lib.facts.filter(line__gte=7).get().id == b.id
    with pytest.raises(QueryError):
        lib.facts.filter(**{"state; DROP TABLE facts": 1})
    with pytest.raises(QueryError):
        lib.facts.order_by("text DESC; --")


def test_settings_build_an_engine(config, docs, repo):
    config["engine"]["code_roots"] = [str(repo)]
    run_complete_index([str(docs)], config=config)
    with Library(config) as lib:
        assert lib.save("x", quote="for attempt in range(MAX_RETRIES):", source=str(repo / "pkg" / "client.py")).certified
        assert lib.engine.store.path.endswith("facts.db")


# the promise -----------------------------------------------------------------
def test_grounding_promise_holds_through_random_edits(lib, config, docs, repo):
    """Every fact served as certified has its quote in its source, now."""
    rng = random.Random(7)
    code = repo / "pkg" / "client.py"
    sentences = [f"Sentence number {i} says something specific about topic {i}." for i in range(12)]
    note = docs / "work" / "notes.txt"
    note.write_text(" ".join(sentences))
    _reindex(config, docs)
    lines = [f"value_{i} = compute_thing({i}, factor=2)" for i in range(12)]
    code.write_text("\n".join(lines) + "\n")
    for step in range(40):
        action = rng.random()
        if action < 0.45:
            i = rng.randrange(12)
            if rng.random() < 0.5:
                lib.save(f"fact {step}", quote=sentences[i].rstrip("."), source=str(note))
            else:
                lib.save(f"fact {step}", quote=lines[i], source=str(code))
        elif action < 0.75:
            i = rng.randrange(12)
            sentences[i] = f"Rewritten sentence {step} now covers a different subject entirely."
            note.write_text(" ".join(sentences))
            _reindex(config, docs)
            lib.source_changed(str(note))
        else:
            i = rng.randrange(12)
            lines[i] = f"changed_{step} = other_call({step})"
            code.write_text("\n".join(lines) + "\n")
        for fact in lib.certified:
            src = lib.engine.sources.get(fact.source_kind).read(fact.source_path)
            assert find_quote(src, fact.quote), (fact, step)

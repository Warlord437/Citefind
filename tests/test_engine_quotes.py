"""True quotes a person would copy are accepted, and query results say what they are.

These follow the high and medium findings of docs/QA-REPORT.md (H1 to H3,
H6, M1 to M7, M10, M21). Each test names the finding it covers.
"""

import os
import time

import pytest

from citefind.engine import (CERTIFIED, DRAFT, STALE, CodeSource, DocumentSource, Engine, EngineError, FactStore,
                             Library, QueryError, SourceRegistry)
from citefind.indexer import run_complete_index

from .test_citations import _filler, pdf_with_pages


@pytest.fixture
def setup(config, tmp_path):
    docs = tmp_path / "papers"
    docs.mkdir()
    (docs / "notes.txt").write_text(
        "We compare against state-of-the-\nart methods. The Covid-\n19 wave ended in May. "
        "This gives a new exam-\nple of regeneration in adult zebrafish.\n")
    (docs / "cjk.txt").write_text("東京は日本の首都です。人口は非常に多い。\n")
    (docs / "readme.md").write_text("The cache is **never** shared between users.\n")
    (docs / "actor.txt").write_text('She became known for playing Kim Bauer in the series "24" and '
                                    "Darcie in \u201cOld School\u201d before the \u2018House of Wax\u2019 remake.\n")
    pdf_with_pages(docs / "paper.pdf", [
        _filler(1) + ["This provides a new exam-", "ple of regeneration in adult vertebrates."],
        _filler(2),
    ])
    (docs / "papers2").mkdir()
    (docs / "papers2" / "other.txt").write_text("Rats were kept in standard cages for six weeks.\n")
    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    (repo / "pkg" / "client.py").write_text("import time\n\nMAX_RETRIES = 3\n\nclass Client:\n    pass\n"
                                            'GREETING = "hello there friend"\n')
    (repo / "pkg" / "mac.py").write_bytes(b"a = 1\rb = 2\rc = 3\rdef go():\r    return a\r")
    (repo / "pkg" / "legacy.py").write_bytes("# Caf\u00e9 cr\u00e8me br\u00fbl\u00e9e recipe here\n".encode("cp1252"))
    (repo / ".git").mkdir()
    (repo / ".git" / "COMMIT_EDITMSG").write_text("Fix the retry loop so it stops after three tries\n")
    (repo / "build").mkdir()
    (repo / "build" / "gen.py").write_text("TIMEOUT_SECONDS = 999  # generated\n")
    (repo / "out").mkdir()
    (repo / "out" / "x.py").write_text("SECRET_FLAG = True  # ignored by .gitignore\n")
    (repo / ".gitignore").write_text("out/\n*.log\n")
    (repo / "pkg" / "blob.bin").write_bytes(b"\x00\x01 retries stop after three tries \x00")
    run_complete_index([str(docs)], config=config)
    time.sleep(0.05)
    engine = Engine(FactStore(str(tmp_path / "facts.db")),
                    SourceRegistry(document=DocumentSource(config["paths"]["catalog"]),
                                   code=CodeSource([str(repo)])))
    lib = Library(engine=engine)
    yield lib, docs, repo
    lib.close()


# H1: quote length rules ---------------------------------------------------------
def test_one_code_line_is_enough_but_a_trivial_one_is_not(setup):
    lib, _, repo = setup
    path = str(repo / "pkg" / "client.py")
    assert lib.save("Retries stop after 3", quote="MAX_RETRIES = 3", source=path).certified
    assert lib.save("x", quote="x = 3", source=path).state == DRAFT


def test_cjk_quotes_count_characters(setup):
    lib, docs, _ = setup
    assert lib.save("Tokyo is the capital", quote="東京は日本の首都です", source=str(docs / "cjk.txt")).certified


def test_common_words_and_dotted_tokens_prove_nothing(setup, tmp_path):
    lib, docs, _ = setup
    (docs / "ip.txt").write_text("The gateway answers at 1.2.3.4 and one of the best of them is here.\n")
    weak = lib.save("The moon is made of cheese", quote="one of the best", source=str(docs / "ip.txt"))
    assert weak.state == DRAFT and "common words" in weak.reason
    dotted = lib.save("x", quote="1.2.3.4", source=str(docs / "ip.txt"))
    assert dotted.state == DRAFT and "too short" in dotted.reason


# H2: hyphens at line breaks -----------------------------------------------------------
@pytest.mark.parametrize("quote", [
    "We compare against state-of-the-art methods",
    "The Covid-19 wave ended in May",
    "This gives a new example of regeneration",
    "This gives a new exam-\nple of regeneration",
])
def test_line_break_hyphens_match_both_readings(setup, quote):
    lib, docs, _ = setup
    assert lib.save("x", quote=quote, source=str(docs / "notes.txt")).certified


def test_pdf_soft_hyphen_at_a_line_end(setup):
    lib, docs, _ = setup
    fact = lib.save("x", quote="This provides a new example of regeneration in adult vertebrates",
                    source=str(docs / "paper.pdf"))
    assert fact.certified and fact.page == 1


def test_quote_wrapped_in_quotation_marks_and_markdown_emphasis(setup):
    lib, docs, _ = setup
    assert lib.save("x", quote='"The cache is never shared between users"', source=str(docs / "readme.md")).certified
    assert lib.save("x", quote="\u201cThe cache is never shared\u201d", source=str(docs / "readme.md")).certified


# M4, M5: code is matched as written ----------------------------------------------------
def test_code_matching_keeps_case(setup):
    lib, _, repo = setup
    path = str(repo / "pkg" / "client.py")
    assert lib.save("x", quote="class client: pass", source=path).state == DRAFT
    assert lib.save("x", quote="class Client: pass", source=path).certified


def test_legacy_encoding_and_old_mac_line_endings(setup):
    lib, _, repo = setup
    legacy = lib.save("x", quote="Caf\u00e9 cr\u00e8me br\u00fbl\u00e9e recipe", source=str(repo / "pkg" / "legacy.py"))
    assert legacy.certified
    mac = lib.save("x", quote="def go(): return a", source=str(repo / "pkg" / "mac.py"))
    assert mac.certified and (mac.line_start, mac.line_end) == (4, 5)


# M3: what counts as a code source ---------------------------------------------------------
@pytest.mark.parametrize("rel, quote", [
    (".git/COMMIT_EDITMSG", "Fix the retry loop so it stops after three tries"),
    ("build/gen.py", "TIMEOUT_SECONDS = 999"),
    ("out/x.py", "SECRET_FLAG = True"),
    ("pkg/blob.bin", "retries stop after three tries"),
])
def test_version_control_build_ignored_and_binary_files_back_nothing(setup, rel, quote):
    lib, _, repo = setup
    assert lib.save("x", quote=quote, source=str(repo / rel)).state == DRAFT


# M1: paths are stored in one form ----------------------------------------------------------
def test_relative_and_dotted_paths_are_stored_absolute(setup, monkeypatch):
    lib, _, repo = setup
    monkeypatch.chdir(repo)
    fact = lib.save("x", quote="MAX_RETRIES = 3", source="pkg/../pkg//client.py")
    assert fact.certified and fact.source_path == str(repo / "pkg" / "client.py")
    monkeypatch.chdir("/")
    assert lib.get(fact.id).certified
    (repo / "pkg" / "client.py").write_text("MAX_RETRIES = 9\n")
    assert fact.id in lib.source_changed(str(repo / "pkg" / ".." / "pkg" / "client.py"))["stale"]


# H3, M10: queries say what they return ----------------------------------------------------------
def test_unchecked_rows_are_not_served_as_certified(setup):
    lib, _, repo = setup
    path = repo / "pkg" / "client.py"
    fact = lib.save("x", quote="MAX_RETRIES = 3", source=str(path))
    path.write_text("MAX_RETRIES = 9\n")
    raw = lib.certified.checked(False).first()
    assert raw.id == fact.id and not raw.certified and not raw.verified
    assert lib.certified.count() == 0
    assert lib.get(fact.id).state == STALE


def test_slicing_rules(setup):
    lib, _, _ = setup
    ids = [lib.save(f"note {i}").id for i in range(6)]
    newest = list(reversed(ids))
    assert [f.id for f in lib.facts[2:5][1:10]] == newest[3:5]
    assert lib.facts[:2].count() == 2
    with pytest.raises(QueryError):
        lib.facts[-1]
    with pytest.raises(QueryError):
        lib.facts[-2:]
    with pytest.raises(IndexError):
        lib.facts[:2][2]


def test_filters_validate_their_values(setup):
    lib, _, _ = setup
    for bad in ({"state": "Certified"}, {"state": "certifed"}, {"state__in": "draft"}, {"tags": ["a"]},
                {"agent__in": [["x"]]}):
        with pytest.raises(QueryError):
            lib.facts.filter(**bad).count()
    assert lib.facts.filter(id__in=[f"f_{i}" for i in range(100_000)]).count() == 0


def test_path_under_does_not_match_a_sibling_folder(setup):
    lib, docs, _ = setup
    a = lib.save("x", quote="We compare against state-of-the-art methods", source=str(docs / "notes.txt"))
    b = lib.save("x", quote="Rats were kept in standard cages", source=str(docs / "papers2" / "other.txt"))
    under = {f.id for f in lib.facts.filter(source__path__under=str(docs))}
    assert under == {a.id, b.id}
    assert {f.id for f in lib.facts.filter(source__path__under=str(docs / "papers2"))} == {b.id}
    assert lib.facts.filter(source__path__under=str(docs) + "2").count() == 0
    assert lib.facts.filter(text__endswith="").count() == lib.facts.filter(text__startswith="").count()


# M7, H6: whiteboards --------------------------------------------------------------------------
def test_task_drafts_stay_on_their_whiteboard(setup):
    lib, _, _ = setup
    board = lib.whiteboard("secret-task", agent="a")
    rough = board.note("half an idea")
    assert rough.id not in {f.id for f in lib.facts} and rough.id not in {f.id for f in lib.drafts}
    assert rough.id in {f.id for f in board.drafts} and rough.id in {f.id for f in lib.all}
    board.end()
    with pytest.raises(EngineError):
        board.note("too late")


# M21: clear reasons ---------------------------------------------------------------------------
def test_a_file_with_no_text_says_so(setup, config):
    lib, docs, _ = setup
    pdf_with_pages(docs / "scan.pdf", [[]])
    run_complete_index([str(docs)], config=config)
    fact = lib.save("x", quote="regeneration results in zebrafish hearts", source=str(docs / "scan.pdf"))
    assert fact.state == DRAFT and "no text could be read" in fact.reason


def test_docx_tables_are_indexed(setup, config):
    docx = pytest.importorskip("docx")
    lib, docs, _ = setup
    d = docx.Document()
    d.add_paragraph("Results by group are below.")
    table = d.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Group"
    table.cell(0, 1).text = "Mean response time"
    table.cell(1, 0).text = "Control"
    table.cell(1, 1).text = "412 milliseconds on average"
    d.save(str(docs / "results.docx"))
    run_complete_index([str(docs)], config=config)
    time.sleep(0.05)
    fact = lib.save("x", quote="Control 412 milliseconds on average", source=str(docs / "results.docx"))
    assert fact.certified
    assert CERTIFIED == fact.state



# Quotes cut from a long passage by cite_sources end in "..." -------------------------
def test_ellipsis_at_the_ends_of_a_quote_is_not_text(setup, config):
    from citefind.engine.locate import clean_quote
    from citefind.snippets import best_quote

    lib, docs, _ = setup
    path = docs / "table.txt"
    filler = " ".join(f"sample {i} measured" for i in range(60))
    words = f"{filler} zebrafish retina regenerates after injury {filler}"  # no full stops: one long passage
    path.write_text(words + "\n")
    old = time.time() - 3600
    os.utime(path, (old, old))
    run_complete_index([str(docs)], config=config)
    quote = best_quote(words, "zebrafish retina", max_chars=120)
    assert quote.startswith("...") and quote.endswith("...")
    assert lib.save("x", quote=quote, source=str(path)).certified
    assert lib.save("x", quote="\u2026 zebrafish retina regenerates after injury \u2026", source=str(path)).certified
    # Words left out in the middle are not in the file as written.
    assert not lib.save("x", quote="zebrafish retina ... after injury", source=str(path)).certified
    # In code, "..." is text (Python's Ellipsis).
    assert clean_quote("code", "def handler(event): ...").text.endswith("...")


# Quote marks: agents that write JSON swap " for ' --------------------------------------
@pytest.mark.parametrize("quote", [
    "known for playing Kim Bauer in the series '24'",
    'known for playing Kim Bauer in the series "24"',
    "known for playing Kim Bauer in the series \u201c24\u201d",
    "Darcie in 'Old School' before the 'House of Wax' remake",
    'Darcie in "Old School" before the "House of Wax" remake',
])
def test_single_and_double_quote_marks_match_each_other_in_documents(setup, quote):
    lib, docs, _ = setup
    fact = lib.save("x", quote=quote, source=str(docs / "actor.txt"))
    assert fact.certified, fact.reason


def test_a_folded_quote_is_reported_at_its_real_place(setup):
    lib, docs, _ = setup
    path = docs / "actor.txt"
    fact = lib.save("x", quote="in the series '24' and Darcie", source=str(path))
    assert fact.certified
    assert path.read_text()[fact.span_start:fact.span_end] == 'in the series "24" and Darcie'


def test_code_keeps_single_and_double_quotes_apart(setup):
    lib, _, repo = setup
    path = str(repo / "pkg" / "client.py")
    assert lib.save("x", quote='GREETING = "hello there friend"', source=path).certified
    fact = lib.save("x", quote="GREETING = 'hello there friend'", source=path)
    assert fact.state == DRAFT and "not found" in fact.reason

"""2.4: Citefind finds the proof. Sources by name, picked sentences, the support check and verdicts."""

import time

import pytest

from citefind.engine import ARCHIVED, CERTIFIED, DRAFT, CodeSource, DocumentSource, Engine, FactStore, Library, SourceRegistry
from citefind.engine.claimcheck import differences
from citefind.indexer import run_complete_index

DIARY = ("Notes from the trip. It rained on Monday. Every day she drinks morning tea before work. "
         "The office opens at nine. A taxi waits outside. The train leaves at ten.\n")
CARNE = ("Evil Con Carne is an American animated television series created by Maxwell Atoms. "
         "It first aired on Cartoon Network in 2001.\n")


class Judge:
    """Stand-in NLI model: a swapped word contradicts; ``weak`` claims are neither supported nor contradicted."""

    model_name = "stand-in"
    threshold = 0.5

    def __init__(self, weak=()):
        self.weak = set(weak)
        self.calls = []

    def scores(self, pairs):
        out = []
        for premise, claim in pairs:
            self.calls.append((premise, claim))
            if claim in self.weak:
                out.append((0.2, 0.1))
            elif any(d["source"] for d in differences(claim, premise)["differences"]):
                out.append((0.0, 0.99))
            else:
                out.append((0.9, 0.01))
        return out


@pytest.fixture
def setup(config, tmp_path):
    docs = tmp_path / "docs"
    (docs / "a").mkdir(parents=True)
    (docs / "b").mkdir()
    (docs / "diary.txt").write_text(DIARY)
    (docs / "Evil Con Carne.txt").write_text(CARNE)
    (docs / "a" / "notes.txt").write_text("The budget review is on Friday morning.\n")
    (docs / "b" / "notes.txt").write_text("The hiring plan is due in March next year.\n")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "client.py").write_text("import time\n\nMAX_RETRIES = 3\n")
    run_complete_index([str(docs)], config=config)
    time.sleep(0.05)
    made = []

    def make(judge=None):
        engine = Engine(FactStore(str(tmp_path / "facts.db")),
                        SourceRegistry(document=DocumentSource(config["paths"]["catalog"]),
                                       code=CodeSource([str(repo)])),
                        claim_judge=judge)
        lib = Library(engine=engine)
        made.append(lib)
        return lib

    yield make, docs, repo, config
    for lib in made:
        lib.close()


# Sources by name --------------------------------------------------------------------
@pytest.mark.parametrize("name", ["Title: Evil Con Carne", "Evil Con Carne", "evil con carne.txt",
                                  "Evil Con Carn"])
def test_a_source_can_be_named_by_its_title_or_file_name(setup, name):
    make, docs, _, _ = setup
    fact = make().save("It first aired on Cartoon Network in 2001", quote="It first aired on Cartoon Network in 2001",
                       source=name)
    assert fact.certified and fact.source_path == str(docs / "Evil Con Carne.txt")
    assert fact.to_dict()["source_given"] == name


def test_a_name_two_files_share_is_not_guessed(setup):
    make, docs, _, _ = setup
    fact = make().save("The budget review is on Friday", quote="The budget review is on Friday morning",
                       source="notes.txt")
    assert fact.state == DRAFT and fact.verdict == "source_not_found"
    assert "2 trusted sources" in fact.reason
    assert sorted(fact.to_dict()["candidates"]) == [str(docs / "a" / "notes.txt"), str(docs / "b" / "notes.txt")]


def test_an_unknown_name_is_source_not_found(setup):
    make, _, _, _ = setup
    out = make().engine.check("It first aired in 2001 on television", "Title: The Simpsons", claim="It aired in 2001")
    assert out["verdict"] == "source_not_found" and not out["found"] and out["evidence"] == []


def test_a_relative_path_under_a_code_folder_resolves(setup):
    make, _, repo, _ = setup
    fact = make().save("Retries are capped at three", quote="MAX_RETRIES = 3", source="client.py")
    assert fact.certified and fact.source_path == str(repo / "client.py")


# Picked sentences and the support check --------------------------------------------
def test_no_quote_citefind_picks_the_sentence_and_checks_it(setup):
    make, docs, _, _ = setup
    judge = Judge()
    fact = make(judge).save("Every day she drinks morning tea before work", source="diary")
    assert fact.certified and fact.verdict == CERTIFIED and fact.quote_by == "citefind"
    assert fact.quote == "Every day she drinks morning tea before work."
    assert fact.quote_given is None and judge.calls


def test_a_picked_sentence_that_contradicts_the_claim_is_shown_as_the_evidence(setup):
    make, docs, _, _ = setup
    fact = make(Judge()).save("Every day she drinks evening coffee before work",
                              quote="she always drinks evening coffee before work", source=str(docs / "diary.txt"))
    assert fact.state == DRAFT and fact.verdict == "contradicted"
    assert fact.evidence[0]["quote"] == "Every day she drinks morning tea before work."
    assert {"claim": "evening coffee", "source": "morning tea"} in fact.differences


def test_a_picked_sentence_must_support_the_claim(setup):
    make, docs, _, _ = setup
    claim = "Every day before work she drinks morning tea"
    fact = make(Judge(weak={claim})).save(claim, source=str(docs / "diary.txt"))
    assert fact.state == DRAFT and fact.verdict == "not_enough_proof"
    assert "doesn't clearly support" in fact.reason


def test_the_agents_own_quote_only_needs_no_contradiction(setup):
    make, docs, _, _ = setup
    claim = "Every day before work she drinks morning tea"
    fact = make(Judge(weak={claim})).save(claim, quote="Every day she drinks morning tea before work",
                                          source=str(docs / "diary.txt"))
    assert fact.certified and fact.quote_by == "agent"


def test_without_the_claim_check_citefind_picks_nothing(setup):
    make, docs, _, _ = setup
    fact = make().save("Every day she drinks morning tea before work", source=str(docs / "diary.txt"))
    assert fact.state == DRAFT and fact.verdict == "not_enough_proof" and "claim check on" in fact.reason
    missed = make().save("She drinks tea", quote="she always drinks morning tea at work", source=str(docs / "diary.txt"))
    assert missed.reason == "quote not found in the source" and missed.quote_by is None


def test_code_is_never_picked(setup):
    make, _, repo, _ = setup
    fact = make(Judge()).save("The client retries at most three times", quote="MAX_RETRIES = 5",
                              source=str(repo / "client.py"))
    assert fact.state == DRAFT and fact.reason == "quote not found in the source"


def test_a_picked_fact_survives_a_reread_and_a_change_elsewhere_in_the_file(setup):
    make, docs, _, config = setup
    lib = make(Judge())
    fact = lib.save("Every day she drinks morning tea before work", source=str(docs / "diary.txt"))
    assert lib.get(fact.id).certified
    (docs / "diary.txt").write_text("A new first line. " + DIARY)
    time.sleep(0.05)
    run_complete_index([str(docs)], config=config)
    assert lib.source_changed(str(docs / "diary.txt"))["moved"] == [fact.id]
    again = lib.get(fact.id)
    assert again.certified and again.quote_by == "citefind"


def test_check_reports_verdict_and_evidence(setup):
    make, docs, _, _ = setup
    out = make(Judge()).engine.check(source="Title: Evil Con Carne",
                                     claim="Evil Con Carne first aired on Cartoon Network in 2001")
    assert out["verdict"] == "certified" and out["found"] and out["quote_by"] == "citefind"
    assert out["evidence"][0]["quote"] == "It first aired on Cartoon Network in 2001."
    assert out["source_given"] == "Title: Evil Con Carne"


# Files under code roots, as agents and the benchmark register them -------------------
@pytest.fixture
def code_only(tmp_path):
    folder = tmp_path / "trusted"
    folder.mkdir()
    (folder / "Evil_Con_Carne.txt").write_text(CARNE)
    (folder / "2016_17_NHL_season.txt").write_text(
        "The 2016\u201317 NHL season was the 100th season of operation of the National Hockey League.\n")
    engine = Engine(FactStore(str(tmp_path / "facts.db")), SourceRegistry(code=CodeSource([str(folder)])),
                    claim_judge=Judge())
    lib = Library(engine=engine)
    yield lib, folder
    lib.close()


@pytest.mark.parametrize("name", ["Title: Evil Con Carne", "Evil Con Carne", "evil_con_carne"])
def test_a_title_finds_a_file_under_a_code_root(code_only, name):
    lib, folder = code_only
    fact = lib.save("It first aired on Cartoon Network in 2001", quote="It first aired on Cartoon Network in 2001",
                    source=name)
    assert fact.certified and fact.source_path == str(folder / "Evil_Con_Carne.txt"), fact.reason


def test_punctuation_in_a_title_matches_the_file_name(code_only):
    lib, folder = code_only
    out = lib.engine.check(source="2016\u201317 NHL season", claim="The 2016\u201317 NHL season was the 100th season")
    assert out["source_path"] == str(folder / "2016_17_NHL_season.txt")


def test_a_file_added_after_the_listing_is_found(code_only, monkeypatch):
    import citefind.engine.sources as sources

    lib, folder = code_only
    assert lib.engine.check(source="Evil Con Carne", claim="x")["source_path"]  # lists the folder
    (folder / "Harbor_history.txt").write_text("The harbor bridge opened to traffic in 1932.\n")
    monkeypatch.setattr(sources, "RELIST_AFTER", 0.0)
    out = lib.engine.check(source="Harbor history", claim="The harbor bridge opened in 1932.")
    assert out["source_path"] == str(folder / "Harbor_history.txt")


def test_saves_with_a_path_never_list_the_folder(code_only, monkeypatch):
    lib, folder = code_only
    code = lib.engine.sources.get("code")
    monkeypatch.setattr(code, "names", lambda fresh=False: pytest.fail("listed the folder"))
    fact = lib.save("It first aired on Cartoon Network in 2001", quote="It first aired on Cartoon Network in 2001",
                    source=str(folder / "Evil_Con_Carne.txt"))
    assert fact.certified


def test_a_picked_sentence_that_doesnt_support_the_claim_stays_out_when_the_task_ends(setup):
    """2.4.1: the end of a task checks a picked sentence for support again, so it can't turn certified."""
    make, docs, _, _ = setup
    claim = "Every day before work she drinks morning tea"
    lib = make(Judge(weak={claim}))
    board = lib.whiteboard("t-end", agent="writer")
    note = board.note(claim, source=str(docs / "diary.txt"))
    assert note.state == DRAFT and note.verdict == "not_enough_proof" and note.quote_by == "citefind"
    result = board.end()
    assert note.id in result["archived"] and note.id not in result["certified"]
    assert lib.get(note.id).state == ARCHIVED
    assert lib.certified.count() == 0


def test_the_agents_own_quote_still_certifies_when_the_task_ends(setup):
    make, docs, _, _ = setup
    claim = "Every day before work she drinks morning tea"
    lib = make(Judge(weak={claim}))
    board = lib.whiteboard("t-end", agent="writer")
    note = board.note(claim, quote="Every day she drinks morning tea before work", source=str(docs / "diary.txt"))
    assert note.certified  # the agent's own quote only needs no contradiction, at the end too

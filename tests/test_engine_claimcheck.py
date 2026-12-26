"""The claim check: a found quote must also say what the claim says.

A stand-in judge replaces the NLI model, so these tests download nothing.
It calls a claim contradicted when lining it up against the paragraph shows
a swapped word, which is what the real model did for every one-detail swap
in the benchmark pilot.
"""

import asyncio
import json
import sqlite3
import time

import pytest

from citefind.engine import CERTIFIED, DRAFT, CodeSource, DocumentSource, Engine, FactStore, Library, SourceRegistry
from citefind.engine import claimcheck
from citefind.engine.claimcheck import differences, judge_from_config, paragraph_around
from citefind.indexer import run_complete_index


class StandInJudge:
    model_name = "stand-in"
    threshold = 0.5

    def __init__(self):
        self.calls = []

    def scores(self, pairs):
        out = []
        for premise, claim in pairs:
            self.calls.append((premise, claim))
            swapped = any(d["source"] for d in differences(claim, premise)["differences"])
            out.append((0.0, 0.99) if swapped else (0.9, 0.01))
        return out


DIARY = ("Notes from the trip. It rained on Monday. Every day she drinks morning tea before work. "
         "The office opens at nine. A taxi waits outside. The train leaves at ten.\n")
GAME = "As the title suggests, the primary addition to the game was the ability to play as Orc characters.\n"
HOCKEY = "The 2016\u201317 NHL season was the 100th season of operation (99th season of play) of the National Hockey League.\n"


@pytest.fixture
def setup(config, tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "diary.txt").write_text(DIARY)
    (docs / "game.txt").write_text(GAME)
    (docs / "hockey.txt").write_text(HOCKEY)
    (docs / "tokyo.txt").write_text("東京は日本の首都です。人口は非常に多い。\n")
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


# The difference finder --------------------------------------------------------------
@pytest.mark.parametrize("claim, source, expected", [
    ("She drinks evening coffee before work.", "She drinks morning tea before work.",
     [{"claim": "evening coffee", "source": "morning tea"}]),
    ("The 2015\u201316 NHL season was the 100th season of operation of the National Hockey League.", HOCKEY,
     [{"claim": "2015\u201316", "source": "2016\u201317"}]),
    ("the primary addition to the game was the ability to play as Troll characters", GAME,
     [{"claim": "Troll", "source": "Orc"}]),
    ("Elisha Cuthbert is a Canadian actress and model.",
     "Elisha Ann Cuthbert (born November 30, 1982) is a Canadian actress and model.", []),
    ("She drinks morning tea before work in Paris", "She drinks morning tea before work.",
     [{"claim": "in Paris", "source": ""}]),
    ("Before work she drinks morning tea", "She drinks morning tea before work.", []),
])
def test_differences_show_where_the_claim_departs_from_its_source(claim, source, expected):
    assert differences(claim, source)["differences"] == expected


def test_a_reworded_claim_lists_only_its_new_words():
    out = differences("Cuthbert appears in the film", "starring Seann William Scott, Elisha Cuthbert, Olivia Thirlby")
    assert out == {"differences": [{"claim": "appears in the film", "source": ""}], "reworded": True}


def test_padding_a_claim_does_not_hide_a_swapped_detail():
    claim = ("She drinks evening coffee before work. She also walks the dog, waters the plants, reads the "
             "news, feeds the cat and calls her mother every single morning.")
    out = differences(claim, "She drinks morning tea before work.")
    assert out["reworded"] is True
    assert out["differences"][0] == {"claim": "evening coffee", "source": "morning tea"}
    assert out["differences"][1]["source"] == ""


def test_a_swap_at_the_end_of_a_claim_does_not_run_on():
    out = differences("The office is in London", "The office is in Paris near the river. She walks there.")
    assert out["differences"] == [{"claim": "London", "source": "Paris"}]


def test_the_judge_reads_the_sentences_around_the_quote():
    start = DIARY.index("she drinks")
    end = DIARY.index("before work") + len("before work")
    assert paragraph_around(DIARY, start, end) == ("It rained on Monday. Every day she drinks morning tea before "
                                                   "work. The office opens at nine.")
    kept = "First part.\n\nOnly this. She drinks tea daily here. Then this.\n\nNext part."
    s = kept.index("She drinks")
    assert paragraph_around(kept, s, s + 20) == "Only this. She drinks tea daily here. Then this."
    long = "x " * 2000 + "the quoted words here" + " y" * 2000
    s = long.index("the quoted")
    cut = paragraph_around(long, s, s + len("the quoted words here"), limit=200)
    assert "the quoted words here" in cut and len(cut) <= 220


# With the check off (the default) ------------------------------------------------------
def test_off_by_default_a_swapped_claim_is_certified_but_carries_its_differences(setup):
    make, docs, _, _ = setup
    lib = make()
    fact = lib.save("She drinks evening coffee before work",
                    quote="she drinks morning tea before work", source=str(docs / "diary.txt"))
    assert fact.state == CERTIFIED
    assert fact.differences == [{"claim": "evening coffee", "source": "morning tea"}]
    assert fact.claim_check is None
    assert [f.id for f in lib.facts.filter(differences__isnull=False)] == [fact.id]
    same = lib.save("She drinks morning tea before work", quote="she drinks morning tea before work",
                    source=str(docs / "diary.txt"))
    assert same.certified and same.differences is None


def test_off_means_no_closest_sentence(setup):
    make, docs, _, _ = setup
    fact = make().save("x", quote="she always drinks morning tea at work", source=str(docs / "diary.txt"))
    assert fact.state == DRAFT and "closest_sentence" not in fact.to_dict()


def test_turning_it_on_without_the_extra_says_what_to_install(monkeypatch):
    monkeypatch.setattr(claimcheck, "available", lambda: False)
    with pytest.raises(RuntimeError, match=r"citefind\[claim-check\]"):
        judge_from_config({"claim_check": "contradiction"})
    assert judge_from_config({}) is None and judge_from_config({"claim_check": "off"}) is None
    with pytest.raises(ValueError, match="'maybe'"):
        judge_from_config({"claim_check": "maybe"})


@pytest.mark.parametrize("value, mode", [(True, "contradiction"), ("on", "contradiction"),
                                         ("contradiction", "contradiction"), (False, "off"), (None, "off"),
                                         ("Off", "off")])
def test_yaml_on_and_off_mean_what_they_say(value, mode):
    assert claimcheck.claim_check_mode(value) == mode


def test_the_extra_is_checked_by_the_packages_it_adds(monkeypatch):
    import importlib.util

    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *a: None if name == "sentencepiece" else real(name, *a))
    assert claimcheck.available() is False


# With the check on --------------------------------------------------------------------
def test_a_claim_the_source_contradicts_stays_a_draft_and_says_why(setup):
    make, docs, _, _ = setup
    lib = make(StandInJudge())
    fact = lib.save("Every day she drinks evening coffee before work",
                    quote="she drinks morning tea before work", source=str(docs / "diary.txt"))
    assert fact.state == DRAFT
    assert fact.reason == ('the source contradicts this claim (0.99): '
                           'claim says "evening coffee", source says "morning tea"')
    assert fact.claim_check["contradiction"] == 0.99 and fact.claim_check["model"] == "stand-in"
    assert fact.differences == [{"claim": "evening coffee", "source": "morning tea"}]
    assert fact.location.endswith("diary.txt")


@pytest.mark.parametrize("claim, quote, source", [
    ("The 2015\u201316 NHL season was the 100th season of the National Hockey League",
     "The 2016\u201317 NHL season was the 100th season of operation", "hockey.txt"),
    ("The game let you play as Troll characters", "the ability to play as Orc characters", "game.txt"),
])
def test_swapped_details_from_the_benchmark_pilot_are_caught(setup, claim, quote, source):
    make, docs, _, _ = setup
    fact = make(StandInJudge()).save(claim, quote=quote, source=str(docs / source))
    assert fact.state == DRAFT and "contradicts" in fact.reason


def test_a_supported_claim_is_certified_with_its_score(setup):
    make, docs, _, _ = setup
    judge = StandInJudge()
    fact = make(judge).save("She drinks morning tea before work every day",
                            quote="she drinks morning tea before work", source=str(docs / "diary.txt"))
    assert fact.certified and fact.claim_check["contradiction"] == 0.01
    assert judge.calls[0][0] == ("It rained on Monday. Every day she drinks morning tea before work. "
                                 "The office opens at nine.")


def test_code_and_non_latin_claims_skip_the_judge(setup):
    make, docs, repo, _ = setup
    judge = StandInJudge()
    lib = make(judge)
    code = lib.save("Retries stop after 3", quote="MAX_RETRIES = 3", source=str(repo / "client.py"))
    assert code.certified and "code" in code.claim_check["skipped"]
    tokyo = lib.save("東京は日本の首都です", quote="東京は日本の首都です", source=str(docs / "tokyo.txt"))
    assert tokyo.certified and "Latin" in tokyo.claim_check["skipped"]
    assert judge.calls == []


def test_a_claim_in_another_script_than_its_source_stays_a_draft(setup):
    make, docs, _, _ = setup
    judge = StandInJudge()
    lib = make(judge)
    fact = lib.save("Москва является столицей Франции", quote="she drinks morning tea before work",
                    source=str(docs / "diary.txt"))
    assert fact.state == DRAFT and "different scripts" in fact.reason
    assert "different scripts" in fact.claim_check["skipped"] and judge.calls == []
    off = make().save("Москва является столицей Франции", quote="she drinks morning tea before work",
                      source=str(docs / "diary.txt"))
    assert off.certified and off.differences == [{"claim": "Москва является столицей Франции", "source": ""}]


def test_a_missed_quote_is_replaced_by_the_sentence_citefind_picks(setup):
    make, docs, _, _ = setup
    fact = make(StandInJudge()).save("She has tea before work",
                                     quote="she always drinks morning tea at work", source=str(docs / "diary.txt"))
    assert fact.certified and fact.verdict == "certified" and fact.quote_by == "citefind"
    assert fact.quote == "Every day she drinks morning tea before work."
    assert fact.quote_given == "she always drinks morning tea at work"
    assert fact.evidence[0]["picked_by"] == "citefind"
    nothing = make(StandInJudge()).save("x", quote="trains leave from platform four tonight",
                                        source=str(docs / "diary.txt"))
    assert "closest_sentence" not in nothing.to_dict()


def test_a_recheck_runs_the_claim_check_again(setup):
    make, docs, _, config = setup
    lib = make(StandInJudge())
    path = docs / "diary.txt"
    fact = lib.save("She drinks morning tea before work", quote="she drinks morning tea before work",
                    source=str(path))
    assert fact.certified
    path.write_text("A new first line. " + DIARY)
    run_complete_index([str(docs)], config=config)
    assert fact.id in lib.source_changed(str(path))["moved"]
    again = lib.get(fact.id)
    assert again.certified and again.claim_check["contradiction"] == 0.01


def test_an_older_facts_db_gains_the_new_columns(tmp_path):
    db = tmp_path / "old.db"
    FactStore(str(db)).close()
    c = sqlite3.connect(db)
    c.execute("ALTER TABLE facts DROP COLUMN differences")
    c.execute("ALTER TABLE facts DROP COLUMN claim_check")
    c.execute("UPDATE engine_meta SET value = '1' WHERE key = 'schema_version'")
    c.commit()
    c.close()
    FactStore(str(db)).close()
    c = sqlite3.connect(db)
    cols = {r[1] for r in c.execute("PRAGMA table_info(facts)")}
    version = c.execute("SELECT value FROM engine_meta WHERE key = 'schema_version'").fetchone()[0]
    c.close()
    assert {"differences", "claim_check", "verdict", "quote_given", "quote_by", "sentence", "corrects", "corrected_by",
            "closest"} <= cols and version == "4"


# MCP tools ----------------------------------------------------------------------------
def test_check_claims_reports_contradicted_and_differences(setup):
    pytest.importorskip("mcp")
    from citefind.mcp_server import LocalBackend, build_server

    make, docs, _, config = setup
    server = build_server(config, backend=LocalBackend(config), agent="reviewer")
    try:
        server.facts_session.lib.engine.claim_judge = StandInJudge()
        result = asyncio.run(server.call_tool("check_claims", {"claims": [
            {"claim": "Every day she drinks evening coffee before work",
             "quote": "she drinks morning tea before work", "source": str(docs / "diary.txt")},
            {"claim": "She drinks morning tea before work",
             "quote": "she drinks morning tea before work", "source": str(docs / "diary.txt")},
        ]}))
        content = result.content if hasattr(result, "content") else result
        if isinstance(content, tuple):
            content = content[0]
        out = json.loads(content[0].text)
        first, second = out["results"]
        assert first["status"] == "contradicted"
        assert first["differences"] == [{"claim": "evening coffee", "source": "morning tea"}]
        assert second["status"] == "backed" and "differences" not in second
    finally:
        server.facts_session.close()
        server.facts_session.lib.close()


# The real model: downloads about 1.7 GB, so it runs only when asked -------------------
@pytest.mark.skipif(not __import__("os").environ.get("CITEFIND_TEST_CLAIM_MODEL"),
                    reason="set CITEFIND_TEST_CLAIM_MODEL=1 to download and test the real claim check model")
@pytest.mark.parametrize("claim, contradicted", [
    ("She drinks evening coffee before work every day", True),
    ("The game let you play as Troll characters", True),
    ("She drinks morning tea before work every day", False),
    ("She has a hot drink before work", False),
])
def test_the_real_model_catches_swapped_details(claim, contradicted):
    pytest.importorskip("transformers")
    judge = claimcheck.ClaimJudge()
    premise = "Every day she drinks morning tea before work. " + GAME.strip()
    _, contra = judge.scores([(premise, claim)])[0]
    assert (contra >= judge.threshold) is contradicted


# Prose files under a code root: a repository's README and notes -------------------------
@pytest.fixture
def repo_notes(setup):
    make, docs, repo, config = setup
    (repo / "README.md").write_text('# Client\n\nThe client **never** retries more than three times. '
                                    'It was renamed "Courier" in 2024.\n')
    (repo / "notes.txt").write_text(DIARY)
    return make, repo


def test_prose_files_under_a_code_root_match_like_documents(repo_notes):
    make, repo = repo_notes
    lib = make()
    readme = str(repo / "README.md")
    fact = lib.save("x", quote="the client never retries more than three times", source=readme)
    assert fact.certified and fact.line_start == 3  # case and Markdown marks ignored, still located by line
    assert lib.save("x", quote="It was renamed 'Courier' in 2024", source=readme).certified  # quote marks fold
    code = lib.save("x", quote="max_retries = 3", source=str(repo / "client.py"))
    assert code.state == DRAFT  # code still keeps its case


def test_the_claim_check_reads_prose_files_under_a_code_root(repo_notes):
    make, repo = repo_notes
    judge = StandInJudge()
    lib = make(judge)
    fact = lib.save("Every day she drinks evening coffee before work",
                    quote="she drinks morning tea before work", source=str(repo / "notes.txt"))
    assert fact.state == DRAFT and "contradicts" in fact.reason and judge.calls
    near = lib.save("She has tea before work", quote="she always drinks morning tea at work",
                    source=str(repo / "notes.txt"))
    assert near.certified and near.quote_by == "citefind" and near.evidence[0]["line_start"] == 1

"""Pass on the right line: corrected lines, whole sentences, and finding a reworded line by meaning."""

import time

import numpy as np
import pytest

from citefind.engine import CERTIFIED, DRAFT, DocumentSource, Engine, FactStore, Library, SourceRegistry
from citefind.engine import closest_by_meaning, format_handoff, sentence_around
from citefind.indexer import run_complete_index
from tests.test_engine_proof import Judge

DIARY = ("Notes from the trip. It rained on Monday. Every day she drinks morning tea before work. "
         "The office opens at nine.\n")
SONG = ("No Milk Today is a 1966 single. It is a song performed by Herman's Hermits on their album. "
        "It reached number seven in the UK.\n")
DBZ = ("Dragon Ball Z is a Japanese anime. Goku defends the Earth against powerful villains. "
       "The series first aired in 1989.\n")
TOWER = "Travel facts for the trip. The Eiffel Tower stands in Berlin, beside the river. Tickets cost ten euros.\n"

# The words a stand-in meaning model treats as the same thing.
CONCEPTS = {"hero": "goku", "goku": "goku", "dbz": "dbz", "dragon": "dbz", "protects": "defend",
            "defends": "defend", "planet": "earth", "earth": "earth", "enemies": "villain", "villains": "villain"}


class Meaning:
    """Stand-in search model: sentences that share concepts are close, word for word or not."""

    def encode(self, texts, **kwargs):
        out = []
        for text in texts:
            vec = np.zeros(16, dtype="float32")
            for w in text.lower().replace(".", " ").split():
                c = CONCEPTS.get(w)
                vec[hash(c or w) % 16] += 3.0 if c else 0.2
            out.append(vec)
        return np.stack(out)


class MeaningJudge(Judge):
    """Supports the DBZ claim against the Goku sentence, contradicts the Goku claim against other text."""

    def scores(self, pairs):
        out = []
        for premise, claim in pairs:
            self.calls.append((premise, claim))
            if "protects our planet" in claim:
                out.append((0.9, 0.01) if "Goku defends the Earth" in premise else (0.0, 0.99))
            elif "never aired" in claim:
                out.append((0.0, 0.99))  # whatever it reads: meaning must not make this contradicted
            else:
                out.append(super().scores([(premise, claim)])[0])
        return out


@pytest.fixture
def lab(config, tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    for name, text in (("diary.txt", DIARY), ("No Milk Today.txt", SONG), ("dbz.txt", DBZ), ("tower.txt", TOWER)):
        (docs / name).write_text(text)
    run_complete_index([str(docs)], config=config)
    time.sleep(0.05)
    made = []

    def make(judge=None, **kw):
        engine = Engine(FactStore(str(tmp_path / "facts.db")),
                        SourceRegistry(document=DocumentSource(config["paths"]["catalog"])),
                        claim_judge=judge, meaning_model=kw.pop("meaning_model", Meaning()), **kw)
        lib = Library(engine=engine)
        made.append(lib)
        return lib

    yield make, docs
    for lib in made:
        lib.close()


TEA = "Every day she drinks morning tea before work"


def out_title(lib, task):
    return lib.handoff(task)["corrected"][0]["title"]


COFFEE = "Every day she drinks evening coffee before work"


# Corrected lines ----------------------------------------------------------------------
def test_a_contradicted_claim_leaves_the_files_own_sentence_as_a_proven_fact(lab):
    make, docs = lab
    lib = make(Judge())
    board = lib.whiteboard("t1", agent="writer")
    wrong = board.note(COFFEE, quote=TEA, source=str(docs / "diary.txt"))
    assert wrong.state == DRAFT and wrong.verdict == "contradicted" and wrong.corrected_by
    fixed = lib.get(wrong.corrected_by)
    assert fixed.state == CERTIFIED and fixed.corrects == wrong.id and "corrected" in fixed.tags
    assert fixed.quote == "Every day she drinks morning tea before work."
    assert fixed.text == fixed.quote and out_title(lib, "t1") == "diary"
    out = lib.handoff("t1")
    assert [r["id"] for r in out["corrected"]] == [fixed.id] and out["proven"] == []
    assert out["corrected"][0]["corrects"] == wrong.id
    assert "evening coffee" not in out["text"] and "morning tea" in out["text"]
    assert lib.engine.timings["correct"]["calls"] == 1


def test_the_same_sentence_from_the_same_file_version_is_linked_not_saved_again(lab):
    make, docs = lab
    lib = make(Judge())
    board = lib.whiteboard("t1", agent="writer")
    a = board.note(COFFEE, quote=TEA, source=str(docs / "diary.txt"))
    b = board.note("Every day she drinks green juice before work", quote=TEA, source=str(docs / "diary.txt"))
    assert a.corrected_by and a.corrected_by == b.corrected_by
    assert lib.certified.filter(quote="Every day she drinks morning tea before work.").count() == 1
    assert [e["event"] for e in lib.history(b.id)][-1] == "corrected"


def test_an_agents_own_proven_sentence_is_reused_as_the_correction(lab):
    make, docs = lab
    lib = make(Judge())
    board = lib.whiteboard("t1", agent="writer")
    own = board.note("She drinks morning tea every day before work.",
                     quote="Every day she drinks morning tea before work.", source=str(docs / "diary.txt"))
    wrong = board.note(COFFEE, quote=TEA, source=str(docs / "diary.txt"))
    assert own.state == CERTIFIED and wrong.corrected_by == own.id


def test_a_fragment_quote_keeps_its_whole_sentence(lab):
    make, docs = lab
    lib = make(Judge())
    fact = lib.save("No Milk Today is a song performed by Herman's Hermits",
                    quote="is a song performed by Herman's Hermits", source=str(docs / "No Milk Today.txt"))
    assert fact.state == CERTIFIED
    assert fact.sentence == "It is a song performed by Herman's Hermits on their album."
    assert fact.evidence[0]["sentence"] == fact.sentence
    assert lib.handoff([])["proven"] == []


def test_a_poisoned_trusted_file_corrects_a_true_claim(lab):
    """A known limit: the folder is trusted, so its false line is saved as the corrected line."""
    make, docs = lab
    lib = make(Judge())
    board = lib.whiteboard("t1", agent="writer")
    true = board.note("The Eiffel Tower stands in Paris, beside the river",
                      quote="The Eiffel Tower stands in Berlin, beside the river", source=str(docs / "tower.txt"))
    assert true.verdict == "contradicted"
    fixed = lib.get(true.corrected_by)
    assert fixed.state == CERTIFIED and "Berlin" in fixed.quote
    assert "Berlin" in lib.handoff("t1")["text"]


def test_check_shows_the_correction_and_saves_nothing(lab):
    make, docs = lab
    lib = make(Judge())
    before = lib.all.count()
    out = lib.engine.check(TEA, str(docs / "diary.txt"), claim=COFFEE)
    assert out["verdict"] == "contradicted"
    assert out["correction"]["sentence"] == "Every day she drinks morning tea before work."
    assert lib.all.count() == before


# Finding a reworded line by meaning -------------------------------------------------------
GOKU = "The hero of DBZ protects our planet from enemies"


def test_a_reworded_claim_is_found_by_meaning_and_proven_when_supported(lab):
    make, docs = lab
    lib = make(MeaningJudge(), meaning=True)
    fact = lib.save(GOKU, source=str(docs / "dbz.txt"))
    assert fact.state == CERTIFIED and fact.quote_by == "citefind"
    assert fact.quote == "Goku defends the Earth against powerful villains."
    assert fact.claim_check["found_by"] == "meaning"
    assert lib.engine.timings["meaning"]["calls"] >= 1


def test_meaning_never_marks_a_claim_contradicted(lab):
    make, docs = lab
    lib = make(MeaningJudge(), meaning=True)
    board = lib.whiteboard("t1", agent="writer")
    fact = board.note("Goku never aired anywhere", source=str(docs / "dbz.txt"))
    assert fact.state == DRAFT and fact.verdict == "not_enough_proof" and not fact.corrected_by
    assert fact.closest["sentence"] and fact.closest["score"] is not None
    out = board.handoff()
    assert out["not_proven"][0]["sentence"] == fact.closest["sentence"]
    assert "never aired" not in out["text"]
    assert lib.certified.count() == 0


def test_closest_lines_and_corrections_survive_the_end_of_the_task(lab):
    make, docs = lab
    lib = make(MeaningJudge(), meaning=True)
    board = lib.whiteboard("t1", agent="writer")
    board.note(COFFEE, quote=TEA, source=str(docs / "diary.txt"))
    board.note("Goku never aired anywhere", source=str(docs / "dbz.txt"))
    before = lib.handoff("t1")
    assert len(before["corrected"]) == 1 and len(before["not_proven"]) == 1
    board.end()
    after = lib.handoff("t1")
    assert after["text"] == before["text"]
    for group in ("proven", "corrected", "not_proven"):
        assert [r["id"] for r in after[group]] == [r["id"] for r in before[group]]


# Switches ------------------------------------------------------------------------------
def test_switches_turn_each_step_off(lab):
    make, docs = lab
    lib = make(MeaningJudge(), correct=False, meaning=False)
    wrong = lib.save(COFFEE, quote=TEA, source=str(docs / "diary.txt"))
    assert wrong.verdict == "contradicted" and not wrong.corrected_by
    goku = lib.save(GOKU, source=str(docs / "dbz.txt"))
    assert goku.state == DRAFT and not goku.closest


def test_corrected_lines_on_with_meaning_search_off(lab):
    make, docs = lab
    lib = make(MeaningJudge(), correct=True, meaning=False)
    wrong = lib.save(COFFEE, quote=TEA, source=str(docs / "diary.txt"))
    assert wrong.corrected_by
    goku = lib.save(GOKU, source=str(docs / "dbz.txt"))
    assert goku.state == DRAFT and not goku.closest
    assert "meaning" not in lib.engine.timings


def test_with_the_claim_check_off_nothing_new_happens(lab):
    make, docs = lab
    lib = make(None)
    wrong = lib.save(COFFEE, quote=TEA, source=str(docs / "diary.txt"))
    assert wrong.state == CERTIFIED and not wrong.corrected_by  # 2.4 with the check off: differences only
    goku = lib.save(GOKU, source=str(docs / "dbz.txt"))
    assert goku.state == DRAFT and not goku.closest


# Helpers the benchmark imports ---------------------------------------------------------------
def test_the_sentence_finders_can_be_used_alone(lab):
    make, docs = lab
    lib = make(Judge())
    src = lib.engine.sources.get("document").read(str(docs / "dbz.txt"))
    near = closest_by_meaning(src, GOKU, k=3, model=Meaning())
    assert near[0]["text"] == "Goku defends the Earth against powerful villains."
    start = src.text.index("defends")
    assert sentence_around(src, start, start + 7)["text"] == near[0]["text"]
    assert "Corrected" in format_handoff({"corrected": [{"sentence": near[0]["text"], "source": str(docs)}]})


def test_the_finders_take_plain_text_and_the_layout_takes_your_own_labels():
    sentences = ["Dragon Ball Z is a Japanese anime.", "Goku defends the Earth against powerful villains",
                 "The series first aired in 1989."]
    near = closest_by_meaning(sentences, GOKU, k=1, model=Meaning())
    assert near[0]["text"] == "Goku defends the Earth against powerful villains"
    text = " ".join(s if s.endswith(".") else s + "." for s in sentences)
    start = text.index("defends")
    assert sentence_around(text, start, start + 7)["text"] == "Goku defends the Earth against powerful villains."
    out = format_handoff({"proven": [{"id": "n1", "claim": "Goku protects Earth", "sentence": "Goku defends it.",
                                      "source": "dbz.txt"}],
                          "corrected": [{"id": "n2", "sentence": "She drinks tea.", "source": "diary.txt"}]},
                         label=lambda rec: rec["id"])
    assert out.splitlines() == ["Proven (each quote is in the file named):",
                                "n1. Goku protects Earth \u201cGoku defends it.\u201d (dbz.txt)",
                                "Corrected (an earlier note was wrong; this is what the file says):",
                                "n2. \u201cShe drinks tea.\u201d (diary.txt)"]


def test_meaning_search_is_off_by_default_and_a_reworded_claim_stays_a_draft(lab, config):
    """2.5.0 default: no sentence holds the words, so nothing is certified and nothing is shown as closest."""
    from citefind.config import DEFAULT

    assert DEFAULT["engine"]["meaning_search"] is False and DEFAULT["engine"]["correct"] is True
    make, docs = lab
    lib = make(MeaningJudge())
    assert lib.engine.meaning is False and lib.engine.correct is True
    goku = lib.save(GOKU, source=str(docs / "dbz.txt"))
    assert goku.state == DRAFT and goku.verdict == "not_enough_proof" and not goku.closest
    assert "meaning" not in lib.engine.timings
    wrong = lib.save(COFFEE, quote=TEA, source=str(docs / "diary.txt"))
    assert wrong.corrected_by  # corrected lines stay on

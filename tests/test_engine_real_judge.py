"""The real claim-check model on picked sentences. Runs in CI's claim-check job (CITEFIND_REAL_JUDGE=1)."""

import os
import time

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("CITEFIND_REAL_JUDGE") != "1",
                                reason="downloads the 1.7 GB claim-check model; set CITEFIND_REAL_JUDGE=1")

CARNE = ("Evil Con Carne is an American animated television series created by Maxwell Atoms. "
         "It first aired on Cartoon Network in 2001. The show follows Hector Con Carne, an evil "
         "genius whose brain and stomach live on a circus bear.\n")
DIARY = ("Notes from the trip. It rained on Monday. Every day she drinks morning tea before work. "
         "The office opens at nine. The train leaves at ten.\n")


@pytest.fixture(scope="module")
def judge():
    from citefind.engine.claimcheck import ClaimJudge

    return ClaimJudge()


@pytest.fixture
def lib(config, tmp_path, judge):
    from citefind.engine import DocumentSource, Engine, FactStore, Library, SourceRegistry
    from citefind.indexer import run_complete_index

    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "Evil Con Carne.txt").write_text(CARNE)
    (docs / "diary.txt").write_text(DIARY)
    run_complete_index([str(docs)], config=config)
    time.sleep(0.05)
    engine = Engine(FactStore(str(tmp_path / "facts.db")),
                    SourceRegistry(document=DocumentSource(config["paths"]["catalog"])), claim_judge=judge)
    lib = Library(engine=engine)
    yield lib
    lib.close()


@pytest.mark.parametrize("claim", [
    "Evil Con Carne first aired on Cartoon Network in 2001.",
    "Evil Con Carne was created by Maxwell Atoms.",
])
def test_true_claims_without_a_quote_are_certified(lib, claim):
    fact = lib.save(claim, source="Title: Evil Con Carne")
    assert fact.certified and fact.quote_by == "citefind", fact.reason


@pytest.mark.parametrize("claim", [
    "Evil Con Carne first aired on Nickelodeon in 2001.",
    "Evil Con Carne first aired on Cartoon Network in 1998.",
    "Every day she drinks evening coffee before work.",
])
def test_swapped_details_are_not_certified(lib, claim):
    fact = lib.save(claim, source="Title: Evil Con Carne" if "Carne" in claim else "diary")
    assert not fact.certified and fact.verdict in ("contradicted", "not_enough_proof"), fact.reason


def test_a_related_but_unsupported_claim_is_not_certified(lib):
    fact = lib.save("Evil Con Carne won an Emmy award in 2001.", source="Title: Evil Con Carne")
    assert not fact.certified, fact.reason


# Pass on the right line (2.5): corrected lines and meaning search, with the real models --------------
DBZ = ("Dragon Ball Z is a Japanese anime. Goku defends the Earth against powerful villains. "
       "The series first aired in 1989.\n")


@pytest.fixture(scope="module")
def search_model():
    from citefind import onnx_embed

    if not onnx_embed.available():
        pytest.skip("onnxruntime and tokenizers are not installed")
    return onnx_embed.OnnxEmbedder("sentence-transformers/all-MiniLM-L6-v2")


def test_a_contradicted_claim_leaves_the_real_sentence_certified(lib):
    wrong = lib.save("Every day she drinks evening coffee before work.",
                     quote="Every day she drinks morning tea before work", source="diary")
    assert wrong.verdict == "contradicted", wrong.reason
    fixed = lib.get(wrong.corrected_by)
    assert fixed is not None and fixed.certified, "the corrected line should pass the real claim check"
    assert fixed.quote == "Every day she drinks morning tea before work."


def test_meaning_search_finds_the_reworded_line(config, tmp_path, judge, search_model):
    from citefind.engine import DocumentSource, Engine, FactStore, Library, SourceRegistry
    from citefind.indexer import run_complete_index

    docs = tmp_path / "docs2"
    docs.mkdir()
    (docs / "dbz.txt").write_text(DBZ)
    run_complete_index([str(docs)], config=config)
    time.sleep(0.05)
    engine = Engine(FactStore(str(tmp_path / "facts2.db")),
                    SourceRegistry(document=DocumentSource(config["paths"]["catalog"])), claim_judge=judge,
                    meaning=True, meaning_model=search_model)
    with Library(engine=engine) as lib2:
        fact = lib2.save("The hero of DBZ protects our planet from enemies", source=str(docs / "dbz.txt"))
        found = fact.quote if fact.certified else (fact.closest or {}).get("sentence")
        assert found == "Goku defends the Earth against powerful villains.", (fact.state, fact.reason)
        assert fact.verdict != "contradicted"

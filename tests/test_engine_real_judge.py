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

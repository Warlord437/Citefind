"""citefind.open(): search, checked saves in a task, and answer checks."""

import time

import pytest

import citefind
from citefind.engine.claimcheck import differences

HARBOR = ("The harbor bridge opened to traffic in 1932 after eight years of work. "
          "It was rebuilt in 1950 after a storm. The toll was removed in 1975.\n")
FACTORY = "The copper factory employed four hundred workers in the summer season.\n"


class Judge:
    model_name = "stand-in"
    threshold = 0.5

    def scores(self, pairs):
        return [(0.0, 0.99) if any(d["source"] for d in differences(c, p)["differences"]) else (0.9, 0.01)
                for p, c in pairs]


@pytest.fixture
def cf(config_file, tmp_path, monkeypatch):
    docs = tmp_path / "docs"
    docs.mkdir(exist_ok=True)
    (docs / "Harbor history.txt").write_text(HARBOR)
    (docs / "factory.txt").write_text(FACTORY)
    import citefind.engine.claimcheck as cc

    monkeypatch.setattr(cc, "judge_from_config", lambda eng: Judge())
    c = citefind.open(folders=[str(docs)])
    time.sleep(0.05)
    yield c
    c.close()


def test_open_search_and_check(cf):
    hits = cf.search("when did the harbor bridge open", k=2)
    assert hits and "Harbor history" in hits[0].path and hits[0].quote
    r = cf.check("The harbor bridge opened in 1932.", source="Title: Harbor history")
    assert r.certified and r.evidence[0]["quote"].startswith("The harbor bridge opened")
    bad = cf.check("The harbor bridge opened in 1940.", source="Harbor history")
    assert bad.verdict == "contradicted" and {"claim": "1940", "source": "1932"} in bad.differences


def test_task_saves_are_checked_and_drafts_sorted(cf):
    with cf.task("q-17", agent="tester") as t:
        good = t.save("The copper factory employed four hundred workers in summer.", source="factory")
        wrong = t.save("The copper factory employed forty workers in the summer season.", source="factory")
        hunch = t.note("Maybe the factory closed later")
    assert good.certified and not wrong.certified and hunch.state == "draft"
    assert t.result["archived"] and wrong.id in t.result["archived"]
    assert cf.certified.filter(id=good.id).count() == 1


def test_check_answer_flags_the_wrong_sentence(cf):
    answer = ("The harbor bridge opened to traffic in 1932. It was rebuilt in 1960 after a storm. "
              "Is that right?")
    report = cf.check_answer(answer)
    assert not report.ok and len(report.sentences) == 2
    assert report.sentences[0].certified
    assert report.flagged[0].claim.startswith("It was rebuilt in 1960")
    assert report.skipped == ["Is that right?"]


def test_check_answer_needs_the_claim_check(config_file, tmp_path):
    with citefind.open(claim_check=False) as c:
        with pytest.raises(citefind.CitefindError):
            c.check_answer("The harbor bridge opened in 1932.")


def test_importing_citefind_stays_light():
    import subprocess
    import sys

    code = "import sys, citefind; print(int(any(m.startswith(('torch', 'qdrant_client', 'onnxruntime')) for m in sys.modules)))"
    assert subprocess.check_output([sys.executable, "-c", code]).strip() == b"0"

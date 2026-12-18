"""Search quality score: question sets, scoring math and the eval command."""

import json
from types import SimpleNamespace

import pytest

from citefind.cli import main
from citefind.evaluate import Question, bundled_questions_path, format_report, load_questions, run_eval


class FakeAPI:
    """Returns canned result lists, so the scoring math can be checked exactly."""

    def __init__(self, answers):
        self.answers = answers

    def run(self, query, k=5, per_page=5, opts=None):
        items = [SimpleNamespace(path=p, quote=q, page_start=page)
                 for p, q, page in self.answers.get(query, [])]
        return {"items": items}


def test_scoring_math():
    questions = [
        Question("first", "a.md", kind="meaning", answer="cat"),
        Question("second", "b.md", kind="meaning"),
        Question("missing", "c.md", kind="keyword", answer="dog"),
        Question("paged", "docs/d.pdf", kind="keyword", page=5),
    ]
    api = FakeAPI({
        "first": [("/x/a.md", "The cat sat.", None), ("/x/b.md", "", None)],
        "second": [("/x/a.md", "", None), ("/x/b.md", "", None)],
        "missing": [("/x/a.md", "", None)],
        "paged": [("/home/me/docs/d.pdf", "", 5)],
    })
    score = run_eval(api, questions, name="t", k=5)
    assert score.found_first == 0.5  # first, paged
    assert score.found_in_k == 0.75  # missing is not found
    assert score.mrr == round((1 + 0.5 + 0 + 1) / 4, 3)
    assert score.quote_ok == 0.5  # "cat" found, "dog" not
    assert score.page_ok == 1.0
    assert score.by_kind["meaning"]["found_first"] == 0.5
    assert score.by_kind["keyword"]["found_in_k"] == 0.5
    report = format_report(score)
    assert "Right file first      50%" in report
    assert '"missing"  wanted c.md, not in top 5' in report


def test_file_matches_by_name_or_path_end_only():
    api = FakeAPI({"q": [("/x/notes-a.md", "", None)]})
    score = run_eval(api, [Question("q", "a.md")], k=5)
    assert score.found_in_k == 0  # "notes-a.md" is not "a.md"


def test_bundled_questions_load():
    name, questions, docs = load_questions(bundled_questions_path())
    assert name == "samples" and docs == "demo_docs"
    assert len(questions) >= 20
    assert {q.kind for q in questions} == {"meaning", "keyword", "detail"}


def test_bad_question_file(tmp_path):
    f = tmp_path / "q.yaml"
    f.write_text("questions:\n  - q: no file given\n")
    with pytest.raises(ValueError):
        load_questions(f)


def _isolate_sample_env(monkeypatch):
    for var in ("CITEFIND_STORE_PATH", "CITEFIND_QDRANT_MODE", "CITEFIND_ZOTERO_DIR"):
        monkeypatch.setenv(var, "x")
        monkeypatch.delenv(var)


def test_eval_command_on_samples(config_file, tmp_path, capsys, monkeypatch):
    _isolate_sample_env(monkeypatch)
    assert main(["eval", "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["questions"] >= 20
    # The test model is a bag of words, so exact keywords must be found even
    # without real meaning search.
    assert result["by_kind"]["keyword"]["found_in_k"] == 1.0
    assert 0 <= result["mrr"] <= 1

    assert main(["eval"]) == 0
    assert "Search quality: samples" in capsys.readouterr().out


def test_eval_min_found_fails_build(config_file, tmp_path, capsys, monkeypatch):
    _isolate_sample_env(monkeypatch)
    assert main(["eval", "--min-found", "1.01"]) == 1


def test_eval_own_questions_on_own_index(config_file, docs, tmp_path, capsys):
    assert main(["index", str(docs)]) == 0
    capsys.readouterr()
    names = sorted(p.name for p in docs.rglob("*") if p.is_file())
    target = next(n for n in names if n.endswith(".md") or n.endswith(".txt"))
    text = next(p for p in docs.rglob(target)).read_text()
    word = max(text.split(), key=len).strip(".,:;")
    f = tmp_path / "mine.yaml"
    f.write_text(f"name: mine\nquestions:\n  - q: {word}\n    file: {target}\n")
    assert main(["eval", "--questions", str(f)]) == 0
    out = capsys.readouterr().out
    assert "Search quality: mine (1 questions" in out

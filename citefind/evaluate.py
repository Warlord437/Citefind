"""Search quality score.

Runs a set of questions whose right answer is known and reports how often the
right file comes back, how high it ranks, and whether the quoted sentence holds
the answer. Use it to compare a change against the score before it, or to
check search on your own files with your own questions.

A question set is a YAML file::

    name: my-papers
    questions:
      - q: does the zebrafish retina regenerate
        file: retina-paper.pdf     # file name, or the end of its path
        kind: meaning              # any label; scores are also given per kind
        answer: regenerates        # optional: text the quote should contain
        page: 5                    # optional: the page the quote should cite
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

logger = logging.getLogger(__name__)


@dataclass
class Question:
    q: str
    file: str
    kind: str = "other"
    answer: str = ""
    page: Optional[int] = None


@dataclass
class QuestionResult:
    question: str
    expected: str
    kind: str
    rank: Optional[int]  # 1-based rank of the expected file, None if not in the top k
    top: str  # file name that came first
    quote: str = ""
    quote_ok: Optional[bool] = None  # None when the question gives no answer text
    page: Optional[int] = None
    page_ok: Optional[bool] = None  # None when the question gives no page


@dataclass
class Score:
    name: str
    questions: int
    k: int
    found_first: float  # share of questions with the right file first
    found_in_k: float  # share with the right file anywhere in the top k
    mrr: float  # mean of 1/rank (0 when missed); 1.0 means always first
    quote_ok: Optional[float]  # share of answerable questions whose quote holds the answer
    page_ok: Optional[float]
    by_kind: Dict[str, Dict[str, float]] = field(default_factory=dict)
    results: List[QuestionResult] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def load_questions(path) -> tuple[str, List[Question], Optional[str]]:
    """Read a question set. Returns (name, questions, docs folder or None)."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    items = data.get("questions") or []
    questions = []
    for i, item in enumerate(items, 1):
        if not isinstance(item, dict) or not item.get("q") or not item.get("file"):
            raise ValueError(f"{path}: question {i} needs both 'q' and 'file'")
        page = item.get("page")
        questions.append(Question(
            q=str(item["q"]), file=str(item["file"]), kind=str(item.get("kind") or "other"),
            answer=str(item.get("answer") or ""), page=int(page) if page else None,
        ))
    if not questions:
        raise ValueError(f"{path}: no questions found")
    return str(data.get("name") or Path(path).stem), questions, data.get("docs")


def bundled_questions_path(name: str = "samples") -> Path:
    from importlib.resources import files

    return Path(str(files("citefind").joinpath("eval_sets", f"{name}.yaml")))


def _matches(path: str, expected: str) -> bool:
    path = path.replace("\\", "/")
    expected = expected.replace("\\", "/")
    return path == expected or path.endswith("/" + expected.lstrip("/"))


def _share(values: List[bool]) -> Optional[float]:
    return round(sum(values) / len(values), 3) if values else None


def _summarise(results: List[QuestionResult]) -> Dict[str, float]:
    n = len(results) or 1
    return {
        "questions": len(results),
        "found_first": round(sum(r.rank == 1 for r in results) / n, 3),
        "found_in_k": round(sum(r.rank is not None for r in results) / n, 3),
        "mrr": round(sum(1 / r.rank for r in results if r.rank) / n, 3),
    }


def run_eval(api, questions: List[Question], name: str = "questions", k: int = 5) -> Score:
    """Ask every question through ``api`` (a SearchAPI) and score the answers."""
    results: List[QuestionResult] = []
    for question in questions:
        out = api.run(query=question.q, k=k, per_page=k, opts={"filters": {}})
        items = (out.get("items") or [])[:k]
        rank = next((i for i, hit in enumerate(items, 1) if _matches(hit.path, question.file)), None)
        hit = items[rank - 1] if rank else None
        quote = (getattr(hit, "quote", "") or "") if hit else ""
        quote_ok = None
        if question.answer:
            quote_ok = bool(hit) and question.answer.lower() in quote.lower()
        page = getattr(hit, "page_start", None) if hit else None
        page_ok = None if question.page is None else (page == question.page)
        results.append(QuestionResult(
            question=question.q, expected=question.file, kind=question.kind, rank=rank,
            top=Path(items[0].path).name if items else "", quote=quote, quote_ok=quote_ok,
            page=page, page_ok=page_ok,
        ))

    overall = _summarise(results)
    kinds = sorted({r.kind for r in results})
    return Score(
        name=name, questions=len(results), k=k,
        found_first=overall["found_first"], found_in_k=overall["found_in_k"], mrr=overall["mrr"],
        quote_ok=_share([r.quote_ok for r in results if r.quote_ok is not None]),
        page_ok=_share([r.page_ok for r in results if r.page_ok is not None]),
        by_kind={kind: _summarise([r for r in results if r.kind == kind]) for kind in kinds},
        results=results,
    )


def _pct(value: Optional[float]) -> str:
    return "n/a" if value is None else f"{value * 100:.0f}%"


def format_report(score: Score, show_misses: bool = True) -> str:
    lines = [
        f"Search quality: {score.name} ({score.questions} questions, top {score.k})",
        "",
        f"  Right file first      {_pct(score.found_first)}",
        f"  Right file in top {score.k:<3} {_pct(score.found_in_k)}",
        f"  Mean reciprocal rank  {score.mrr:.2f}",
        f"  Quote holds answer    {_pct(score.quote_ok)}",
    ]
    if score.page_ok is not None:
        lines.append(f"  Page is right         {_pct(score.page_ok)}")
    if len(score.by_kind) > 1:
        lines += ["", "  By kind of question   first   top " + str(score.k)]
        for kind, s in score.by_kind.items():
            lines.append(f"    {kind:<20}{_pct(s['found_first']):>6}  {_pct(s['found_in_k']):>6}"
                         f"   ({s['questions']})")
    misses = [r for r in score.results if r.rank != 1]
    if show_misses and misses:
        lines += ["", "  Not first:"]
        for r in misses:
            where = f"rank {r.rank}" if r.rank else f"not in top {score.k}"
            lines.append(f'    "{r.question}"  wanted {r.expected}, {where}, first was {r.top or "nothing"}')
    bad_quotes = [r for r in score.results if r.quote_ok is False and r.rank]
    if show_misses and bad_quotes:
        lines += ["", "  Right file, but the quote missed the answer:"]
        for r in bad_quotes:
            lines.append(f'    "{r.question}"  quote: {r.quote[:100] or "(none)"}')
    return "\n".join(lines)

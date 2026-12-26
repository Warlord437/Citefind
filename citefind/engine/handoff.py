"""What the next agent should read from a task, as prompt text and as JSON.

``Engine.handoff(task)`` sorts a task's facts into three groups:

* **proven:** Certified facts the task saved, checked against their sources now.
* **corrected:** lines Citefind saved from a source after the source
  contradicted a claim: what the file really says.
* **not_proven:** the source's closest line to a claim Citefind could not
  prove, found by meaning and not confirmed by the claim check.

Wrong claims and plain drafts are left out, so a mistake can't reach the next
agent's prompt through the hand-off; their ids are listed in ``left_out``. The
groups are read from the task's facts in whatever state they are now, so the
hand-off is the same during the task and after it has ended.

``format_handoff`` turns the groups into prompt text. It takes plain records,
so other code (the benchmark's checker baselines, for one) can show its own
notes in exactly the same layout.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

GROUPS = ("proven", "corrected", "not_proven")

HEADINGS = {
    "proven": "Proven (each quote is in the file named):",
    "corrected": "Corrected (an earlier note was wrong; this is what the file says):",
    "not_proven": "Not proven (closest line found by meaning; check before using):",
}

RECORD_FIELDS = ("id", "claim", "quote", "sentence", "source", "title", "location", "version", "verdict",
                 "built_on", "needs_review", "corrects")


def _where(record: Dict[str, Any]) -> str:
    src = record.get("source") or ""
    name = Path(src).name or src
    title = " ".join(str(record.get("title") or "").split())
    if title and title.lower() not in (Path(src).stem.lower(), Path(src).stem.replace("_", " ").lower()):
        name = f"{title}, {name}"
    loc = record.get("location") or ""
    if loc and loc.startswith(src):
        loc = loc[len(src):].lstrip(", :")
        if loc and not loc.startswith("p"):
            loc = "line " + loc
    return f"{name}, {loc}" if loc else name


def _line(n: int, record: Dict[str, Any], group: str, label: Optional[Callable[[Dict[str, Any]], str]] = None) -> str:
    said = record.get("sentence") or record.get("quote") or ""
    quoted = f"\u201c{said}\u201d" if said else ""
    where = _where(record)
    mark = f"{label(record)}." if label else f"{n}."
    if group == "proven":
        text = f"{mark} {record.get('claim') or ''} {quoted} ({where})".replace("  ", " ")
        if record.get("needs_review"):
            text += " [needs review: a fact it was built on changed or was withdrawn]"
        return text
    return f"{mark} {quoted} ({where})"


def format_handoff(groups: Dict[str, Sequence[Dict[str, Any]]],
                   label: Optional[Callable[[Dict[str, Any]], str]] = None) -> str:
    """The prompt text for ``groups`` (a dict with any of proven, corrected and not_proven).

    Each record needs ``source`` and ``sentence`` or ``quote``; proven records
    also show ``claim``. Empty groups are left out. Lines are numbered across
    groups; pass ``label`` (a function of the record) to print your own mark
    instead of the number, such as an id the reader cites.
    """
    lines: List[str] = []
    n = 0
    for group in GROUPS:
        records = list(groups.get(group) or [])
        if not records:
            continue
        lines.append(HEADINGS[group])
        for r in records:
            n += 1
            lines.append(_line(n, r, group, label))
    return "\n".join(lines) if lines else "No checked notes from this task."


def record(fact_dict: Dict[str, Any]) -> Dict[str, Any]:
    """One fact as a hand-off record: claim, quote, sentence, source, version, verdict, built_on and more."""
    d = fact_dict
    out = {
        "id": d.get("id"),
        "claim": d.get("text"),
        "quote": d.get("quote"),
        "sentence": d.get("sentence") or d.get("quote"),
        "source": d.get("source_path"),
        "location": d.get("location") or "",
        "version": d.get("source_version"),
        "verdict": d.get("verdict"),
        "built_on": list(d.get("built_on") or []),
        "needs_review": bool(d.get("needs_review")),
    }
    for key in ("page", "page_end", "line_start", "line_end", "corrects"):
        if d.get(key):
            out[key] = d[key]
    return out


def closest_record(fact_dict: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The not-proven closest line kept on a draft, as a record, or None."""
    c = fact_dict.get("closest")
    if not isinstance(c, dict) or not c.get("sentence"):
        return None
    out = {
        "id": fact_dict.get("id"),
        "sentence": c["sentence"],
        "source": c.get("source") or fact_dict.get("source_path"),
        "location": c.get("location") or "",
        "version": c.get("version"),
        "verdict": "not_proven",
        "score": c.get("score"),
        "for_claim_of": fact_dict.get("id"),
    }
    for key in ("page", "line_start"):
        if c.get(key):
            out[key] = c[key]
    return out


def tasks_of(task: Any) -> List[str]:
    if isinstance(task, str):
        return [task]
    if isinstance(task, Iterable):
        return [str(t) for t in task if t]
    raise TypeError("task must be a task id or a list of task ids")

"""The way in for code and agents: one object for search, checked saves and answer checks.

    import citefind

    cf = citefind.open()                       # your Citefind config and index
    hits = cf.search("when did the bridge open", k=3)
    r = cf.check("The bridge opened in 1932.", source="Title: Harbor history")
    r.verdict, r.evidence                       # 'certified', [{'quote': ..., 'location': ...}]

    with cf.task("answer-question-17", agent="my-agent") as t:
        t.save("The bridge opened in 1932.", source=hits[0].path)   # checked on save
        t.note("Maybe the 1950 date is the rebuild")                # a draft, this task only

    report = cf.check_answer(model_answer)      # every sentence checked against your files
    report.ok, report.flagged

Every save goes through the same gate as the CLI and the MCP tools: Citefind
finds the file by name, finds the quote or picks the sentence, and certifies
the claim only when the claim check says the sentence backs it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence


class CitefindError(RuntimeError):
    """A call Citefind can't carry out as asked."""


@dataclass
class Hit:
    """One search result: where it is and the sentence that best answers the query."""

    path: str
    quote: str
    citation: str
    score: float
    page: Optional[int] = None
    title: Optional[str] = None

    def __str__(self) -> str:
        return f'{self.citation}: "{self.quote}"'


@dataclass
class Check:
    """What Citefind found for one claim. ``verdict`` is certified, contradicted, not_enough_proof or
    source_not_found; ``evidence`` lists the sentence behind it."""

    claim: str
    verdict: str
    reason: Optional[str] = None
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    differences: List[Dict[str, str]] = field(default_factory=list)
    source: Optional[str] = None
    candidates: List[str] = field(default_factory=list)

    @property
    def certified(self) -> bool:
        return self.verdict == "certified"

    @classmethod
    def from_engine(cls, claim: str, out: Dict[str, Any]) -> "Check":
        return cls(claim=claim, verdict=out.get("verdict", "not_enough_proof"), reason=out.get("reason"),
                   evidence=out.get("evidence") or [], differences=out.get("differences") or [],
                   source=out.get("source_path"), candidates=out.get("candidates") or [])


@dataclass
class AnswerCheck:
    """Each sentence of an answer, checked. ``ok`` is True only when every checked sentence is certified."""

    sentences: List[Check]
    skipped: List[str] = field(default_factory=list)
    note: Optional[str] = None

    @property
    def ok(self) -> bool:
        return bool(self.sentences) and all(c.certified for c in self.sentences)

    @property
    def flagged(self) -> List[Check]:
        """Sentences that are contradicted or have no proof: fix or drop these before you answer."""
        return [c for c in self.sentences if not c.certified]


_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")
_STOP = frozenset("a an the and or but of in on at to for from by with as is are was were be been it its this "
                  "that these those there here i you he she we they".split())


def split_sentences(text: str) -> List[str]:
    """Split an answer into sentences, keeping each whole."""
    parts = []
    for block in re.split(r"\n\s*\n|\n[-*•]\s+|\n\d+[.)]\s+", (text or "").strip()):
        parts += [s.strip() for s in _SENTENCE.split(block.replace("\n", " ")) if s.strip()]
    return parts


def _worth_checking(sentence: str) -> bool:
    words = [w for w in re.findall(r"\w+", sentence.lower()) if w not in _STOP]
    return len(words) >= 3 and not sentence.rstrip().endswith("?")


class Task:
    """One piece of agent work. Saves are checked; drafts stay on this task until ``end()``."""

    def __init__(self, cf: "Citefind", name: str, agent: str):
        self.cf = cf
        self.name = name
        self.agent = agent
        self.board = cf.library.whiteboard(name, agent=agent)
        self.result: Optional[Dict[str, List[str]]] = None

    def save(self, claim: str, *, source: Optional[str] = None, quote: Optional[str] = None,
             page: Optional[int] = None, line: Optional[int] = None, parents: Sequence[str] = (),
             tags: Iterable[str] = ()):
        """Save a claim with its source. Certified when Citefind finds the proof, else a draft with the reason."""
        return self.board.note(claim, quote=quote, source=source, page=page, line=line, parents=parents, tags=tags)

    def note(self, text: str, *, parents: Sequence[str] = (), tags: Iterable[str] = ()):
        """A rough note with no source: a draft that only this task sees."""
        return self.board.note(text, parents=parents, tags=tags)

    @property
    def drafts(self):
        return self.board.drafts

    def handoff(self) -> Dict[str, Any]:
        """What the next agent should read from this task, as ``text`` for a prompt and as JSON groups."""
        return self.cf.handoff(self.name)

    def end(self) -> Dict[str, List[str]]:
        """Drafts whose proof is now found become certified; the rest are archived with their reason."""
        if self.result is None:
            self.result = self.board.end()
        return self.result

    def __enter__(self) -> "Task":
        return self

    def __exit__(self, *exc) -> None:
        self.end()


class Citefind:
    """Search, checked saves and answer checks over your own files. Make one with ``citefind.open()``."""

    def __init__(self, config: Dict[str, Any]):
        from .engine.library import Library

        self.config = config
        self.library = Library(config)
        self._search = None

    @property
    def engine(self):
        return self.library.engine

    @property
    def claim_check_on(self) -> bool:
        return self.engine.claim_judge is not None

    # finding ------------------------------------------------------------------
    def index(self, *folders: str) -> Dict[str, Any]:
        """Index folders (unchanged files are skipped) and return what was done."""
        from .indexer import run_complete_index

        stats = run_complete_index([str(f) for f in folders], self.config)
        return stats if isinstance(stats, dict) else getattr(stats, "__dict__", {"result": stats})

    def search(self, query: str, k: int = 5) -> List[Hit]:
        """The k passages that best answer ``query``, each with its quote and citation."""
        if self._search is None:
            from .api import SearchAPI

            self._search = SearchAPI(self.config)
        out = self._search.run(query, per_page=max(1, int(k)))
        return [Hit(path=h.path, quote=h.quote or h.snippet, citation=h.citation, score=round(h.score, 4),
                    page=h.page_start, title=h.title) for h in out["items"]]

    # checking -----------------------------------------------------------------
    def check(self, claim: str, source: str, quote: Optional[str] = None) -> Check:
        """Would ``claim`` be certified from ``source`` (a path, file name or title)? Saves nothing."""
        return Check.from_engine(claim, self.engine.check(quote, source, claim=claim))

    def check_answer(self, answer: str, sources: Optional[Sequence[str]] = None, k: int = 3) -> AnswerCheck:
        """Check every sentence of ``answer`` against your files.

        With ``sources``, each sentence is checked against those files. Without,
        Citefind searches for each sentence and checks it against the k files
        that come back. A sentence counts as certified when one file backs it;
        otherwise the most telling result is kept (a contradiction first).
        Needs the claim check on, because only the model can say whether a
        sentence backs a claim.
        """
        if not self.claim_check_on:
            raise CitefindError("check_answer needs the claim check: run citefind setup, or pass "
                                "claim_check=True to citefind.open()")
        order = {"certified": 0, "contradicted": 1, "not_enough_proof": 2, "source_not_found": 3}
        checks, skipped = [], []
        for sentence in split_sentences(answer):
            if not _worth_checking(sentence):
                skipped.append(sentence)
                continue
            files = list(sources) if sources else list(dict.fromkeys(h.path for h in self.search(sentence, k=k * 2)))[:k]
            best: Optional[Check] = None
            for src in files:
                c = self.check(sentence, src)
                if best is None or order.get(c.verdict, 9) < order.get(best.verdict, 9):
                    best = c
                if c.certified:
                    break
            checks.append(best or Check(sentence, "source_not_found", "nothing in your files matched this sentence"))
        return AnswerCheck(checks, skipped)

    # saving -------------------------------------------------------------------
    def save(self, claim: str, *, source: Optional[str] = None, quote: Optional[str] = None,
             agent: str = "default", **kwargs):
        """Save a claim outside any task. Prefer ``task()`` for agent work."""
        return self.library.save(claim, source=source, quote=quote, agent=agent, **kwargs)

    def task(self, name: str, agent: str = "default") -> Task:
        """Start a task: ``with cf.task("pr-128", agent="reviewer") as t: t.save(...)``."""
        return Task(self, name, agent)

    def handoff(self, task) -> Dict[str, Any]:
        """What the next agent should read from ``task`` (a name or a list of names).

        ``proven`` (Certified facts, checked now), ``corrected`` (the file's own
        line where the source contradicted a claim) and ``not_proven`` (the
        closest line Citefind found by meaning but couldn't confirm), each a list
        of records with claim, quote, sentence, source, version, verdict and
        built_on; ``text`` is the same, ready for a prompt. Wrong claims and
        drafts are left out. It works during the task and after it has ended.
        """
        return self.library.handoff(task)

    @property
    def facts(self):
        """Saved facts, newest first, as a query (``cf.facts.filter(state="certified")``)."""
        return self.library.facts

    @property
    def certified(self):
        return self.library.certified

    def close(self) -> None:
        self.library.close()
        if self._search is not None:
            from .api import reset_api

            reset_api()
            self._search = None

    def __enter__(self) -> "Citefind":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def open(config_path: Optional[str] = None, *, folders: Sequence[str] = (), claim_check: Optional[bool] = None,
         code_roots: Sequence[str] = ()) -> Citefind:  # noqa: A001 - citefind.open reads naturally
    """Open Citefind with your config (or ``config_path``).

    folders: index these first (unchanged files are skipped).
    claim_check: True or False to turn the claim check on or off for this session.
    code_roots: repositories whose files can back facts, added for this session.
    """
    from .config import get_config

    config = get_config(config_path)
    eng = config.setdefault("engine", {})
    if claim_check is not None:
        eng["claim_check"] = "contradiction" if claim_check else "off"
    if code_roots:
        eng["code_roots"] = list(eng.get("code_roots") or []) + [str(r) for r in code_roots]
    cf = Citefind(config)
    if folders:
        cf.index(*folders)
    return cf

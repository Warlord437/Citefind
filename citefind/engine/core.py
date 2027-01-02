"""The engine: the only way a fact becomes Certified, and what keeps it honest.

The promise, which ``tests/test_engine.py`` checks: every fact served as
``certified`` has a quote that is present, right now, in a source you trust.

How the promise is kept:

* **Gate.** A fact is Certified only when Citefind itself finds its quote in a
  trusted source (an indexed document or a file under a code folder you chose)
  and stores the source's version. Callers can't set the state.
* **Own quote only.** A fact built from other facts is never Certified through
  them. It stays a draft unless it brings a quote of its own, so two real
  parents can't lend their standing to a claim they don't support.
* **Agent-written sources don't count.** A file that changed while any agent
  task was open can't certify facts, so an agent can't write a file and then
  quote it, under its own task, another task or no task. The change time comes
  from the file system's inode change time, which ``os.utime`` can't set back.
* **Check on read.** Before a Certified fact is returned, its seal (a keyed
  hash of what it claims) is checked, so a row edited outside the engine is not
  served as Certified, and its source's version is compared with the stored
  one. If the version changed, the quote is searched for again.
* **Stale on change.** When a source changes, every fact quoting it is checked
  again. A fact whose quote is gone turns ``stale``, and facts built on it are
  marked ``needs_review``.
* **Claim check (optional).** Every found quote is compared word by word with
  the claim, and the places where they differ are kept with the fact. With
  ``engine.claim_check`` on, a model also reads the paragraph around the quote,
  and a claim it contradicts stays a draft (see ``claimcheck.py``).
"""

from __future__ import annotations

import dataclasses
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence

from .claimcheck import ClaimJudge, describe, differences, mostly_latin, paragraph_around
from .locate import (best_sentence, closest_sentence, find_quote, quote_problem, sentence_around,
                     source_readings)
from .sources import CODE, DOCUMENT, SourceRegistry, SourceUnavailable, canonical, changed_at, is_prose
from .store import FactStore

DRAFT = "draft"
CERTIFIED = "certified"
STALE = "stale"
ARCHIVED = "archived"
STATES = (DRAFT, CERTIFIED, STALE, ARCHIVED)

SHARED = "shared"  # Certified facts: every agent and person can read them
TASK = "task"      # Drafts on one task's whiteboard
AGENT = "agent"    # Drafts saved outside a task, kept with the agent that wrote them

MAX_FACT_CHARS = 8000

# What a check found, in one word. ``disputed`` is reserved for when trusted
# sources disagree with each other, which this version does not check yet.
CONTRADICTED = "contradicted"
NOT_ENOUGH_PROOF = "not_enough_proof"
SOURCE_NOT_FOUND = "source_not_found"
DISPUTED = "disputed"
VERDICTS = (CERTIFIED, CONTRADICTED, NOT_ENOUGH_PROOF, SOURCE_NOT_FOUND, DISPUTED)

# When a model's quote isn't in the source, Citefind picks the sentence that
# holds at least this share of the claim's (or the quote's) meaningful words,
# and certifies it only if the claim check says it supports the claim.
PICK_SHARE = 0.6
SUPPORT = 0.5

# Returned with a saved fact but not stored.
_RETURNED = ("closest_sentence", "source_given", "candidates", "correction")

# When the claim check says contradicted, the source's own sentence is saved
# as a Certified fact with this tag, linked to the wrong draft (corrects and
# corrected_by), so the next agent can read what the file really says.
CORRECTED_TAG = "corrected"


class Timings(dict):
    """Seconds and calls spent in the meaning step and in corrections: ``engine.timings``."""

    def add(self, step: str, seconds: float) -> None:
        cur = self.setdefault(step, {"seconds": 0.0, "calls": 0})
        cur["seconds"] = round(cur["seconds"] + seconds, 4)
        cur["calls"] += 1


class EngineError(ValueError):
    """A request the engine can't carry out (empty text, unknown parent...)."""


@dataclass
class Grounding:
    ok: bool
    reason: Optional[str]
    fields: Dict[str, Any]


class Fact:
    """A read-only view of one stored fact."""

    __slots__ = ("_row",)

    def __init__(self, row: Dict[str, Any]):
        self._row = row

    def __getattr__(self, name: str) -> Any:
        try:
            return self._row[name]
        except KeyError:
            raise AttributeError(name) from None

    @property
    def certified(self) -> bool:
        """True for a Certified fact that was checked when it was read."""
        return self._row["state"] == CERTIFIED and self._row.get("verified", True)

    @property
    def verified(self) -> bool:
        """False when the fact was read with ``checked(False)``, so its state was not checked."""
        return bool(self._row.get("verified", True))

    @property
    def verdict(self) -> str:
        """certified, contradicted, not_enough_proof or source_not_found: what the last check found."""
        r = self._row
        if r.get("state") == CERTIFIED and r.get("verified", True):
            return CERTIFIED
        v = r.get("verdict")
        if v and v != CERTIFIED:
            return v
        if str(r.get("reason") or "").startswith("the source contradicts"):
            return CONTRADICTED
        return NOT_ENOUGH_PROOF

    @property
    def evidence(self) -> List[Dict[str, Any]]:
        """The sentences in trusted sources behind the verdict: what proves it, or what contradicts it.

        A list, with one entry today, so that facts backed (or disputed) by
        several sources can list them all later.
        """
        r = self._row
        if not r.get("quote") or not r.get("source_path") or r.get("span_start") is None:
            return []
        item = {"quote": r["quote"], "source": r["source_path"], "location": self.location,
                "picked_by": r.get("quote_by") or "agent"}
        if r.get("sentence"):
            item["sentence"] = r["sentence"]  # the whole sentence around the quote
        for key in ("page", "line_start"):
            if r.get(key):
                item[key] = r[key]
        return [item]

    @property
    def location(self) -> str:
        r = self._row
        if not r.get("source_path"):
            return ""
        if r.get("line_start"):
            lines = f"{r['line_start']}" if r["line_start"] == r.get("line_end") else \
                f"{r['line_start']}-{r['line_end']}"
            return f"{r['source_path']}:{lines}"
        if r.get("page"):
            pages = f"p. {r['page']}" if not r.get("page_end") else f"pp. {r['page']}-{r['page_end']}"
            return f"{r['source_path']}, {pages}"
        return r["source_path"]

    def to_dict(self) -> Dict[str, Any]:
        d = dict(self._row)
        d.pop("seal", None)
        d["location"] = self.location
        d.setdefault("built_on", [])
        d["verdict"] = self.verdict
        d["evidence"] = self.evidence
        return d

    def __repr__(self) -> str:
        return f"<Fact {self._row['id']} {self._row['state']}: {self._row['text'][:60]!r}>"

    def __eq__(self, other) -> bool:
        return isinstance(other, Fact) and other._row["id"] == self._row["id"]

    def __hash__(self) -> int:
        return hash(self._row["id"])


class Engine:
    # Sources kept read and normalised, by (kind, path, version). Saving many
    # facts against one long PDF, or re-checking every fact on a changed file,
    # then reads and normalises it once.
    CACHE_SIZE = 8
    # A Certified fact checked on read more recently than this is not written
    # back with a new checked_at, so reading a long list writes nothing.
    TOUCH_EVERY = 60.0

    def __init__(self, store: FactStore, sources: SourceRegistry, min_quote_words: int = 4,
                 claim_judge: Optional[ClaimJudge] = None, *, correct: bool = True, meaning: bool = False,
                 meaning_model: Any = None):
        """``correct`` and ``meaning`` switch PR A's two steps (both need the claim check):
        saving the source's own sentence when it contradicts a claim, and finding
        a reworded sentence by meaning. ``correct=False, meaning=False`` is 2.4.
        Meaning search is off by default: on WiCE it certified 7.9% of claims
        people marked unsupported, against 0.4% without it.
        ``meaning_model`` is any object with an ``encode`` method; by default the
        search model Citefind ships is loaded when it is first needed.
        """
        self.store = store
        self.sources = sources
        self.min_quote_words = max(1, int(min_quote_words))
        self.claim_judge = claim_judge
        self.correct = bool(correct)
        self.meaning = bool(meaning)
        from .meaning import MeaningFinder

        self.meaning_finder = MeaningFinder(meaning_model)
        self.timings = Timings()
        self._cache: "OrderedDict[tuple, tuple]" = OrderedDict()
        self._cache_lock = threading.Lock()

    def _read(self, adapter, kind: str, path: str):
        """The source's current text and its normalised readings, from the cache when unchanged."""
        version = adapter.version(path)
        key = (kind, path, version)
        if version is not None:
            with self._cache_lock:
                hit = self._cache.get(key)
                if hit is not None:
                    self._cache.move_to_end(key)
            if hit is not None:
                text, hay = hit
                return dataclasses.replace(text, changed_at=changed_at(path)), hay
        text = adapter.read(path)
        hay = source_readings(text)
        with self._cache_lock:
            self._cache[(kind, path, text.version)] = (text, hay)
            while len(self._cache) > self.CACHE_SIZE:
                self._cache.popitem(last=False)
        return text, hay

    def close(self) -> None:
        for adapter in self.sources.adapters.values():
            close = getattr(adapter, "close", None)
            if close:
                close()
        with self._cache_lock:
            self._cache.clear()
        self.store.close()

    # writing -------------------------------------------------------------
    def propose(self, text: str, *, quote: Optional[str] = None, source: Optional[str] = None,
                kind: Optional[str] = None, page: Optional[int] = None, line: Optional[int] = None,
                agent: str = "default", task: Optional[str] = None, parents: Sequence[str] = (),
                tags: Iterable[str] = ()) -> Fact:
        """Save a fact. It is Certified if its quote is found in a trusted source, else a draft."""
        text = (text or "").strip()
        if not text:
            raise EngineError("A fact needs some text.")
        if len(text) > MAX_FACT_CHARS:
            raise EngineError(f"A fact may be at most {MAX_FACT_CHARS} characters.")
        parents = list(dict.fromkeys(parents or ()))
        for p in parents:
            if self.store.get(p) is None:
                raise EngineError(f"Unknown parent fact: {p}")
        if task:
            if self.store.task_ended(task):
                raise EngineError(f"Task {task!r} has ended; start a new task for new notes.")
            self.store.start_task(task, agent)
        now = time.time()
        row: Dict[str, Any] = {
            "id": self.store.new_id(), "text": text, "agent": agent or "default", "task": task,
            "tags": sorted({str(t).strip() for t in tags if str(t).strip()}),
            "created_at": now, "updated_at": now,
        }
        g = None
        via = None
        if quote and (parents or (source and self.store.get(str(source).strip()) is not None)):
            g, via = self._ground_via_parents(quote, source, kind, page, line, text, parents)
        if g is None and source:
            g = self._ground(quote, source, kind, page=page, line=line, claim=text)
        if g is not None:
            row.update(g.fields)
            row["state"] = CERTIFIED if g.ok else DRAFT
            row["reason"] = g.reason
            if g.ok:
                row["checked_at"] = now
        else:
            row["state"] = DRAFT
            row["verdict"] = SOURCE_NOT_FOUND if quote else NOT_ENOUGH_PROOF
            row["reason"] = ("built on other facts; needs a quote of its own to be certified" if parents
                             else "no quote and source given")
            if quote:
                row["reason"] = "needs a source as well as a quote"
        row["scope"] = SHARED if row["state"] == CERTIFIED else (TASK if task else AGENT)
        if row["state"] == CERTIFIED:
            row["seal"] = self.store.seal_for(row)
        detail = {"reason": row.get("reason")} if row.get("reason") else {}
        if via:
            detail["source_from_fact"] = via  # the agent named a fact, or no file; its file was read
        self.store.insert(row, parents=parents, event="certified" if row["state"] == CERTIFIED else "drafted",
                          detail=detail or None)
        if g is not None and g.fields.get("contradicted") and self.correct and self.claim_judge is not None:
            self._save_correction(row, g.fields, agent=row["agent"], task=task)
        saved = self.store.get(row["id"])
        for key in _RETURNED:
            if g is not None and g.fields.get(key):
                saved[key] = g.fields[key]  # returned, not stored
        return Fact(saved)

    def _ground_via_parents(self, quote, source, kind, page, line, claim, parents):
        """When the source names a fact, or isn't a file, read the files of the facts the claim is built on.

        Agents that build on earlier notes often name the note ("n4", a fact id)
        as the source, or give none. If the named source resolves to a file,
        nothing changes. Otherwise the quote is looked up in the file of the
        named fact, then of each parent, in that order, with every rule of the
        gate as if the agent had named that file, except that Citefind picks no
        sentence: the agent's own quote must be in the file. Returns (grounding, fact id)
        for the first file that holds the quote, or (None, None).
        """
        name = str(source or "").strip()
        if name and self.sources.resolve(name).path is not None:
            return None, None
        order = ([name] if name and self.store.get(name) is not None else []) + list(parents or ())
        tried, first = set(), None
        for fid in order:
            fact = self.store.get(fid)
            path = fact.get("source_path") if fact else None
            if not path or path in tried:
                continue
            tried.add(path)
            # The agent didn't name this file, so its own quote must be in it: Citefind picks no sentence here.
            g = self._ground(quote, path, fact.get("source_kind") or kind, page=page, line=line, claim=claim,
                             allow_pick=False)
            if g.ok or g.fields.get("contradicted"):
                g.fields["source_given"] = name or None
                return g, fid
            first = first or (g, fid)
        if first is not None and not name:
            first[0].fields["source_given"] = None
            return first
        return None, None

    def _agent_work(self, text) -> Optional[str]:
        """Why ``text`` can't certify anything because an agent may have written it, or None."""
        when = text.changed_at
        if when is None:
            open_task = self.store.any_open_task()
            if open_task:
                return ("can't tell when the source last changed and an agent task is open, "
                        "so it can't certify facts now")
            return None
        task = self.store.agent_work_at(float(when))
        if task:
            return f"source changed while an agent task ({task}) was open, so it can't certify facts"
        return None

    def _ground(self, quote: Optional[str], path: str, kind: Optional[str], page: Optional[int] = None,
                line: Optional[int] = None, check_work: bool = True, claim: Optional[str] = None,
                need_support: bool = False, allow_pick: bool = True) -> Grounding:
        """Run every rule of the gate for one quote and source, and say what it found (``verdict``)."""
        g = self._ground_once(quote, path, kind, page, line, check_work, claim, need_support, allow_pick)
        f = g.fields
        f["verdict"] = (CERTIFIED if g.ok else CONTRADICTED if f.get("contradicted")
                        else SOURCE_NOT_FOUND if f.get("source_not_found") else NOT_ENOUGH_PROOF)
        return g

    def _ground_once(self, quote, path, kind, page, line, check_work, claim, need_support,
                     allow_pick) -> Grounding:
        quote = (quote or "").strip()
        res = self.sources.resolve(path)
        if res.path is None:
            fields: Dict[str, Any] = {"quote": quote or None, "source_path": None, "source_given": res.given,
                                      "source_not_found": True}
            if res.candidates:
                fields["candidates"] = res.candidates
            return Grounding(False, res.reason, fields)
        path = res.path
        fields = {"quote": quote or None, "source_path": path}
        if res.given and canonical(res.given) != path:
            fields["source_given"] = res.given
        try:
            k = self.sources.kind_for(path, kind)
        except SourceUnavailable as e:
            fields["source_not_found"] = True
            return Grounding(False, f"source unavailable: {e}", fields)
        # A prose file under a code root (README.md, notes.txt) is matched and
        # claim-checked like a document, though it is still read from disk.
        mk = DOCUMENT if k == CODE and is_prose(path) else k
        # Citefind can pick the sentence itself only when a model can confirm
        # that sentence supports the claim, and never in code.
        can_pick = allow_pick and bool(claim) and self.claim_judge is not None and mk != CODE
        problem = quote_problem(mk, quote, self.min_quote_words) if quote else "no quote given"
        if problem and not can_pick:
            if not quote and claim and mk != CODE and self.claim_judge is None:
                problem += ("; with the claim check on (engine.claim_check: on), Citefind finds the sentence "
                            "itself and certifies it only if it supports the claim")
            return Grounding(False, problem, fields)
        try:
            adapter = self.sources.get(k)
            fields["source_kind"] = k
            if not adapter.trusted(path):
                fields["source_not_found"] = True
                return Grounding(False, "source is not in a folder you trust", fields)
            text, hay = self._read(adapter, k, path)
        except SourceUnavailable as e:
            fields["source_not_found"] = True
            return Grounding(False, f"source unavailable: {e}", fields)
        near = {"page": page} if page else ({"line_start": line} if line else None)
        spans = [] if problem else find_quote(text, quote, near=near, hay=hay)
        fields["quote_by"] = "agent"
        if not spans and can_pick:
            picked = best_sentence(text, [claim] + ([quote] if quote else []), PICK_SHARE)
            if picked and not quote_problem(mk, picked["text"], self.min_quote_words):
                spans = [(picked["start"], picked["end"])]
                fields.update({"quote": picked["text"], "quote_given": quote or None, "quote_by": "citefind"})
                need_support = True
        if not spans and can_pick and self.meaning:
            found = self._by_meaning(text, claim, mk, fields)
            if found:
                spans = [(found["start"], found["end"])]
                fields.update({"quote": found["text"], "quote_given": quote or None, "quote_by": "citefind",
                               "found_by": "meaning"})
                fields.pop("closest", None)
                need_support = True
        if not spans:
            fields.pop("quote_by")
            if self.claim_judge is not None and quote:
                near_miss = closest_sentence(text, quote)
                if near_miss:
                    fields["closest_sentence"] = near_miss
            if problem and problem != "no quote given":
                return Grounding(False, problem, fields)
            if fields.get("closest"):
                return Grounding(False, ("no sentence in the source holds the claim's words, and the closest by "
                                         "meaning doesn't clearly support it (see closest, not proven)"), fields)
            if not quote:
                return Grounding(False, "no quote given, and no sentence in the source holds enough of the "
                                        "claim's words", fields)
            return Grounding(False, "quote not found in the source", fields)
        if check_work:
            why = self._agent_work(text)
            if why:
                return Grounding(False, why, fields)
        start, end = spans[0]
        loc = text.locate(start, end)
        whole = sentence_around(text, start, end) if mk != CODE else None
        if whole:
            fields["sentence"] = whole["text"]
        fields.update({
            "source_version": text.version, "span_start": start, "span_end": end,
            "page": loc.get("page"), "page_end": loc.get("page_end"),
            "line_start": loc.get("line_start"), "line_end": loc.get("line_end"),
        })
        reason = None
        if fields["quote_by"] == "agent":
            if page and loc.get("page") and loc["page"] != page:
                reason = f"quote is on page {loc['page']}, not page {page}"
            if line and loc.get("line_start") and loc["line_start"] != line:
                reason = f"quote starts on line {loc['line_start']}, not line {line}"
        else:
            reason = ("Citefind picked this sentence: the quote given is not in the source" if quote and not problem
                      else "Citefind picked this sentence: no usable quote was given")
        if fields.get("found_by") == "meaning":
            reason = "Citefind found this sentence by meaning and the claim check says it supports the claim"
        if claim:
            refused = self._check_claim(claim, text.text, start, end, fields, mk, need_support)
            if fields.get("found_by") and isinstance(fields.get("claim_check"), dict):
                fields["claim_check"]["found_by"] = fields["found_by"]
            if refused:
                return Grounding(False, refused, fields)
        return Grounding(True, reason, fields)

    def _by_meaning(self, text, claim: str, kind: str, fields: Dict[str, Any]) -> Optional[dict]:
        """The first of the source's closest sentences by meaning that the claim check says supports ``claim``.

        A sentence found by meaning never makes a claim contradicted: it may be
        about something else. When none is supported, the closest is kept in
        ``fields["closest"]``, marked not proven.
        """
        started = time.perf_counter()
        try:
            found = self.meaning_finder.closest(text, claim)
        except Exception as e:  # the search model failed: behave as 2.4 did
            fields["meaning_skipped"] = f"meaning search failed: {e}"
            found = []
        if not found and self.meaning_finder.load_error:
            fields["meaning_skipped"] = self.meaning_finder.load_error
        winner = None
        for cand in found:
            if quote_problem(kind, cand["text"], self.min_quote_words):
                continue
            trial: Dict[str, Any] = {}
            if self._check_claim(claim, text.text, cand["start"], cand["end"], trial, kind, True) is None:
                winner = cand
                break
        if winner is None and found:
            best = found[0]
            loc = text.locate(best["start"], best["end"])
            view = Fact({"source_path": text.path, "page": loc.get("page"), "page_end": loc.get("page_end"),
                         "line_start": loc.get("line_start"), "line_end": loc.get("line_end")})
            fields["closest"] = {"sentence": best["text"], "source": text.path, "version": text.version,
                                 "location": view.location, "score": best["score"],
                                 **{k: best[k] for k in ("page", "line_start") if best.get(k)}}
        self.timings.add("meaning", time.perf_counter() - started)
        return winner

    def _correction_sentence(self, fields: Dict[str, Any], claim: str) -> Optional[Dict[str, Any]]:
        """The source sentence to save where the source contradicted ``claim``, with its source, or None."""
        path, kind = fields.get("source_path"), fields.get("source_kind")
        if not path or fields.get("span_start") is None or fields.get("found_by") == "meaning":
            return None
        try:
            adapter = self.sources.get(kind)
            text, _ = self._read(adapter, kind, path)
        except (KeyError, SourceUnavailable):
            return None
        if text.version != fields.get("source_version"):
            return None
        s = sentence_around(text, fields["span_start"], fields["span_end"], claim=claim)
        if not s or quote_problem(DOCUMENT, s["text"], self.min_quote_words):
            return None
        return {**s, "source": path, "kind": kind, "version": text.version, "title": self._title(adapter, path)}

    @staticmethod
    def _title(adapter, path: str) -> str:
        try:
            for p, title in adapter.names():
                if p == path and title:
                    return " ".join(str(title).split())
        except Exception:
            pass
        from pathlib import Path

        return Path(path).stem.replace("_", " ")

    def _save_correction(self, draft: Dict[str, Any], fields: Dict[str, Any], agent: str,
                         task: Optional[str]) -> Optional[str]:
        """Save the source's own sentence as a Certified fact linked to ``draft``, or link one already saved."""
        started = time.perf_counter()
        try:
            s = self._correction_sentence(fields, draft["text"])
            if s is None:
                return None
            same = self.store.select("source_path = ? AND source_version = ? AND state = ? AND quote = ?",
                                     (s["source"], s["version"], CERTIFIED, s["text"]), limit=1)
            if same:
                fid = same[0]["id"]
                event = {"corrected_by": fid, "reused": True}
            else:
                claim = s["text"]  # the file's own words; the hand-off shows the document's title beside it
                g = self._ground(s["text"], s["source"], s["kind"], claim=claim, allow_pick=False)
                if not g.ok:
                    self.store.update(draft["id"], {}, event="correction_refused", detail={"reason": g.reason})
                    return None
                now = time.time()
                row = {"id": self.store.new_id(), "text": claim, "agent": agent or "default", "task": task,
                       "tags": sorted(set(draft.get("tags") or []) | {CORRECTED_TAG}), "created_at": now,
                       "updated_at": now, "state": CERTIFIED, "scope": SHARED, "checked_at": now,
                       "reason": g.reason, "corrects": draft["id"]}
                row.update({k: v for k, v in g.fields.items() if k not in _RETURNED})
                row.pop("contradicted", None)
                row["seal"] = self.store.seal_for(row)
                self.store.insert(row, event="certified", detail={"corrects": draft["id"]})
                fid = row["id"]
                event = {"corrected_by": fid}
            self.store.update(draft["id"], {"corrected_by": fid}, event="corrected", detail=event)
            return fid
        finally:
            self.timings.add("correct", time.perf_counter() - started)

    def _check_claim(self, claim: str, source_text: str, start: int, end: int,
                     fields: Dict[str, Any], kind: Optional[str] = None,
                     need_support: bool = False) -> Optional[str]:
        """Compare the claim with its quote. Returns why the claim is refused, or None.

        The word-level differences are always kept. The judge, when on, reads
        the paragraph around the quote and refuses a claim it contradicts.
        With ``need_support`` (a sentence Citefind picked), the judge must also
        say the paragraph supports the claim, and a check that can't run refuses.
        """
        paragraph = paragraph_around(source_text, start, end)
        diffs = differences(claim, paragraph)
        fields["differences"] = diffs["differences"] or None
        fields["claim_check"] = None
        judge = self.claim_judge
        unchecked = "the claim check couldn't confirm that the sentence Citefind picked supports the claim"
        if judge is None:
            return unchecked + " (it is off)" if need_support else None
        if kind == CODE:
            fields["claim_check"] = {"model": judge.model_name, "skipped": "the model reads prose, not code"}
            return unchecked if need_support else None
        claim_latin, source_latin = mostly_latin(claim), mostly_latin(paragraph)
        if not claim_latin and not source_latin:
            fields["claim_check"] = {"model": judge.model_name,
                                     "skipped": "claim and source are not mostly in Latin script"}
            return unchecked if need_support else None
        if claim_latin != source_latin:
            fields["claim_check"] = {"model": judge.model_name,
                                     "skipped": "claim and source are in different scripts"}
            return ("the claim check can't compare a claim and a source in different scripts; "
                    "write the claim in the source's language")
        entail, contra = judge.scores([(paragraph, claim)])[0]
        fields["claim_check"] = {"model": judge.model_name, "contradiction": round(contra, 4),
                                 "entailment": round(entail, 4)}
        if contra < judge.threshold:
            if need_support and entail < SUPPORT:
                return (f"the sentence Citefind picked doesn't clearly support the claim (support {entail:.2f}, "
                        f"{SUPPORT:.2f} needed)")
            return None
        fields["contradicted"] = True
        why = f"the source contradicts this claim ({contra:.2f})"
        return why + (": " + describe(diffs["differences"]) if diffs["differences"] else "")

    def check(self, quote: Optional[str] = None, source: Optional[str] = None, *, kind: Optional[str] = None,
              page: Optional[int] = None, line: Optional[int] = None, claim: Optional[str] = None) -> Dict[str, Any]:
        """Would this claim be certified right now? Runs every rule of the gate and saves nothing.

        ``source`` may be a path, a file name or a document's title. ``quote``
        may be left out: with the claim check on, Citefind then picks the
        sentence itself and certifies it only if it supports ``claim``.

        The answer's ``verdict`` is certified, contradicted, not_enough_proof
        or source_not_found, and ``evidence`` lists the sentence behind it.
        ``differences`` lists where the claim's words differ from the source.
        """
        if not source:
            return {"found": False, "verdict": SOURCE_NOT_FOUND, "reason": "no source given", "evidence": []}
        g = self._ground(quote, source, kind, page=page, line=line, claim=claim)
        f = g.fields
        out: Dict[str, Any] = {"found": g.ok, "verdict": f["verdict"], "reason": g.reason,
                               "source_kind": f.get("source_kind"), "source_path": f.get("source_path")}
        for key in ("differences", "claim_check", "closest_sentence", "source_given", "candidates", "quote_by",
                    "quote_given", "sentence", "closest", "found_by"):
            if f.get(key):
                out[key] = f[key]
        if f.get("contradicted"):
            out["contradicted"] = True
            if self.correct and self.claim_judge is not None and claim:
                s = self._correction_sentence(f, claim)
                if s:  # what a save would keep as the corrected line; check() saves nothing
                    out["correction"] = {"sentence": s["text"], "source": s["source"],
                                         **{k: s[k] for k in ("page", "line_start") if s.get(k)}}
        view = Fact({**f, "id": "", "state": CERTIFIED if g.ok else DRAFT, "text": ""})
        out["evidence"] = view.evidence
        if out["evidence"]:
            out["quote"] = f["quote"]
        if g.ok:
            out["location"] = view.location
            for key in ("page", "page_end", "line_start", "line_end"):
                if f.get(key):
                    out[key] = f[key]
        return out

    # reading -------------------------------------------------------------
    def check_row(self, row: Dict[str, Any]) -> Dict[str, Any]:
        """Check on read: a Certified fact's source version must still match."""
        if row["state"] != CERTIFIED:
            return row
        if not self.store.seal_ok(row):
            self.store.update(row["id"], {"state": DRAFT, "scope": AGENT, "reason": "record was changed outside the "
                                          "engine, so it is no longer certified"}, event="seal_broken")
            return self.store.get(row["id"]) or row
        try:
            adapter = self.sources.get(row["source_kind"])
            version = adapter.version(row["source_path"])
        except (KeyError, SourceUnavailable):
            version = None
        if version is not None and version == row["source_version"]:
            now = time.time()
            if not row.get("checked_at") or now - float(row["checked_at"]) > self.TOUCH_EVERY:
                self.store.touch(row["id"], now)
            return row
        self._recheck(row)
        return self.store.get(row["id"]) or row

    def get(self, fact_id: str, check: bool = True) -> Optional[Fact]:
        row = self.store.get(fact_id)
        if row is None:
            return None
        return Fact(self.check_row(row) if check else row)

    # keeping facts honest --------------------------------------------------
    def _recheck(self, row: Dict[str, Any]) -> str:
        """Search for the quote again. Returns ``kept``, ``moved``, ``restored`` or ``stale``."""
        was = row["state"]
        # A quote that moved inside a file stays Certified; a stale fact coming back
        # goes through the agent-work rule, so an agent can't write the words back.
        g = self._ground(row["quote"] or "", row["source_path"], row["source_kind"],
                         page=row.get("page"), line=row.get("line_start"), check_work=(was != CERTIFIED),
                         claim=row["text"], need_support=row.get("quote_by") == "citefind", allow_pick=False)
        now = time.time()
        if g.ok:
            changes = {k: g.fields.get(k) for k in ("source_version", "span_start", "span_end", "page",
                                                     "page_end", "line_start", "line_end", "differences",
                                                     "claim_check", "verdict")}
            changes.update({"state": CERTIFIED, "scope": SHARED, "reason": None, "checked_at": now})
            same_place = changes["span_start"] == row["span_start"] and changes["span_end"] == row["span_end"]
            if was == CERTIFIED and same_place:
                if changes["source_version"] == row["source_version"] and \
                        changes["claim_check"] == row.get("claim_check"):
                    self.store.touch(row["id"], now)
                else:  # the file changed elsewhere; the quote didn't move, so no event
                    changes["seal"] = self.store.seal_for({**row, **changes})
                    self.store.update(row["id"], changes, event=None)
                return "kept"
            outcome = "restored" if was == STALE else "moved"
            changes["seal"] = self.store.seal_for({**row, **changes})
            self.store.update(row["id"], changes, event=outcome,
                              detail={"location": Fact({**row, **changes}).location})
            return outcome
        if was == CERTIFIED:
            stale = {"state": STALE, "reason": g.reason, "checked_at": now, "verdict": g.fields["verdict"]}
            if g.fields.get("contradicted"):
                stale.update({k: g.fields.get(k) for k in ("differences", "claim_check")})
            self.store.update(row["id"], stale, event="stale", detail={"reason": g.reason})
            self._flag_children([row["id"]])
            return "stale"
        return "stale"

    def _flag_children(self, ids: List[str]) -> None:
        seen = set(ids)
        frontier = list(ids)
        while frontier:
            kids = [k for k in self.store.children(frontier) if k not in seen]
            for k in kids:
                self.store.update(k, {"needs_review": 1}, event="parent_changed")
            seen.update(kids)
            frontier = kids

    def recheck(self, fact_id: str) -> Optional[str]:
        row = self.store.get(fact_id)
        if row is None or row["state"] not in (CERTIFIED, STALE):
            return None
        return self._recheck(row)

    def source_changed(self, path: str) -> Dict[str, List[str]]:
        """Re-check every Certified or stale fact that quotes ``path`` (or any file under it)."""
        path = canonical(path)
        ids = self.store.ids_for_source(path) or self.store.ids_under(path)
        result: Dict[str, List[str]] = {"kept": [], "moved": [], "restored": [], "stale": []}
        with self.store.transaction():
            for fid in ids:
                outcome = self.recheck(fid)
                if outcome:
                    result[outcome].append(fid)
        return result

    # tasks and housekeeping ----------------------------------------------
    def start_task(self, task: str, agent: Optional[str] = None) -> float:
        return self.store.start_task(task, agent)

    def end_task(self, task: str) -> Dict[str, List[str]]:
        """Move the task's drafts that now have a found quote to shared memory; archive the rest."""
        result: Dict[str, List[str]] = {"certified": [], "archived": []}
        with self.store.transaction():
            self._end_task_rows(task, result)
        self.store.end_task_row(task)
        return result

    def _end_task_rows(self, task: str, result: Dict[str, List[str]]) -> None:
        for row in self.store.select("task = ? AND state = ?", (task, DRAFT)):
            g = None
            if row.get("quote") and row.get("source_path"):
                # Same rules as a recheck: a sentence Citefind picked must still support the claim,
                # and nothing new is picked, so a draft held as not_enough_proof can't turn certified.
                g = self._ground(row["quote"], row["source_path"], row.get("source_kind"),
                                 page=row.get("page"), line=row.get("line_start"), claim=row["text"],
                                 need_support=row.get("quote_by") == "citefind", allow_pick=False)
            if g is not None and g.ok:
                changes = {k: v for k, v in g.fields.items() if k not in _RETURNED}
                changes.update({"state": CERTIFIED, "scope": SHARED, "reason": g.reason, "checked_at": time.time()})
                changes["seal"] = self.store.seal_for({**row, **changes})
                self.store.update(row["id"], changes, event="certified", detail={"at": "end of task"})
                result["certified"].append(row["id"])
            else:
                reason = g.reason if g is not None else row.get("reason")
                self.store.update(row["id"], {"state": ARCHIVED, "reason": f"task ended: {reason}"},
                                  event="archived", detail={"at": "end of task"})
                result["archived"].append(row["id"])

    def archive(self, fact_id: str, reason: str = "archived by request") -> Optional[Fact]:
        """Withdraw a fact. Every fact built on it, and on those, is marked ``needs_review``."""
        row = self.store.get(fact_id)
        if row is None:
            return None
        self.store.update(fact_id, {"state": ARCHIVED, "reason": reason}, event="archived")
        if row["state"] != ARCHIVED:
            self._flag_children([fact_id])
        return self.get(fact_id, check=False)

    # handing off -----------------------------------------------------------
    def handoff(self, task) -> Dict[str, Any]:
        """What the next agent should read from ``task`` (an id or a list of ids): see ``handoff.py``.

        Returns ``proven``, ``corrected`` and ``not_proven`` record lists,
        ``left_out`` (drafts and wrong claims, by id) and ``text`` for a prompt.
        Certified facts are checked against their sources first. The same
        groups come back during the task and after it has ended.
        """
        from .handoff import closest_record, format_handoff, record, tasks_of

        ids = tasks_of(task)
        groups: Dict[str, List[Dict[str, Any]]] = {"proven": [], "corrected": [], "not_proven": []}
        left_out: List[Dict[str, Any]] = []
        seen = set()
        if not ids:
            return {**groups, "tasks": [], "left_out": [], "text": format_handoff(groups)}
        rows = self.store.select(f"task IN ({', '.join('?' for _ in ids)})", ids, order="created_at ASC")
        follow: List[str] = []
        for row in rows:
            row = self.check_row(row)
            if row["state"] == CERTIFIED:
                if row["id"] not in seen:
                    seen.add(row["id"])
                    groups["corrected" if row.get("corrects") else "proven"].append(self._titled(record(Fact(row).to_dict()), row))
                continue
            left_out.append({"id": row["id"], "state": row["state"], "verdict": Fact(row).verdict})
            if row.get("corrected_by"):
                follow.append(row["corrected_by"])
            near = closest_record(row)
            if near:
                groups["not_proven"].append(self._titled(near, {"source_kind": row.get("source_kind")}))
        for fid in follow:  # a correction saved earlier, maybe by another task, that this task's draft points to
            if fid in seen:
                continue
            fact = self.get(fid)
            if fact is not None and fact.state == CERTIFIED:
                seen.add(fid)
                groups["corrected"].append(self._titled(record(fact.to_dict()), fact.to_dict()))
        return {**groups, "tasks": ids, "left_out": left_out, "text": format_handoff(groups)}

    def _titled(self, rec: Dict[str, Any], row: Dict[str, Any]) -> Dict[str, Any]:
        """Add the document's title to a hand-off record, so a sentence keeps its subject."""
        if rec.get("source") and row.get("source_kind") in (DOCUMENT, None):
            try:
                rec["title"] = self._title(self.sources.get(DOCUMENT), rec["source"])
            except Exception:
                pass
        return rec

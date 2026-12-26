"""One clean read for the next agent: proven facts, corrected lines, closest lines; never the wrong claims."""

import asyncio
import json

import pytest

from citefind.engine import CERTIFIED, DRAFT, format_handoff
from tests.test_engine_proof import Judge, setup  # noqa: F401,F811  (fixture)

TEA = "Every day she drinks morning tea before work"


def _writer_task(lib, docs, task="t1"):
    board = lib.whiteboard(task, agent="writer")
    good = board.note("She drinks morning tea every day before work", quote=TEA, source=str(docs / "diary.txt"))
    wrong = board.note("Every day she drinks evening coffee before work", quote=TEA, source=str(docs / "diary.txt"))
    rough = board.note("Maybe the train is late")
    return board, good, wrong, rough


def test_handoff_gives_proven_facts_and_leaves_wrong_claims_out(setup):  # noqa: F811
    make, docs, _, _ = setup
    lib = make(Judge())
    board, good, wrong, rough = _writer_task(lib, docs)
    assert good.state == CERTIFIED and wrong.state == DRAFT
    out = lib.handoff("t1")
    assert [r["id"] for r in out["proven"]] == [good.id]
    rec = out["proven"][0]
    for key in ("claim", "quote", "sentence", "source", "version", "verdict", "built_on"):
        assert key in rec
    assert rec["verdict"] == "certified" and rec["source"].endswith("diary.txt") and rec["built_on"] == []
    assert {x["id"] for x in out["left_out"]} == {wrong.id, rough.id}
    assert "evening coffee" not in out["text"] and "train is late" not in out["text"]
    assert "morning tea" in out["text"] and "diary.txt" in out["text"]
    assert out["text"] == board.handoff()["text"]
    json.dumps(out)  # plain JSON


def test_handoff_is_the_same_after_the_task_has_ended(setup):  # noqa: F811
    make, docs, _, _ = setup
    lib = make(Judge())
    board, *_ = _writer_task(lib, docs)
    before = lib.handoff("t1")
    board.end()
    after = lib.handoff("t1")
    for group in ("proven", "corrected", "not_proven"):
        assert [r["id"] for r in after[group]] == [r["id"] for r in before[group]]
    assert after["text"] == before["text"]


def test_withdrawing_a_fact_warns_what_was_built_on_it(setup):  # noqa: F811
    make, docs, _, _ = setup
    lib = make(Judge())
    board = lib.whiteboard("t2", agent="writer")
    parent = board.note("She drinks morning tea every day", quote=TEA, source=str(docs / "diary.txt"))
    child = board.note("The office opens at nine", quote="The office opens at nine",
                       source=str(docs / "diary.txt"), parents=[parent.id])
    grandchild = board.note("Work starts at nine", parents=[child.id])
    assert lib.get(child.id).to_dict()["built_on"] == [parent.id]
    lib.archive(parent.id, reason="wrong file")
    assert lib.get(child.id).needs_review and lib.get(grandchild.id).needs_review
    assert lib.get(child.id).state == CERTIFIED  # it rests on its own quote
    events = [e["event"] for e in lib.history(child.id)]
    assert "parent_changed" in events
    proven = lib.handoff("t2")["proven"]
    assert [r["id"] for r in proven] == [child.id] and proven[0]["needs_review"]
    assert "needs review" in lib.handoff("t2")["text"]


def test_an_unknown_or_empty_task_hands_off_nothing(setup):  # noqa: F811
    make, *_ = setup
    lib = make(Judge())
    out = lib.handoff("no-such-task")
    assert out["proven"] == out["corrected"] == out["not_proven"] == []
    assert out["text"] == "No checked notes from this task."


def test_format_handoff_lays_out_any_records_the_same_way():
    text = format_handoff({
        "proven": [{"claim": "It aired in 2001.", "quote": "It first aired on Cartoon Network in 2001.",
                    "source": "/d/Evil Con Carne.txt"}],
        "corrected": [{"sentence": "Every day she drinks morning tea before work.", "source": "/d/diary.txt"}],
        "not_proven": [{"sentence": "Goku defends the Earth against powerful villains.", "source": "/d/dbz.txt",
                        "location": "/d/dbz.txt, p. 2", "page": 2}],
    })
    assert text.splitlines() == [
        "Proven (each quote is in the file named):",
        "1. It aired in 2001. \u201cIt first aired on Cartoon Network in 2001.\u201d (Evil Con Carne.txt)",
        "Corrected (an earlier note was wrong; this is what the file says):",
        "2. \u201cEvery day she drinks morning tea before work.\u201d (diary.txt)",
        "Not proven (closest line found by meaning; check before using):",
        "3. \u201cGoku defends the Earth against powerful villains.\u201d (dbz.txt, p. 2)",
    ]


def test_the_mcp_handoff_tool_reads_a_task(config, docs):
    pytest.importorskip("mcp")
    from citefind.indexer import run_complete_index
    from citefind.mcp_server import LocalBackend, build_server

    run_complete_index([str(docs)], config=config)
    server = build_server(config, backend=LocalBackend(config), agent="writer", allow_facts=True)
    try:
        session = server.facts_session
        result = asyncio.run(server.call_tool("handoff", {}))
        content = result.content if hasattr(result, "content") else result
        if isinstance(content, tuple):
            content = content[0]
        out = json.loads(content[0].text)
        assert out["tasks"] == [session.task] and "text" in out and "note" in out
    finally:
        server.facts_session.close()
        server.facts_session.lib.close()

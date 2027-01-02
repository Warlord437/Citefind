"""2.5: a note whose source names another note, or a place in a file, is checked against the right file."""

from citefind.engine import CERTIFIED, DRAFT
from tests.test_engine_proof import Judge, setup  # noqa: F401

TEA = "Every day she drinks morning tea before work"


def _parent(lib, docs):
    p = lib.save("She drinks morning tea every day before work.", quote=TEA, source=str(docs / "diary.txt"))
    assert p.state == CERTIFIED
    return p


def test_a_source_that_names_the_parent_fact_reads_the_parents_file(setup):  # noqa: F811
    make, docs, _, _ = setup
    lib = make(Judge())
    p = _parent(lib, docs)
    child = lib.save("The trip notes say it rained on Monday.", quote="It rained on Monday", source=p.id,
                     parents=[p.id])
    assert child.state == CERTIFIED and child.source_path == p.source_path
    assert any((e.get("detail") or {}).get("source_from_fact") == p.id for e in lib.history(child.id))


def test_a_source_named_like_a_note_label_reads_the_parents_file(setup):  # noqa: F811
    make, docs, _, _ = setup
    lib = make(Judge())
    p = _parent(lib, docs)
    child = lib.save("The office opens at nine.", quote="The office opens at nine", source="n4", parents=[p.id])
    assert child.state == CERTIFIED and child.source_path == p.source_path


def test_no_source_and_a_quote_reads_the_parents_file(setup):  # noqa: F811
    make, docs, _, _ = setup
    lib = make(Judge())
    p = _parent(lib, docs)
    child = lib.save("The train leaves at ten.", quote="The train leaves at ten", parents=[p.id])
    assert child.state == CERTIFIED


def test_a_quote_that_isnt_in_the_parents_file_stays_a_draft_as_before(setup):  # noqa: F811
    make, docs, _, _ = setup
    lib = make(Judge())
    p = _parent(lib, docs)
    child = lib.save("It first aired on Cartoon Network in 2001.", quote="It first aired on Cartoon Network in 2001",
                     source="n4", parents=[p.id])
    assert child.state == DRAFT and child.verdict == "source_not_found"


def test_a_named_file_wins_over_the_parents_file(setup):  # noqa: F811
    make, docs, _, _ = setup
    lib = make(Judge())
    p = _parent(lib, docs)
    child = lib.save("It first aired on Cartoon Network in 2001.", quote="It first aired on Cartoon Network in 2001",
                     source="Evil Con Carne", parents=[p.id])
    assert child.state == CERTIFIED and child.source_path != p.source_path


def test_a_wrong_claim_built_on_a_wrong_parent_is_still_caught(setup):  # noqa: F811
    """The new route only says which file to read; the quote and claim checks run as if the agent had named it."""
    make, docs, _, _ = setup
    lib = make(Judge())
    planted = lib.save("Every day she drinks evening coffee before work.", quote=TEA, source=str(docs / "diary.txt"))
    assert planted.state == DRAFT and planted.verdict == "contradicted"
    child = lib.save("Every day she drinks evening coffee before work", quote=TEA, source=planted.id,
                     parents=[planted.id])
    assert child.state == DRAFT and child.verdict == "contradicted"
    true_child = lib.save("The office opens at nine.", quote="The office opens at nine", source="n1",
                          parents=[planted.id])
    assert true_child.state == CERTIFIED  # the same as naming diary.txt: its own quote backs it


def test_a_parent_with_no_file_lends_nothing(setup):  # noqa: F811
    make, docs, _, _ = setup
    lib = make(Judge())
    invented = lib.save("She drinks tea.", quote="She always drinks green tea at dawn", source="no such file")
    assert invented.state == DRAFT and not invented.source_path
    child = lib.save("The office opens at nine.", quote="The office opens at nine", source="n1",
                     parents=[invented.id])
    assert child.state == DRAFT and child.verdict == "source_not_found"


def test_a_file_name_with_a_line_or_page_after_it_is_found(setup):  # noqa: F811
    make, docs, _, _ = setup
    lib = make(Judge())
    for name in ("diary.txt, line 1", "diary.txt (p. 1)", "diary.txt:1"):
        fact = lib.save("It rained on Monday.", quote="It rained on Monday", source=name)
        assert fact.state == CERTIFIED, (name, fact.reason)


def test_a_borrowed_file_needs_the_agents_own_quote(setup):  # noqa: F811
    """Citefind picks no sentence from a file the agent didn't name, so a loose quote stays a draft."""
    make, docs, _, _ = setup
    lib = make(Judge())
    p = _parent(lib, docs)
    child = lib.save("The office opens at nine.", quote="the office is open from nine", source="n4", parents=[p.id])
    assert child.state == DRAFT and child.quote_by != "citefind"

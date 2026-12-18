"""Page numbers, quotes and citations: answers that point to file, page and sentence."""

import pytest

from citefind.api import SearchAPI
from citefind.config import chunk_sizes
from citefind.indexer import BFSIndexer, run_complete_index
from citefind.snippets import best_quote
from citefind.storage import create_storage
from citefind.types import format_citation


def pdf_with_pages(path, pages):
    """Write a valid PDF where pages[i] is a list of text lines on page i + 1."""
    n = len(pages)
    objects = ["<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n))
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>")
    font = 3 + 2 * n
    for lines in pages:
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                       f"/Resources << /Font << /F1 {font} 0 R >> >> /Contents {len(objects) + 2} 0 R >>")
        body = "BT /F1 10 Tf 12 TL 40 760 Td " + " ".join(f"({line}) '" for line in lines) + " ET"
        objects.append(f"<< /Length {len(body)} >>\nstream\n{body}\nendstream")
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{obj}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))
    return path


def _filler(page):
    return [f"Background paragraph {page}.{i} covers general methods and prior work." for i in range(30)]


@pytest.fixture
def paper(docs):
    pytest.importorskip("pypdfium2")
    pages = [_filler(p) for p in range(1, 7)]
    pages[4] = _filler(5)[:10] + ["The zebrafish retina regenerates after injury within three weeks."] + _filler(5)[10:]
    return pdf_with_pages(docs / "work" / "retina-paper.pdf", pages)


def test_format_citation():
    assert format_citation("/a/b/paper.pdf", 12) == "paper.pdf, p. 12"
    assert format_citation("/a/b/paper.pdf", 12, 13) == "paper.pdf, pp. 12-13"
    assert format_citation("C:\\docs\\notes.txt") == "notes.txt"


def test_best_quote_is_the_matching_sentence_word_for_word():
    text = ("We used standard methods. The zebrafish retina regenerates after injury within three weeks. "
            "Mice do not show this.")
    assert best_quote(text, "how fast does the retina regenerate") == \
        "The zebrafish retina regenerates after injury within three weeks."
    assert best_quote(text, "quantum chromodynamics") == ""


def test_pdf_chunks_know_their_page(paper):
    from citefind.config import get_config

    ix = BFSIndexer.__new__(BFSIndexer)
    ix.config = get_config()
    ix.max_pdf_pages = 500
    ix.chunk_words, ix.chunk_overlap = chunk_sizes(ix.config)
    text = ix._extract_pdf(str(paper))
    assert text.count("\f") == 5
    chunks = ix._chunk_text(text, paper, "f1")
    target = [c for c in chunks if "zebrafish" in c.text]
    assert target
    for c in target:
        # A chunk may span pages 4 and 5; the word itself must map to page 5.
        offset = c.text.split().index("zebrafish")
        page = c.page_start + sum(1 for b in (c.page_breaks or []) if b <= offset)
        assert page == 5
    assert all(c.page_start and c.page_end and c.page_start <= c.page_end for c in chunks)
    assert {c.page_start for c in chunks} == {1, 2, 3, 4, 5, 6}


def test_text_files_have_no_pages(tmp_path):
    from citefind.config import get_config

    ix = BFSIndexer.__new__(BFSIndexer)
    ix.config = get_config()
    ix.chunk_words, ix.chunk_overlap = chunk_sizes(ix.config)
    f = tmp_path / "notes.txt"
    f.write_text("x")
    chunks = ix._chunk_text("One line.\fAnother line.", f, "f1")
    assert all(c.page_start is None for c in chunks)


def test_search_returns_page_quote_and_citation(config, docs, paper):
    run_complete_index([str(docs)], config=config)
    hit = SearchAPI(config).run("zebrafish retina regenerates")["items"][0]
    assert hit.path.endswith("retina-paper.pdf")
    assert hit.page_start == 5
    assert hit.quote == "The zebrafish retina regenerates after injury within three weeks."
    assert hit.citation == "retina-paper.pdf, p. 5"


def test_old_indexes_get_page_columns(config, docs):
    """An index made before page numbers opens fine and gains the columns."""
    _, catalog = create_storage(config)
    conn = catalog.conn
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(chunks)")}
    assert {"page_start", "page_end"} <= cols
    conn.execute("PRAGMA user_version = 2")
    catalog._add_page_columns()  # running it again is harmless
    assert conn.execute("PRAGMA user_version").fetchone()[0] == catalog.SCHEMA_VERSION


def test_mcp_cite_sources(config, docs, paper):
    pytest.importorskip("mcp")
    from tests.test_mcp import _call
    from citefind.mcp_server import LocalBackend, build_server

    run_complete_index([str(docs)], config=config)
    server = build_server(config, backend=LocalBackend(config))
    found = _call(server, "cite_sources", {"question": "does the zebrafish retina regenerate", "limit": 3})
    found = found[0] if found and isinstance(found[0], list) else found
    assert found[0]["citation"] == "retina-paper.pdf, p. 5"
    assert found[0]["page"] == 5
    assert "regenerates after injury" in found[0]["quote"]


def test_quote_keeps_abbreviations_whole():
    from citefind.snippets import best_quote

    text = "Notes from Tuesday. Dr. Okafor reviewed the ECG. Bring the log next time."
    assert best_quote(text, "Dr. Okafor").startswith("Dr. Okafor reviewed the ECG.")


def test_quote_prefers_the_more_specific_word():
    from citefind.snippets import best_quote

    text = ("Your policy renews on the 15th of next month. "
            "Collision cover stays the same, with a 500 deductible. Roadside help is included.")
    assert "deductible" in best_quote(text, "what is the deductible on my car policy")

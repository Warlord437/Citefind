"""Paper details: PDF Title and Author, Zotero, author-year citations, and the papers demo."""

import json
import shutil
import sqlite3
from importlib.resources import files
from pathlib import Path

import pytest
import yaml

from citefind.api import SearchAPI
from citefind.cli import main
from citefind.indexer import run_complete_index
from citefind.metadata import author_year, clean_title, pdf_details, split_authors
from citefind.storage import create_storage
from citefind.types import format_citation, hit_brief
from citefind import zotero

PAPERS_DIR = Path(str(files("citefind").joinpath("demo_papers")))


def _papers():
    return yaml.safe_load((PAPERS_DIR / "library.yaml").read_text(encoding="utf-8"))["papers"]


def _isolate(monkeypatch):
    # The demo sets these in the process; register them so they are restored.
    for var in ("CITEFIND_STORE_PATH", "CITEFIND_QDRANT_MODE", "CITEFIND_ZOTERO_DIR"):
        monkeypatch.setenv(var, "x")
        monkeypatch.delenv(var)


# ----------------------------------------------------------------- details

def test_clean_title_drops_titles_made_by_pdf_writers():
    assert clean_title("Short Sleep and Recall") == "Short Sleep and Recall"
    for junk in ("", "untitled", "Microsoft Word - draft3.docx", "paper_final.pdf", "123", "abc"):
        assert clean_title(junk) is None


def test_split_authors():
    assert split_authors("Amara Okafor; Nils Lindqvist; Mei Chen") == ["Amara Okafor", "Nils Lindqvist", "Mei Chen"]
    assert split_authors("Rohan Mehta and Lucia Duarte") == ["Rohan Mehta", "Lucia Duarte"]
    assert split_authors("Ada Okafor, Wei Chen") == ["Ada Okafor", "Wei Chen"]
    assert split_authors("Okafor, Ada") == ["Okafor, Ada"]
    assert split_authors("admin") == []
    assert split_authors(None) == []


def test_author_year():
    assert author_year(["Amara Okafor", "Nils Lindqvist", "Mei Chen"], 2021) == "Okafor et al. 2021"
    assert author_year(["Rohan Mehta", "Lucia Duarte"], 2019) == "Mehta and Duarte 2019"
    assert author_year(["Silva, Daniela"], 2020) == "Silva 2020"
    assert author_year(["Daniela Silva"], None) is None
    assert author_year([], 2020) is None


def test_citation_uses_authors_and_year_when_known():
    assert format_citation("/p/sleep.pdf", 3, 3, ["Amara Okafor", "Mei Chen"], 2021) == "Okafor and Chen 2021, p. 3"
    assert format_citation("/p/sleep.pdf", 3, 4, ["Daniela Silva"], 2020) == "Silva 2020, pp. 3-4"
    # Without a year the file name stays, so two papers by one author never look alike.
    assert format_citation("/p/sleep.pdf", 3, None, ["Daniela Silva"], None) == "sleep.pdf, p. 3"


def test_pdf_details_never_takes_a_year_from_file_dates():
    meta = pdf_details({"Title": "A Real Title", "Author": "Ada Okafor", "CreationDate": "D:20240101"})
    assert meta == {"title": "A Real Title", "authors": ["Ada Okafor"], "year": None, "source": "pdf"}
    assert pdf_details({"Title": "untitled", "Author": "user"}) is None


# ------------------------------------------------------------------ zotero

@pytest.fixture
def library(tmp_path):
    folder = tmp_path / "Zotero"
    zotero.build_sample_library(folder, _papers(), PAPERS_DIR)
    return folder


def test_zotero_reads_items_for_stored_files(library):
    found = zotero.read_library(library)
    assert len(found) == 6
    path = library / "storage" / "DEMOPDF1" / "sleep-and-word-pair-recall.pdf"
    assert path.is_file()
    meta = zotero.lookup([str(path)], {"zotero": {"data_dir": str(library)}})[str(path)]
    assert meta["title"].startswith("Short Sleep")
    assert meta["authors"] == ["Amara Okafor", "Nils Lindqvist", "Mei Chen"]
    assert meta["year"] == 2021
    assert meta["venue"] == "Journal of Sample Sleep Research"
    assert len(zotero.attachments(library)) == 6


def test_zotero_skips_trash_and_follows_edits(library):
    db = library / "zotero.sqlite"
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO deletedItems VALUES (2, '2024-01-01')")  # the first paper's PDF
    conn.execute("UPDATE itemDataValues SET value = '2023-00-00 2023' WHERE value = '2020-00-00 2020'")
    conn.commit()
    conn.close()
    found = zotero.read_library(library)
    assert len(found) == 5
    remote = next(m for m in found.values() if m["authors"] == ["Daniela Silva"])
    assert remote["year"] == 2023


def test_zotero_linked_files_and_editors(tmp_path, library):
    linked = tmp_path / "elsewhere" / "book.pdf"
    linked.parent.mkdir()
    linked.write_bytes((PAPERS_DIR / "remote-work-and-output.pdf").read_bytes())
    conn = sqlite3.connect(library / "zotero.sqlite")
    conn.execute("INSERT INTO items (itemID, itemTypeID, key) VALUES (100, 2, 'BOOK0001')")
    conn.execute("INSERT INTO items (itemID, itemTypeID, key) VALUES (101, 3, 'BOOKPDF1')")
    conn.execute("INSERT INTO itemAttachments VALUES (101, 100, 2, 'application/pdf', ?)", (str(linked),))
    conn.execute("INSERT INTO items (itemID, itemTypeID, key) VALUES (102, 3, 'RELPDF01')")
    conn.execute("INSERT INTO itemAttachments VALUES (102, 100, 2, 'application/pdf', 'attachments:x/y.pdf')")
    conn.execute("INSERT INTO creators VALUES (900, 'Edith', 'Editor', 0)")
    conn.execute("INSERT INTO itemCreators VALUES (100, 900, 2, 0)")
    conn.commit()
    conn.close()
    meta = zotero.lookup([str(linked)], {"zotero": {"data_dir": str(library)}})[str(linked)]
    assert meta["authors"] == ["Edith Editor"]  # editors stand in when a book has no authors
    assert not any(m["path"].endswith("y.pdf") for m in zotero.read_library(library).values())


def test_zotero_can_be_turned_off(library):
    assert zotero.data_dir({"zotero": {"data_dir": str(library), "enabled": False}}) is None
    assert zotero.data_dir({"zotero": {"data_dir": str(library)}}) == library
    assert zotero.data_dir({"zotero": {"data_dir": str(library / "nope")}}) is None


# ---------------------------------------------------------------- indexing

def test_pdf_title_and_authors_are_stored_and_shown(config, tmp_path):
    pytest.importorskip("pypdfium2")
    folder = tmp_path / "docs" / "papers"
    folder.mkdir(parents=True)
    shutil.copy(PAPERS_DIR / "tree-canopy-and-street-heat.pdf", folder)
    run_complete_index([str(tmp_path / "docs")], config=config)

    hit = SearchAPI(config).run("tree canopy street temperature")["items"][0]
    assert hit.title == "Tree Canopy Cover and Afternoon Street Temperature in a Hot Dry City"
    assert hit.authors == ["Rohan Mehta", "Lucia Duarte"]
    assert hit.year is None  # no Zotero, and the PDF's dates are not used
    assert hit.citation.startswith("tree-canopy-and-street-heat.pdf, p. ")
    brief = hit_brief(hit)
    assert brief["title"] == hit.title and brief["authors"] == hit.authors


def test_zotero_gives_author_year_citations(config, library):
    pytest.importorskip("pypdfium2")
    config["zotero"] = {"data_dir": str(library)}
    run_complete_index([str(library / "storage")], config=config)
    hit = SearchAPI(config).run("recalled 23 percent fewer word pairs than students who slept seven hours")["items"][0]
    assert hit.path.endswith("sleep-and-word-pair-recall.pdf")
    assert hit.year == 2021
    assert hit.citation == "Okafor et al. 2021, p. 3"
    assert "23 percent fewer" in hit.quote


def test_old_pdfs_get_details_without_reindexing(config, tmp_path):
    pytest.importorskip("pypdfium2")
    folder = tmp_path / "docs"
    folder.mkdir()
    pdf = shutil.copy(PAPERS_DIR / "remote-work-and-output.pdf", folder)
    run_complete_index([str(folder)], config=config)
    _, catalog = create_storage(config)
    catalog.conn.execute("DELETE FROM doc_meta")  # as if indexed by an older version
    catalog.conn.commit()

    stats = run_complete_index([str(folder)], config=config)
    assert stats.files_processed == 0  # not indexed again
    assert catalog.get_doc_meta([str(pdf)])[str(pdf)]["authors"] == ["Daniela Silva"]


def test_old_catalog_gains_doc_meta(config):
    _, catalog = create_storage(config)
    conn = catalog.conn
    conn.execute("DROP TABLE doc_meta")
    conn.execute("PRAGMA user_version = 3")
    catalog._init_db()
    assert conn.execute("PRAGMA user_version").fetchone()[0] == catalog.SCHEMA_VERSION == 4
    catalog.set_doc_meta("/x/a.pdf", {"title": "A Title", "authors": ["Ada Okafor"]})
    assert catalog.get_doc_meta(["/x/a.pdf"])["/x/a.pdf"]["title"] == "A Title"


# --------------------------------------------------------------- commands

def test_papers_demo(config_file, tmp_path, capsys, monkeypatch):
    pytest.importorskip("pypdfium2")
    _isolate(monkeypatch)
    assert main(["demo", "--papers"]) == 0
    out = capsys.readouterr().out
    assert "6 sample papers" in out
    assert "invented for the demo" in out
    assert "Okafor et al. 2021, p." in out
    assert "6 of 6 questions found the right file first" in out
    assert (tmp_path / "home" / "demo" / "zotero" / "zotero.sqlite").is_file()
    assert (tmp_path / "home" / "demo" / "papers-store").exists()

    # A second run finds the files unchanged.
    assert main(["demo", "--papers", "--query", "rye and vetch"]) == 0
    out = capsys.readouterr().out
    assert "Indexed 0 new or changed files" in out
    assert "Abara and Kowalczyk 2018" in out


def test_papers_eval(config_file, tmp_path, capsys, monkeypatch):
    pytest.importorskip("pypdfium2")
    _isolate(monkeypatch)
    assert main(["eval", "--set", "papers", "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["name"] == "papers" and result["questions"] >= 12
    assert result["by_kind"]["keyword"]["found_in_k"] == 1.0


def test_zotero_command(config_file, tmp_path, library, capsys):
    pytest.importorskip("pypdfium2")
    assert main(["zotero"]) == 0  # the test config points at tmp_path / "Zotero"
    out = capsys.readouterr().out
    assert "6 attached files" in out
    assert "Indexed 6 new or changed files" in out

    assert main(["find", "cover crops soil carbon"]) == 0
    out = capsys.readouterr().out
    assert "Abara and Kowalczyk 2018. Soil Carbon After Six Years" in out

    assert main(["zotero", "--data-dir", str(tmp_path / "missing")]) == 2

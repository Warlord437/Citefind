"""PDF indexing, including many PDFs read at once by the extraction thread pool.

PDFium (pypdfium2) crashes the process with a segmentation fault when two threads
use it at the same time. Before the fix, indexing a folder with a few PDFs crashed
`citefind index` and `citefind serve --watch`.
"""

from concurrent.futures import ThreadPoolExecutor

import pytest

from citefind.indexer import BFSIndexer, run_complete_index
from citefind.storage import create_storage

pytest.importorskip("pypdfium2")


def make_pdf(path, lines, pages=3):
    """Write a small valid PDF with one line of text per entry in lines, on each page."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(pages))
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {pages} >>")
    font = 3 + 2 * pages
    for p in range(pages):
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                       f"/Resources << /Font << /F1 {font} 0 R >> >> /Contents {4 + 2 * p} 0 R >>")
        body = "BT /F1 12 Tf 14 TL 50 740 Td " + " ".join(
            f"({line} page {p}) '" for line in lines) + " ET"
        objects.append(f"<< /Length {len(body)} >>\nstream\n{body}\nendstream")
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for n, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n{obj}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))
    return path


@pytest.fixture
def pdfs(tmp_path):
    folder = tmp_path / "pdfs"
    folder.mkdir()
    for i in range(24):
        make_pdf(folder / f"report{i}.pdf",
                 [f"Quarterly report number {i}", "Revenue grew in the northern region"])
    return folder


def test_pdf_text_is_extracted(config, pdfs):
    text = BFSIndexer(config)._extract_text(str(pdfs / "report3.pdf"))
    assert "Quarterly report number 3" in text
    assert "page 2" in text


def test_many_pdfs_in_parallel_threads_do_not_crash(config, pdfs):
    indexer = BFSIndexer(config)
    files = [str(p) for p in sorted(pdfs.glob("*.pdf"))] * 4
    with ThreadPoolExecutor(max_workers=8) as pool:
        texts = list(pool.map(indexer._extract_text, files))
    assert all(t and "Revenue grew" in t for t in texts)


def test_index_folder_of_pdfs(config, pdfs):
    config["index"]["allow_exts"] = [".pdf"]
    config["index"]["extraction_workers"] = 8
    stats = run_complete_index([str(pdfs)], config=config)
    assert stats.errors == 0
    assert stats.files_processed == 24
    _, catalog = create_storage(config)
    assert catalog.get_file_stats()["total_files"] == 24


def test_model_encode_runs_one_call_at_a_time():
    import threading
    import time

    from citefind.model_loader import _serialize_encode

    class Model:
        active = 0
        overlap = False

        def encode(self, texts, **kwargs):
            Model.active += 1
            Model.overlap |= Model.active > 1
            time.sleep(0.01)
            Model.active -= 1
            return texts

    model = _serialize_encode(Model())
    threads = [threading.Thread(target=model.encode, args=(["x"],)) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not Model.overlap
    assert _serialize_encode(model) is model  # wrapping twice is a no-op


def test_embedding_device_can_be_set_from_the_environment(monkeypatch):
    from citefind.config import load_config

    monkeypatch.setenv("CITEFIND_EMBEDDING_DEVICE", "CPU")
    assert load_config()["embedding"]["device"] == "cpu"

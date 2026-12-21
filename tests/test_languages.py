"""Documents and questions in Bengali, Hindi and other scripts.

The tests' fake embedding model only reads ASCII words, so finding these
files here is the keyword search's work; meaning search across languages is
scored in CI with the multilingual model (citefind eval --set languages).
"""

import os
import time

import pytest

from citefind.api import SearchAPI
from citefind.config import chunk_salt, embedding_model_name, embedding_prefixes
from citefind.engine import CERTIFIED, Library, engine_from_config
from citefind.indexer import run_complete_index
from citefind.snippets import best_quote
from citefind.validation import sanitize_fts_query

BENGALI = ("# গবেষণার সারাংশ\n\n"
           "এই গবেষণায় কলকাতার তিনটি হাসপাতালের দুইশো রোগীকে অন্তর্ভুক্ত করা হয়েছিল। "
           "ঘুমের অভাবে স্মৃতিশক্তি আঠারো শতাংশ কমে গেছে। ফলাফল আগামী বছর প্রকাশিত হবে।\n")
HINDI = ("# वार्षिक रिपोर्ट\n\n"
         "इस अध्ययन में दिल्ली के पाँच स्कूलों के तीन सौ छात्रों को शामिल किया गया। "
         "नियमित व्यायाम से छात्रों की एकाग्रता में सुधार हुआ। अगले चरण में ग्रामीण स्कूलों को जोड़ा जाएगा।\n")
MIXED = ("# Field notes\n\n"
         "The survey team met teachers in Shantiniketan. শিক্ষকরা বলেছেন যে পাঠাগারটি প্রতিদিন খোলা থাকে। "
         "Attendance rose after the library opened.\n")


@pytest.fixture
def lang_docs(docs):
    (docs / "bn_research.md").write_text(BENGALI, encoding="utf-8")
    (docs / "hi_report.md").write_text(HINDI, encoding="utf-8")
    (docs / "mixed_notes.md").write_text(MIXED, encoding="utf-8")
    old = time.time() - 3600
    for name in ("bn_research.md", "hi_report.md", "mixed_notes.md"):
        os.utime(docs / name, (old, old))
    return docs


def _paths(result):
    return [os.path.basename(hit.path) for hit in result["items"]]


def test_keyword_search_keeps_words_in_any_script():
    assert sanitize_fts_query("ঘুমের অভাবে memory") == "ঘুমের অভাবে memory"
    assert sanitize_fts_query("नियमित व्यायाम") == "नियमित व्यायाम"
    assert sanitize_fts_query('café "東京" OR (x)') == "café 東京 x"


def test_bengali_and_hindi_questions_find_their_files(config, lang_docs):
    run_complete_index([str(lang_docs)], config=config)
    api = SearchAPI(config)
    assert _paths(api.run("ঘুমের অভাবে স্মৃতিশক্তি"))[0] == "bn_research.md"
    assert _paths(api.run("नियमित व्यायाम एकाग्रता"))[0] == "hi_report.md"
    # A question mixing English and Bengali finds the mixed file.
    assert _paths(api.run("পাঠাগারটি library attendance"))[0] == "mixed_notes.md"
    # Words of one language don't match the other.
    assert "hi_report.md" not in _paths(api.run("স্মৃতিশক্তি"))


def test_quotes_are_whole_bengali_and_hindi_sentences():
    # A short sentence comes with the next one, as in English.
    q = best_quote(BENGALI, "স্মৃতিশক্তি কমে")
    assert q == "ঘুমের অভাবে স্মৃতিশক্তি আঠারো শতাংশ কমে গেছে। ফলাফল আগামী বছর প্রকাশিত হবে।"
    assert best_quote(HINDI, "व्यायाम").startswith("नियमित व्यायाम से छात्रों की एकाग्रता में सुधार हुआ। ")


def test_fact_engine_checks_bengali_and_hindi_quotes(config, lang_docs):
    run_complete_index([str(lang_docs)], config=config)
    lib = Library(engine=engine_from_config(config))
    try:
        bn, hi = str(lang_docs / "bn_research.md"), str(lang_docs / "hi_report.md")
        f = lib.save("Sleep loss cut memory by 18%", quote="ঘুমের অভাবে স্মৃতিশক্তি আঠারো শতাংশ কমে গেছে", source=bn)
        assert f.state == CERTIFIED
        assert lib.save("x", quote="नियमित व्यायाम से छात्रों की एकाग्रता में सुधार हुआ", source=hi).state == CERTIFIED
        # A changed number is not in the file.
        assert not lib.save("x", quote="ঘুমের অভাবে স্মৃতিশক্তি বিশ শতাংশ কমে গেছে", source=bn).certified
        # Part of a word is not the word: "স্মৃতি" is inside "স্মৃতিশক্তি".
        assert not lib.save("x", quote="ঘুমের অভাবে স্মৃতি", source=bn).certified
        # A word without its vowel sign is a different word.
        assert not lib.save("x", quote="नियमित व्यायम से छात्रों की", source=hi).certified
        # A quote of mixed English and Bengali.
        mixed = str(lang_docs / "mixed_notes.md")
        assert lib.save("x", quote="Shantiniketan. শিক্ষকরা বলেছেন যে পাঠাগারটি", source=mixed).certified
    finally:
        lib.close()


def test_multilingual_model_setting():
    config = {"embedding": {"model": "multilingual"}, "index": {}}
    assert embedding_model_name(config) == "intfloat/multilingual-e5-small"
    assert embedding_prefixes(config) == ("query: ", "passage: ")
    assert embedding_prefixes({"embedding": {}}) == ("", "")
    assert embedding_prefixes({"embedding": {"model": "multilingual", "query_prefix": ""}})[0] == ""
    # Changing the model is part of each file's ID, so every file is embedded again.
    assert chunk_salt(config, "a.txt") != chunk_salt({"embedding": {}, "index": {}}, "a.txt")


def test_e5_models_get_their_prefixes(config, docs, fake_model, monkeypatch):
    seen = []
    encode = fake_model.encode

    def spy(texts, **kwargs):
        seen.extend([texts] if isinstance(texts, str) else texts)
        return encode(texts, **kwargs)

    monkeypatch.setattr(fake_model, "encode", spy)
    config["embedding"]["model"] = "multilingual"
    run_complete_index([str(docs)], config=config)
    assert seen and all(t.startswith("passage: ") for t in seen)
    seen.clear()
    SearchAPI(config).run("spaghetti")
    assert any(t == "query: spaghetti" for t in seen)


def test_short_model_names_reach_the_loader_resolved(config, docs, fake_model, monkeypatch):
    # "multilingual" must load intfloat/multilingual-e5-small, never
    # sentence-transformers/multilingual, when indexing and when searching.
    import citefind.indexer
    import citefind.retriever

    names = []

    def loader(*args, **kwargs):
        names.append(kwargs.get("model_name"))
        return fake_model

    monkeypatch.setattr(citefind.indexer, "get_embedding_model", loader)
    monkeypatch.setattr(citefind.retriever, "get_embedding_model", loader)
    config["embedding"]["model"] = "multilingual"
    run_complete_index([str(docs)], config=config)
    SearchAPI(config).run("spaghetti")
    assert names and set(names) == {"intfloat/multilingual-e5-small"}


def test_changing_the_model_reembeds_files_and_the_engine_waits(config, docs):
    run_complete_index([str(docs)], config=config)
    config["embedding"]["model"] = "multilingual"
    lib = Library(engine=engine_from_config(config))
    try:
        path = str(docs / "recipes" / "pasta.txt")
        f = lib.save("x", quote="Boil the spaghetti in salted water", source=path)
        assert not f.certified and "older version" in f.reason
        stats = run_complete_index([str(docs)], config=config)
        assert stats.files_processed >= 3
        assert lib.save("x", quote="Boil the spaghetti in salted water", source=path).certified
    finally:
        lib.close()


def test_ocr_languages_reach_tesseract(monkeypatch, tmp_path):
    import sys
    import types

    from citefind import ocr

    calls = []
    fake = types.SimpleNamespace(TesseractError=RuntimeError,
                                 image_to_string=lambda img, lang="eng": calls.append(lang) or "লেখা")
    monkeypatch.setitem(sys.modules, "pytesseract", fake)
    image = types.SimpleNamespace(open=lambda path: types.SimpleNamespace(mode="RGB"))
    monkeypatch.setitem(sys.modules, "PIL", types.SimpleNamespace(Image=image))
    monkeypatch.setitem(sys.modules, "PIL.Image", image)
    assert ocr.get_ocr_extractor("tesseract", "eng+ben+hin")(str(tmp_path / "scan.png")) == "লেখা"
    assert calls == ["eng+ben+hin"]
    assert ocr.ocr_languages(["eng", "ben"]) == ["eng", "ben"]
    assert ocr.ocr_languages("") == ["eng"]

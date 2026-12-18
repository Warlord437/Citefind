# Contributing to Citefind

Thanks for helping out. Bug reports, fixes, docs and new file-type extractors
are all welcome.

## Ground rules

- Be kind and assume good intent. Harassment of any kind is not tolerated;
  report problems to the maintainer through GitHub.
- For anything bigger than a small fix, open an issue first so we can agree on
  the approach before you spend time on it.
- Security problems go through a private report, not an issue. See
  [SECURITY.md](SECURITY.md).

## Set up a development checkout

You need Python 3.10 or newer and git.

```bash
git clone https://github.com/<your-username>/Context-Based-File-Search.git
cd Context-Based-File-Search
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

That installs the real embedding stack (sentence-transformers and PyTorch),
which you need to try the app by hand. If you only want to run the tests,
`pip install -r requirements-test.txt && pip install -e . --no-deps` is much
smaller.

## Run the checks

```bash
ruff check .     # lint
pytest           # tests (about 10 seconds, no network needed)
citefind eval # search quality score with the real model (needs the full install)
```

If your change touches search, chunking or extraction, run `citefind eval`
before and after and put both scores in the pull request. CI also runs it.
When you find a search that should work and does not, add it to
`citefind/eval_sets/samples.yaml`.

The tests swap the embedding model for a tiny deterministic fake (see
`tests/conftest.py`) and keep all data in a temporary folder, so they never
touch your real index or download anything. CI runs the same two commands on
Linux and macOS for every pull request.

## Project layout

```
citefind/          the engine
  cli.py           `citefind` command
  config.py        config loading, defaults and env overrides
  indexer.py       folder walking, text extraction, chunking, embedding
  storage.py       Qdrant (vectors) and SQLite (catalog + FTS5 keyword index)
  retriever.py     hybrid ranking (vector + BM25)
  api.py           search API with paging and caching
  browser_indexer.py, ocr.py, snippets.py, validation.py, ...
  web/             FastAPI server, GraphQL metrics and the static web UI
search/            old package name, kept for one release (python -m search.cli)
tests/             pytest suite
docs/              longer docs; docs/history holds old development notes
```

## Making a change

1. Create a branch: `git checkout -b fix/short-description`.
2. Make the change and add or update tests for it.
3. If you change a command, option or config key, update `README.md` and
   `config.yaml.example` (a test checks that every key in the example exists).
4. Add a line to `CHANGELOG.md` under **Unreleased**.
5. Run `ruff check .` and `pytest`, then open a pull request and fill in the
   template.

Keep pull requests focused. Two small PRs are easier to review than one big one.

## Adding a file type

Text extraction lives in `Indexer._extract_text` in `citefind/indexer.py`. Add a
branch for the new extension that returns plain text (or `None` if nothing
could be read), add the extension to `index.allow_exts` in the defaults if it
should be indexed out of the box, and add a test with a small sample file.
Prefer libraries with permissive licenses; anything AGPL or GPL should be an
optional extra, like PyMuPDF.

## Style

- Follow the existing code; `ruff` settings are in `pyproject.toml`.
- User-facing messages should say what went wrong and what to do about it.
- Don't log file contents. Paths are fine at debug level.

## Releases

Maintainers publish to PyPI by making a GitHub release. The steps are in
[docs/RELEASING.md](docs/RELEASING.md).

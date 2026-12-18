# Research papers, Zotero and search quality

Citefind cites the page and quotes the sentence, which makes it useful for papers. This page covers the research demo, reading paper details from Zotero, and how search quality is measured.

## The research demo

```bash
citefind demo --papers
```

This one indexes six short sample papers (PDFs) kept in a small sample Zotero
library, and answers each question with a citation and the exact sentence:

```
"plastic particles found in lake fish guts"
   1. Haugen et al. 2022, p. 2
      Microplastic Particles in the Digestive Tracts of Freshwater Fish from Three Lakes
      "Plastic particles were found in the gut of 41 percent of the fish."
```

The studies, authors and numbers in the sample papers are invented for the
demo, and each PDF says so on its first page.

On the bundled paper questions the right paper comes first every time, but
the quoted sentence holds the answer for only about three in four. Broad
questions ("how much did short sleep hurt recall") often land on a paper's
first page, its title and abstract, instead of the results page. Picking the
quote from the whole paper is the next thing to improve.

The first run downloads the embedding model (`all-MiniLM-L6-v2`, about 90 MB)
from Hugging Face. After that everything works offline.

## Zotero and paper details

If you keep papers in [Zotero](https://www.zotero.org), Citefind can index the
PDFs Zotero stores and show each result with its title, authors and year.
Citations then read `Okafor et al. 2021, p. 3` instead of a file name.

```bash
citefind zotero                          # index the PDFs in ~/Zotero/storage
citefind zotero --data-dir /path/Zotero  # a library somewhere else
citefind zotero --linked                 # also index folders of linked files
citefind find "sleep and memory consolidation"
```

- Citefind only reads `zotero.sqlite`, without locking it, so Zotero can stay
  open. It never writes to your library.
- Details are read from Zotero each time you search, so a title or author you
  fix in Zotero shows in the next search, with no re-index.
- PDFs outside Zotero still show their title and authors when the PDF itself
  records them. The year comes only from Zotero, because a PDF's own dates say
  when the file was made, not when the paper came out.
- Zotero shows its data folder under Settings > Advanced > Files and Folders.
  Set it once in `config.yaml` (`zotero.data_dir`) or in
  `CITEFIND_ZOTERO_DIR` if it is not `~/Zotero`.
- Linked files stored relative to Zotero's "linked attachment base directory"
  are skipped, because that setting is kept in Zotero's preferences, not in
  its database.

The AI tools (`search_files` and `cite_sources`) return the same title,
authors, year and citation, so an assistant can cite papers properly.

## Search quality score

`citefind eval` asks 24 questions about the sample files, each with a known
right file and answer, and reports how often the right file comes first, how
often it is in the top 5, and whether the quoted sentence holds the answer.
Questions come in three kinds: meaning (different words from the file),
keyword (an exact name or number) and detail (a fact asked in plain words).
`citefind eval --set papers` asks 15 questions about the sample research
papers and also checks that each citation gives the right page. CI runs both
with the real embedding model on every pull request, so a change that makes
search worse shows up there.

To check search on your own files, write your own questions and run them
against your index:

```yaml
# my-questions.yaml
name: my-papers
questions:
  - q: does the zebrafish retina regenerate
    file: retina-paper.pdf   # file name, or the end of its path
    answer: regenerates      # optional: text the quote should contain
    page: 5                  # optional: the page it should cite
```

```bash
citefind eval --questions my-questions.yaml
```

`--json` prints every answer, and `--min-found 0.8` exits with an error when
fewer than 80% of questions find the right file in the top 5.

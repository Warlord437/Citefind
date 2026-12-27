# Performance Notes

What the code does to keep indexing and search fast, and the settings that
control it. Only measured numbers are given; see the performance table in
[ARCHITECTURE.md](ARCHITECTURE.md#performance-characteristics) for those.

## Indexing

### Where the time goes
On long PDFs almost all of the time is spent making search vectors, not
reading the files. Indexing 12 PDFs of 150 pages each (4,408 passages) on a
4-core CPU took 60 seconds: 1.2 s reading the PDFs, 55 s making vectors and
3 s writing them. So the settings below are about the vectors.

### Text already indexed is not embedded again
- Every passage's vector is stored with a key made from its text and the model
  settings (`chunks.vector_key`). Before a file is embedded, passages whose
  text is already in the index take their vector from there.
- Editing one page of a long PDF re-embeds only the passages that changed.
  In the test above, re-indexing after changing one page of a 150-page PDF
  took 0.8 s instead of 5.0 s (3 passages embedded instead of 366).
- A copy of a folder you already indexed, or the same document saved under
  two names, costs almost nothing to index: a copy of the 12 PDFs took 6 s
  instead of 63 s.
- The same passage appearing twice in one batch is embedded once.
- Files whose size and modified time did not change are skipped entirely, as
  before.

### Chunks are embedded in batches
- Chunks from several files are embedded together once 64 are waiting
  (`index.embed_accumulate_batch`). It was 512, which made each file wait for
  others before it became searchable without being faster: on CPU, batch
  sizes from 16 to 128 ran at the same speed.
- The model is called with 32 texts at a time (`index.embed_batch`). Between
  batches, a search that is waiting can use the model, so searches stay quick
  while indexing runs.
- Vectors are written 2000 at a time (`index.upsert_batch`).

### Progress per file
- The web UI shows how many passages of the current batch have their vectors,
  and the last few files finished with their passage count and time. The
  terminal prints a line for each file that took two seconds or more, so a
  slow file is easy to spot.

### Graphics card
- `embedding.device: auto` (the default) uses the Apple GPU (MPS) on a Mac
  and CUDA on NVIDIA cards, which is usually several times faster than the
  CPU. `CITEFIND_EMBEDDING_DEVICE=cpu` forces the CPU.

### Optional 8-bit model on CPU
- `embedding.quantize: true` (or `CITEFIND_EMBEDDING_QUANTIZE=1`) runs the
  model with 8-bit weights when it runs on the CPU. In the test above the
  first index took 51 s instead of 60 s, and the model alone ran about 1.5
  times faster. It does nothing on a GPU.
- 8-bit vectors are slightly less exact. Vectors made with and without it are
  kept apart, so files indexed before keep their vectors until they change.
  It applies to the PyTorch backend only.
  Run `citefind eval` before and after if search quality matters to you.

### ONNX Runtime by default
- Since 2.4.0 the base install runs the search model on ONNX Runtime, with no
  PyTorch. With `citefind[gpu]` installed, PyTorch is used instead.
- `embedding.backend` picks one: `auto`, `onnx` or `torch`. The vectors are the
  same to within rounding.

## Search

### Vectors kept in memory
- In embedded mode, vectors are also kept in memory and searched with numpy
  (about 3 ms at 58,000 chunks, against 80 to 170 ms for embedded Qdrant).
  `qdrant.memory_index: false` turns this off.

### Text found by rowid
- Each chunk's text row shares the chunk's rowid, so a snippet is one lookup
  instead of a scan. Older indexes are upgraded once at startup.

### Fewer database round trips
- Chunk metadata and text for all candidates are fetched in two queries
  (`chunks_meta_and_text_batch()`), not one query per chunk.

### Vector and keyword search side by side
- With `search.parallel_search: true` (the default), the vector search runs in
  a worker thread while the keyword search runs.

### Search breadth
- `search.vec_k: 150`, `search.lex_k: 100` and `search.merge_k: 200` set how
  many candidates each side returns before they are merged.

### Query expansion off by default
- `search.expand_query: false` skips the WordNet synonym lookup.

### Query vectors cached
- Recent query vectors are cached, so repeating a search skips the model.

## Folder labels in the web UI (optional, with Ollama)

- Common folder names (Documents, Downloads, Desktop, Code, PDFs) get a label
  without asking the model.
- Other folders send a short prompt with a 200 character snippet, and the
  model's answer is capped at 10 tokens.
- `llm.timeout_seconds: 15` stops a slow model from holding up the page.

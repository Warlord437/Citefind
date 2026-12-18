# Performance Notes

What the code does to keep indexing and search fast, and the settings that
control it. Only measured numbers are given; see the performance table in
[ARCHITECTURE.md](ARCHITECTURE.md#performance-characteristics) for those.

## Indexing

### Chunks are embedded in batches
- Chunks from several files are collected and embedded together once 512 are
  waiting (`index.embed_accumulate_batch`), instead of one small batch per file.
- The model is called with 32 texts at a time (`index.embed_batch`). Between
  batches, a search that is waiting can use the model, so searches stay quick
  while indexing runs.
- Vectors are written 2000 at a time (`index.upsert_batch`).

### Optional ONNX backend
- `embedding.use_onnx: true` in `config.yaml`, after
  `pip install sentence-transformers[onnx]`.
- ONNX is often faster on CPU. We have not measured it for this project, so
  try it on your machine and compare search times.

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

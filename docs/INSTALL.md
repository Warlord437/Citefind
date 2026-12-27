# Installation

The short version is `pip install citefind`. This page adds platform notes
and optional pieces.

## Requirements

- Python 3.10 or newer
- About 330 MB of disk for Citefind and its packages, and 90 MB for the search
  model, plus the index (roughly the size of the extracted text, times two).
  PyTorch isn't part of the base install. The claim check adds it, with a
  1.7 GB model
- Internet access once, to download the embedding model

Docker and a Qdrant server are optional.

## Install

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install citefind               # add extras like: pip install "citefind[ocr,rtf]"
citefind --version
```

To work on the code, clone the repo and run `pip install -e ".[dev]"` instead.
From a clone, `./install.sh` installs it and links `citefind` into `~/.local/bin`.
Set `CITEFIND_EXTRAS=ocr,rtf` to install extras with it.

### macOS

```bash
brew install python@3.12
brew install tesseract            # only for OCR
```

Search runs on the CPU by default. On Apple Silicon, `pip install "citefind[gpu]"`
adds PyTorch, and the search model then uses the GPU (MPS).

### Ubuntu / Debian

```bash
sudo apt install python3 python3-venv python3-pip
sudo apt install tesseract-ocr    # only for OCR
```

Opening files from the web UI uses `xdg-open`.

### Windows

Install Python from python.org (tick "Add to PATH"), then follow the install
steps above in PowerShell using `.venv\Scripts\activate`. For OCR, install
Tesseract and make sure `tesseract.exe` is on your PATH.

### The claim check on Linux without the CUDA libraries

`citefind setup` installs PyTorch's CPU build for you. By hand:

```bash
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install "citefind[claim-check]"
```

## Optional: Qdrant server

```bash
docker compose up -d     # Qdrant on 127.0.0.1:6333
```

Citefind finds it automatically (`qdrant.mode: auto`). Use a server when you
want the web UI and command-line indexing to run at the same time.

## Optional: Ollama labels for the 3D view

Install [Ollama](https://ollama.com), pull a small model
(`ollama pull llama3.2:3b`), `pip install "citefind[ai-labels]"` and set
`llm.use_ollama: true` in your config.

## Optional: the claim check for facts

`citefind setup` adds it and turns it on. By hand, `pip install "citefind[claim-check]"` adds the model that keeps a fact a draft
when its source contradicts it (the tokenizer packages the model needs, plus
about 1.7 GB the first time it runs, cached by Hugging Face). Turn it on with
`engine.claim_check: contradiction` (or `on`) in your config. See
[ENGINE.md](ENGINE.md).

## Uninstall

Delete the checkout (or `~/.citefind/app` if you used `install.sh`), the
`~/.local/bin/citefind` link, and the index in `~/.citefind/store` (or
`store/` next to your config file). The embedding model is cached by Hugging
Face in `~/.cache/huggingface`.

## Moving from local-agent

Citefind is the new name of `local-agent`. Updating keeps everything you had:

- **Command**: `local-agent` still runs and prints a short note. Use `citefind`
  instead; the old command goes away in the next release.
- **Your index and settings**: if `~/.local-agent` exists and `~/.citefind`
  does not, Citefind keeps using `~/.local-agent`, so nothing is re-indexed.
- **Environment variables**: `LA_*` names still work, and `CITEFIND_*` names
  win when both are set. `LOCAL_AGENT_HOME` and `LOCAL_AGENT_CONFIG` still work
  too.
- **AI apps**: a Claude Desktop or Cursor entry made by `local-agent connect`
  keeps working. Run `citefind connect claude-desktop --write` once and it
  replaces the old entry with a `citefind` one.
- **Python code**: the package is now `citefind`. The old `search` package
  is kept only so `python -m search.cli`, which older AI app entries run,
  still starts.

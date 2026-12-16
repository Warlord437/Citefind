# Installation

The short version is in the [README](../README.md#quick-start). This page adds
platform notes and optional pieces.

## Requirements

- Python 3.10 or newer
- About 1.5 GB of disk for PyTorch and the embedding model, plus the index
  (roughly the size of the extracted text, times two)
- Internet access once, to download the embedding model

Docker and a Qdrant server are optional.

## Install

```bash
git clone https://github.com/Warlord437/Context-Based-File-Search.git
cd Context-Based-File-Search
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e .                   # add extras like: pip install -e ".[ocr,rtf]"
local-agent --version
```

`./install.sh` does the same and links `local-agent` into `~/.local/bin`.
Set `LOCAL_AGENT_EXTRAS=ocr,rtf` to install extras with it.

### macOS

```bash
brew install python@3.12
brew install tesseract            # only for OCR
```

On Apple Silicon, embeddings use the GPU (MPS) automatically when PyTorch
supports it.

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

### CPU-only PyTorch (smaller download on Linux)

```bash
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -e .
```

## Optional: Qdrant server

```bash
docker compose up -d     # Qdrant on 127.0.0.1:6333
```

Local-Agent finds it automatically (`qdrant.mode: auto`). Use a server when you
want the web UI and command-line indexing to run at the same time.

## Optional: Ollama labels for the 3D view

Install [Ollama](https://ollama.com), pull a small model
(`ollama pull llama3.2:3b`), `pip install -e ".[ai-labels]"` and set
`llm.use_ollama: true` in your config.

## Uninstall

Delete the checkout (or `~/.local-agent/app` if you used `install.sh`), the
`~/.local/bin/local-agent` link, and the index in `~/.local-agent/store` (or
`store/` next to your config file). The embedding model is cached by Hugging
Face in `~/.cache/huggingface`.

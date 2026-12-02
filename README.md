# Mini Second Brain

> **Languages:** **English** | [Italiano](README.it.md)

A 100% local, privacy-first personal knowledge base and hybrid RAG (Retrieval-Augmented Generation) workspace for your documents. Powered by **FastAPI**, **SQLite FTS5 (BM25)**, vector embeddings, and local GGUF models via **llama.cpp (`llama-server`)** — zero cloud API keys, zero data leaving your machine.

---

## Features

- **100% Offline & Private:** Runs locally on CPU or GPU via `llama-server` with no external API calls.
- **Hybrid RAG with Reciprocal Rank Fusion (RRF):** Combines exact lexical search (SQLite FTS5 + BM25) with semantic vector embeddings (`Qwen3-Embedding-0.6B-Q8_0.gguf` or fallback).
- **Rich Document Ingestion:** Supports `.pdf`, `.docx`, `.doc`, `.txt`, `.md`, `.html`, and `.csv` via drag-and-drop upload or watched `input/` folder.
- **Modern Web Workspace:** FastAPI + responsive HTML5/CSS3 UI with Knowledge Graph view, verified source citations, Markdown rendering, and PDF research report export.
- **Cross-Platform & Windows Portable Builder:** One-click Linux launcher (`run_linux.sh`) plus a built-in builder (`build_windows_portable.py`) that generates a zero-install Windows x64 Portable bundle (`Start_Second_Brain.bat` / `Stop_Second_Brain.bat`).

---

## Quick Downloads (Latest Release)

- **English Manual (PDF):** [Manual_EN.pdf](https://github.com/Castore1977/mini-second-brain/releases/latest/download/Manual_EN.pdf)
- **Manuale Italiano (PDF):** [Manuale_IT.pdf](https://github.com/Castore1977/mini-second-brain/releases/latest/download/Manuale_IT.pdf)
- **Source Archive:** [All Releases](https://github.com/Castore1977/mini-second-brain/releases/latest)

---

## Quick Start (Linux)

```bash
git clone https://github.com/Castore1977/mini-second-brain.git
cd mini-second-brain
./install.sh
./run_linux.sh
```

`run_linux.sh` automatically activates `.venv`, starts `llama-server` for chat (`:8081`) and embeddings (`:8082`) if local GGUF models are available in `~/LLM/GGUF` or `./models/`, launches the FastAPI server at `http://127.0.0.1:8765`, and opens the app in a dedicated browser window.

---

## Documentation

- [Installation Guide (Linux, Windows Portable & macOS)](docs/en/installation.md)
- [User Guide & Windows Portable Builder](docs/en/user-guide.md)

---

## Running Tests

```bash
.venv/bin/pytest -v
```

---

## License

Licensed under the [GNU General Public License v3.0 or later](LICENSE).

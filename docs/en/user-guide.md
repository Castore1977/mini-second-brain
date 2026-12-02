# User Guide

## Indexing Your Documents

1. Drop files (`.pdf`, `.docx`, `.doc`, `.txt`, `.md`, `.html`, `.csv`) into the `input/` folder, or upload them directly via drag-and-drop in the web interface (`http://127.0.0.1:8765`).
2. Click **"Indicizza Documenti"** (Index Documents) in the dashboard — or let the background folder watcher process new files automatically.
3. Processed notes, raw text snapshots, and the hybrid SQLite database are stored locally in:
   - `processed/notes/` — structured Markdown notes
   - `processed/raw/` — raw extracted text
   - `processed/index/brain.db` — SQLite FTS5 + vector embeddings index
   - `processed/exports/` — exported PDF research reports

---

## Hybrid RAG Chat & Citations

- Ask questions in natural language from the web UI.
- Mini Second Brain runs **Reciprocal Rank Fusion (RRF)** combining:
  - **Lexical search (FTS5 / BM25)** for exact terms, codes, dates, and acronyms.
  - **Semantic search (GGUF embeddings)** for concepts and synonyms.
- Every answer cites the source documents and passages used.
- You can export any research answer to a formatted PDF stored in `processed/exports/`.

---

## Building the Windows Portable Bundle (from Linux)

Mini Second Brain includes `build_windows_portable.py` to assemble a standalone Windows x64 folder containing Python 3.11 Embeddable, dependencies, `llama-server.exe`, and your chosen local GGUF models:

```bash
# Check requirements and estimate bundle size (no changes)
python3 build_windows_portable.py --check-only

# Build bundle (default output: ~/Builds/Mini_Second_Brain_Windows_Portable)
python3 build_windows_portable.py --model-choice qwen3-4b

# Build bundle and compress as a ZIP archive
python3 build_windows_portable.py --model-choice qwen3-4b --zip
```

> **Tip:** Set `SECOND_BRAIN_MODELS_DIR` if your local GGUF files are stored outside `~/LLM/GGUF`.

---

## Environment Variables Reference

| Variable | Default | Description |
| :--- | :--- | :--- |
| `SECOND_BRAIN_MODELS_DIR` | `~/LLM/GGUF` | Directory containing local GGUF models |
| `SECOND_BRAIN_CHAT_MODEL` | `Qwen3-4B-Q4_K_M.gguf` | Preferred chat GGUF filename or path |
| `SECOND_BRAIN_EMBED_MODEL` | `Qwen3-Embedding-0.6B-Q8_0.gguf` | Preferred embedding GGUF filename or path |
| `SECOND_BRAIN_LLM_URL` | `http://127.0.0.1:8081` | Chat `llama-server` base URL |
| `SECOND_BRAIN_EMBED_URL` | `http://127.0.0.1:8082` | Embedding `llama-server` base URL |
| `SECOND_BRAIN_PORT` | `8765` | FastAPI web UI port |
| `LLAMA_SERVER_BIN` | auto-detected | Explicit path to `llama-server` binary |

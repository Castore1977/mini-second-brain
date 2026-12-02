# Guida all'Uso

## Indicizzare i Documenti

1. Inserisci i file (`.pdf`, `.docx`, `.doc`, `.txt`, `.md`, `.html`, `.csv`) nella cartella `input/`, oppure caricali direttamente tramite drag & drop dalla dashboard web (`http://127.0.0.1:8765`).
2. Clicca su **"Indicizza Documenti"** nella dashboard (oppure lascia che il watcher in background elabori automaticamente i nuovi file).
3. Le note strutturate, i testi estratti e il database ibrido vengono salvati localmente in:
   - `processed/notes/` — note Markdown strutturate
   - `processed/raw/` — snapshot testuali grezzi
   - `processed/index/brain.db` — indice SQLite FTS5 + embeddings vettoriali
   - `processed/exports/` — report di ricerca esportati in PDF

---

## Chat RAG Ibrida e Citazioni

- Poni domande in linguaggio naturale dall'interfaccia web.
- Mini Second Brain combina i risultati con **Reciprocal Rank Fusion (RRF)**:
  - **Ricerca lessicale (FTS5 / BM25)** per parole chiave esatte, codici, date e acronimi.
  - **Ricerca semantica (Embeddings GGUF)** per concetti e sinonimi.
- Ogni risposta cita i documenti e i passaggi utilizzati come fonte.
- Puoi esportare qualsiasi risposta di ricerca in formato PDF dentro `processed/exports/`.

---

## Creare il Pacchetto Windows Portable da Linux

Lo script `build_windows_portable.py` assembla automaticamente una cartella autonoma Windows x64 con Python 3.11 Embeddable, dipendenze, `llama-server.exe` e i tuoi modelli GGUF locali:

```bash
# Verifica requisiti e stima dimensioni (senza modifiche)
python3 build_windows_portable.py --check-only

# Crea il pacchetto (output predefinito: ~/Builds/Mini_Second_Brain_Windows_Portable)
python3 build_windows_portable.py --model-choice qwen3-4b

# Crea il pacchetto con archivio ZIP compresso
python3 build_windows_portable.py --model-choice qwen3-4b --zip
```

> **Suggerimento:** Imposta `SECOND_BRAIN_MODELS_DIR` se i tuoi file GGUF si trovano fuori da `~/LLM/GGUF`.

---

## Variabili d'Ambiente

| Variabile | Predefinito | Descrizione |
| :--- | :--- | :--- |
| `SECOND_BRAIN_MODELS_DIR` | `~/LLM/GGUF` | Cartella contenente i modelli GGUF locali |
| `SECOND_BRAIN_CHAT_MODEL` | `Qwen3-4B-Q4_K_M.gguf` | Nome file o percorso del modello GGUF chat |
| `SECOND_BRAIN_EMBED_MODEL` | `Qwen3-Embedding-0.6B-Q8_0.gguf` | Nome file o percorso del modello GGUF embedding |
| `SECOND_BRAIN_LLM_URL` | `http://127.0.0.1:8081` | URL base di `llama-server` chat |
| `SECOND_BRAIN_EMBED_URL` | `http://127.0.0.1:8082` | URL base di `llama-server` embedding |
| `SECOND_BRAIN_PORT` | `8765` | Porta dell'interfaccia web FastAPI |
| `LLAMA_SERVER_BIN` | rilevato da `PATH` | Percorso esplicito al binario `llama-server` |

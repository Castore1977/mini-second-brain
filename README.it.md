# Mini Second Brain

> **Lingue:** [English](README.md) | **Italiano**

Un sistema personale di gestione della conoscenza e RAG ibrido (Retrieval-Augmented Generation) **100% locale e privato** per i tuoi documenti. Basato su **FastAPI**, **SQLite FTS5 (BM25)**, embeddings vettoriali e modelli GGUF locali tramite **llama.cpp (`llama-server`)** — nessuna chiave API cloud, nessun dato inviato all'esterno.

---

## Funzionalità Principali

- **100% Offline e Privato:** Gira localmente su CPU o GPU tramite `llama-server` senza alcuna chiamata a server terzi.
- **RAG Ibrido con Reciprocal Rank Fusion (RRF):** Combina ricerca lessicale esatta (SQLite FTS5 + BM25) e ricerca semantica vettoriale (`Qwen3-Embedding-0.6B-Q8_0.gguf` o fallback).
- **Supporto Documentale Completo:** Indicizza `.pdf`, `.docx`, `.doc`, `.txt`, `.md`, `.html` e `.csv` tramite drag & drop dall'interfaccia web o cartella `input/`.
- **Interfaccia Web Moderna:** UI FastAPI + HTML5/CSS3 con grafo della conoscenza, citazioni verificate delle fonti, rendering Markdown ed esportazione in PDF dei report di ricerca.
- **Dual-Platform & Builder Windows Portable:** Launcher Linux "one-click" (`run_linux.sh`) e script `build_windows_portable.py` per generare un pacchetto Windows x64 Portable "zero-install" (`Start_Second_Brain.bat` / `Stop_Second_Brain.bat`).

---

## Download Rapidi (Ultima Release)

- **Manuale Italiano (PDF):** [Manuale_IT.pdf](https://github.com/Castore1977/mini-second-brain/releases/latest/download/Manuale_IT.pdf)
- **English Manual (PDF):** [Manual_EN.pdf](https://github.com/Castore1977/mini-second-brain/releases/latest/download/Manual_EN.pdf)
- **Archivio Sorgenti:** [Tutte le Release](https://github.com/Castore1977/mini-second-brain/releases/latest)

---

## Avvio Rapido (Linux)

```bash
git clone https://github.com/Castore1977/mini-second-brain.git
cd mini-second-brain
./install.sh
./run_linux.sh
```

Lo script `run_linux.sh` attiva `.venv`, avvia automaticamente `llama-server` per chat (`:8081`) ed embeddings (`:8082`) usando i modelli GGUF presenti in `~/LLM/GGUF` o `./models/`, avvia il server FastAPI su `http://127.0.0.1:8765` e apre l'app in una finestra dedicata del browser.

---

## Documentazione

- [Guida all'Installazione (Linux, Windows Portable e macOS)](docs/it/installazione.md)
- [Guida all'Uso e Creazione Pacchetto Windows Portable](docs/it/guida-uso.md)

---

## Esecuzione dei Test

```bash
.venv/bin/pytest -v
```

---

## Licenza

Rilasciato sotto licenza [GNU General Public License v3.0 o successiva](LICENSE).

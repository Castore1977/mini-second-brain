# Guida all'Installazione

## Prerequisiti

- **Python 3.10+** (con `venv` e `pip`)
- **`llama-server`** di [llama.cpp](https://github.com/ggml-org/llama.cpp) installato nel `PATH`
- **Modelli GGUF locali** salvati in `~/LLM/GGUF/` (oppure in `./models/`, o in una cartella personalizzata tramite `SECOND_BRAIN_MODELS_DIR`):
  - **Modello Chat (consigliato):** `Qwen3-4B-Q4_K_M.gguf` (in alternativa `Llama-3.2-3B-Instruct-Q4_K_M.gguf` o `Mistral-7B-Instruct-v0.3-Q4_K_M.gguf`)
  - **Modello Embedding (consigliato):** `Qwen3-Embedding-0.6B-Q8_0.gguf`

---

## Linux (Piattaforma Principale)

1. Clona il repository ed esegui l'installer:
   ```bash
   git clone https://github.com/Castore1977/mini-second-brain.git
   cd mini-second-brain
   ./install.sh
   ```
2. *(Opzionale)* Copia `.env.example` in `.env` oppure esporta le variabili d'ambiente se i modelli GGUF si trovano fuori da `~/LLM/GGUF`:
   ```bash
   export SECOND_BRAIN_MODELS_DIR="/percorso/ai/tuoi/gguf"
   ```
3. Avvia Mini Second Brain:
   ```bash
   ./run_linux.sh
   ```
4. Premi `Ctrl+C` nel terminale per arrestare in modo pulito FastAPI e le istanze di `llama-server` avviate dallo script.

### Disinstallazione (Linux)

```bash
./uninstall.sh
```
Rimuove `.venv` e `__pycache__` senza toccare i tuoi documenti personali o il database in `input/` e `processed/`.

---

## Windows (Portable Zero-Install o Python Nativo)

### Opzione A: Pacchetto Windows Portable (Consigliata)
Genera il pacchetto autonomo da Linux con `build_windows_portable.py` (vedi [Guida all'Uso](guida-uso.md)), copialo su qualsiasi PC Windows 10/11 o chiavetta USB e fai doppio clic su `Start_Second_Brain.bat`. Per arrestare tutto, fai doppio clic su `Stop_Second_Brain.bat`.

### Opzione B: Python Nativo su Windows
```powershell
git clone https://github.com/Castore1977/mini-second-brain.git
cd mini-second-brain
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8765
```
Avvia separatamente `llama-server.exe` sulla porta `8081` (chat) e `8082` (embeddings con `--embedding`).

---

## macOS

```bash
git clone https://github.com/Castore1977/mini-second-brain.git
cd mini-second-brain
brew install llama.cpp
./install.sh
./run_linux.sh
```
`run_linux.sh` rileva automaticamente macOS e apre l'interfaccia nel browser predefinito tramite `open`.

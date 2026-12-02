# Installation Guide

## Prerequisites

- **Python 3.10+** (with `venv` and `pip`)
- **`llama-server`** from [llama.cpp](https://github.com/ggml-org/llama.cpp) installed in your `PATH`
- **Local GGUF Models** placed in `~/LLM/GGUF/` (or `./models/`, or a custom folder set via `SECOND_BRAIN_MODELS_DIR`):
  - **Chat model (recommended):** `Qwen3-4B-Q4_K_M.gguf` (or `Llama-3.2-3B-Instruct-Q4_K_M.gguf` / `Mistral-7B-Instruct-v0.3-Q4_K_M.gguf`)
  - **Embedding model (recommended):** `Qwen3-Embedding-0.6B-Q8_0.gguf`

---

## Linux (Primary Platform)

1. Clone the repository and run the installer:
   ```bash
   git clone https://github.com/Castore1977/mini-second-brain.git
   cd mini-second-brain
   ./install.sh
   ```
2. (Optional) Copy `.env.example` to `.env` or export environment variables if your GGUF models are stored outside `~/LLM/GGUF`:
   ```bash
   export SECOND_BRAIN_MODELS_DIR="/path/to/your/gguf"
   ```
3. Launch Mini Second Brain:
   ```bash
   ./run_linux.sh
   ```
4. Press `Ctrl+C` in the terminal to cleanly stop FastAPI and any `llama-server` instances launched by the script.

### Uninstall (Linux)

```bash
./uninstall.sh
```
This removes `.venv` and `__pycache__` without deleting your personal documents or database in `input/` and `processed/`.

---

## Windows (Portable Zero-Install or Native Python)

### Option A: Windows Portable Bundle (Recommended)
Generate a self-contained portable folder from Linux using `build_windows_portable.py` (see [User Guide](user-guide.md)), copy it to any Windows 10/11 PC or USB drive, and double-click `Start_Second_Brain.bat`. Double-click `Stop_Second_Brain.bat` to stop all services.

### Option B: Native Windows Python
```powershell
git clone https://github.com/Castore1977/mini-second-brain.git
cd mini-second-brain
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8765
```
Start `llama-server.exe` separately on port `8081` (chat) and `8082` (embeddings with `--embedding`).

---

## macOS

```bash
git clone https://github.com/Castore1977/mini-second-brain.git
cd mini-second-brain
brew install llama.cpp
./install.sh
./run_linux.sh
```
`run_linux.sh` automatically falls back to `open` on macOS to launch your default browser.

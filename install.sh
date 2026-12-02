#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$SCRIPT_DIR/.venv"

echo "=== Mini Second Brain — Installer ==="

if ! command -v python3 >/dev/null 2>&1; then
    echo "Error: python3 is required (Python 3.10+)." >&2
    exit 1
fi

if [[ ! -d "$VENV_DIR" ]]; then
    echo "[1/3] Creating virtual environment in $VENV_DIR..."
    python3 -m venv "$VENV_DIR"
else
    echo "[1/3] Virtual environment already exists in $VENV_DIR."
fi

echo "[2/3] Installing Python dependencies..."
"$VENV_DIR/bin/python" -m pip install --upgrade pip >/dev/null
"$VENV_DIR/bin/pip" install -r "$SCRIPT_DIR/requirements.txt"

echo "[3/3] Setting executable permissions..."
chmod +x "$SCRIPT_DIR/run_linux.sh" "$SCRIPT_DIR/build_windows_portable.py" "$SCRIPT_DIR/uninstall.sh"

echo ""
echo "Installation complete!"
if ! command -v llama-server >/dev/null 2>&1; then
    echo "Note: 'llama-server' (from llama.cpp) was not found in PATH."
    echo "      Install llama.cpp and place GGUF models in ~/LLM/GGUF or ./models/"
fi
echo "Run ./run_linux.sh to launch Mini Second Brain."

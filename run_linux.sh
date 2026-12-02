#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────
# run_linux.sh  –  Launcher "one-click" per Mini Second Brain su Linux
#                 Avvia llama-server (se serve) + FastAPI + apre il browser
# ──────────────────────────────────────────────────────────────────────
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LLAMA_SERVER_BIN="${LLAMA_SERVER_BIN:-$(command -v llama-server || echo /usr/bin/llama-server)}"
MODELS_DIR="${SECOND_BRAIN_MODELS_DIR:-$HOME/LLM/GGUF}"
HEALTH_URL="${SECOND_BRAIN_LLM_URL:-http://127.0.0.1:8081}/health"
EMBED_URL="${SECOND_BRAIN_EMBED_URL:-http://127.0.0.1:8082}"
FASTAPI_PORT="${SECOND_BRAIN_PORT:-8765}"
VENV_DIR="$SCRIPT_DIR/.venv"

# ── PID tracking per cleanup pulito ───────────────────────────────────
LLAMA_PIDS=()
UVICORN_PID=""

cleanup() {
    echo ""
    echo "🧹 Arresto in corso..."
    # Ferma uvicorn
    if [[ -n "$UVICORN_PID" ]] && kill -0 "$UVICORN_PID" 2>/dev/null; then
        echo "  → Stop FastAPI (PID $UVICORN_PID)..."
        kill "$UVICORN_PID" 2>/dev/null || true
        wait "$UVICORN_PID" 2>/dev/null || true
    fi
    # Ferma tutti i llama-server figli
    for pid in "${LLAMA_PIDS[@]}"; do
        if kill -0 "$pid" 2>/dev/null; then
            echo "  → Stop llama-server (PID $pid)..."
            kill "$pid" 2>/dev/null || true
        fi
    done
    # Pulizia eventuale su porta 8081/8082 se i processi non rispondono
    sleep 1
    for pid in "${LLAMA_PIDS[@]}"; do
        if kill -0 "$pid" 2>/dev/null; then
            echo "  → Kill force llama-server (PID $pid)..."
            kill -9 "$pid" 2>/dev/null || true
        fi
    done
    wait 2>/dev/null || true
    echo "✅ Tutto arrestato."
}

trap cleanup EXIT INT TERM

# ── 1. Verifica / crea virtualenv ────────────────────────────────────
if [[ ! -d "$VENV_DIR" ]]; then
    echo "📦 Creazione virtualenv..."
    python3 -m venv "$VENV_DIR" --system-site-packages=false
fi

# Attiva il virtualenv (se esiste)
if [[ -f "$VENV_DIR/bin/activate" ]]; then
    source "$VENV_DIR/bin/activate"
else
    echo "⚠️  Virtualenv incompleto in $VENV_DIR – uso Python di sistema."
fi

# ── 2. Controlla / avvia llama-server (porta 8081) ───────────────────
check_health() {
    local url="$1"
    curl -sf --max-time 3 "$url" >/dev/null 2>&1
}

start_llama_server_bg() {
    local model_path="$1"
    local port="$2"
    shift 2
    local extra_args=("$@")

    if [[ ! -f "$model_path" ]]; then
        echo "⚠️  Modello non trovato: $model_path"
        return 1
    fi

    echo "🦙 Avvio llama-server su porta $port → $(basename "$model_path")..."
    nohup "$LLAMA_SERVER_BIN" \
        --model "$model_path" \
        --host 127.0.0.1 \
        --port "$port" \
        --ctx-size 8192 \
        --batch-size 1024 \
        --ubatch-size 512 \
        "${extra_args[@]}" \
        &>/tmp/llama-server-${port}.log &
    LLAMA_PIDS+=($!)
    echo "   PID: ${LLAMA_PIDS[-1]}"
}

wait_llama_health() {
    local port="$1"
    local label="$2"
    local i=0
    while (( i < 60 )); do
        if check_health "http://127.0.0.1:${port}/health"; then
            echo "   ✅ $label su :$port attivo."
            return 0
        fi
        sleep 0.5
        ((i++))
    done
    echo "⚠️  $label (:$port) non ha risposto in 30 s – controllo il log:"
    tail -15 /tmp/llama-server-${port}.log || true
    return 1
}

STARTED_CHAT=0
STARTED_EMBED=0

if ! check_health "$HEALTH_URL"; then
    # Usa Qwen3-4B di default (più leggero) se disponibile, altrimenti cerca un modello chat
    CHAT_MODEL="${SCRIPT_DIR}/runtime/models/Qwen3-4B-Q4_K_M.gguf"
    if [[ ! -f "$CHAT_MODEL" ]]; then
        for candidate in \
            "${SECOND_BRAIN_CHAT_MODEL:-}" \
            "${MODELS_DIR}/Qwen3-4B-Q4_K_M.gguf" \
            "${SCRIPT_DIR}/models/Qwen3-4B-Q4_K_M.gguf" \
            "${MODELS_DIR}/Llama-3.2-3B-Instruct-Q4_K_M.gguf"; do
            if [[ -n "$candidate" && -f "$candidate" ]]; then
                CHAT_MODEL="$candidate"
                break
            fi
        done
    fi

    if [[ -f "$CHAT_MODEL" ]]; then
        GPU_LAYERS=0
        if command -v nvidia-smi &>/dev/null && nvidia-smi &>/dev/null; then
            GPU_LAYERS=99
        fi
        start_llama_server_bg "$CHAT_MODEL" 8081 \
            --jinja true \
            --flash-attn on \
            --n-gpu-layers "$GPU_LAYERS" \
            --reasoning-budget 0 \
            --cache-type-k q8_0 \
            --cache-type-v q8_0 \
            --threads "$(nproc)" \
            && STARTED_CHAT=1
    else
        echo "⚠️  Nessun modello GGUF trovato – avvia manualmente: llama-server --model <path> --port 8081"
    fi
else
    echo "✅ llama-server già attivo su $HEALTH_URL"
fi

# ── 3. Avvio embedding server (porta 8082) in parallelo ───────────────
if ! check_health "$EMBED_URL"; then
    EMBED_MODEL="${SECOND_BRAIN_EMBED_MODEL:-${MODELS_DIR}/Qwen3-Embedding-0.6B-Q8_0.gguf}"
    if [[ -f "${SCRIPT_DIR}/runtime/models/Qwen3-Embedding-0.6B-Q8_0.gguf" ]]; then
        EMBED_MODEL="${SCRIPT_DIR}/runtime/models/Qwen3-Embedding-0.6B-Q8_0.gguf"
    elif [[ -f "${SCRIPT_DIR}/models/Qwen3-Embedding-0.6B-Q8_0.gguf" ]]; then
        EMBED_MODEL="${SCRIPT_DIR}/models/Qwen3-Embedding-0.6B-Q8_0.gguf"
    fi

    GPU_LAYERS=0
    if command -v nvidia-smi &>/dev/null && nvidia-smi &>/dev/null; then
        GPU_LAYERS=99
    fi
    start_llama_server_bg "$EMBED_MODEL" 8082 \
        --embedding \
        --n-gpu-layers "$GPU_LAYERS" \
        --jinja true \
        --ctx-size 2048 \
        && STARTED_EMBED=1
else
    echo "✅ Embedding server già attivo su $EMBED_URL"
fi

# ── 4. Avvia FastAPI subito mentre i modelli finiscono di caricarsi ───
echo ""
echo "🚀 Avvio Mini Second Brain API..."
uvicorn app.main:app --host 127.0.0.1 --port "$FASTAPI_PORT" &
UVICORN_PID=$!
echo "   FastAPI PID: $UVICORN_PID"

# Attendi in parallelo che FastAPI e i llama-server siano pronti
BROWSER_URL="http://127.0.0.1:${FASTAPI_PORT}"
for _ in $(seq 1 40); do
    if check_health "${BROWSER_URL}/api/status"; then
        break
    fi
    sleep 0.25
done
if (( STARTED_CHAT == 1 )); then
    wait_llama_health 8081 "llama-server" || true
fi
if (( STARTED_EMBED == 1 )); then
    wait_llama_health 8082 "Embedding server" || true
fi

open_browser() {
    local url="$1"
    if command -v xdg-open &>/dev/null; then
        # Prova prima Chrome/Brave in "app mode" (finestra dedicata)
        if command -v google-chrome-stable &>/dev/null; then
            nohup google-chrome-stable --app="$url" \
                --window-size=1280,900 --window-position=50,50 \
                >/dev/null 2>&1 &
        elif command -v brave-browser &>/dev/null; then
            nohup brave-browser --app="$url" \
                --window-size=1280,900 --window-position=50,50 \
                >/dev/null 2>&1 &
        elif command -v microsoft-edge-stable &>/dev/null; then
            nohup microsoft-edge-stable --app="$url" \
                --window-size=1280,900 --window-position=50,50 \
                >/dev/null 2>&1 &
        else
            xdg-open "$url" >/dev/null 2>&1 || true
        fi
    elif command -v open &>/dev/null; then
        # macOS fallback
        open "$url"
    fi
}

echo ""
echo "═══════════════════════════════════════════════════"
echo "   🧠 Mini Second Brain è attivo!"
echo "   API:  $BROWSER_URL"
echo "   LLM:  http://127.0.0.1:8081/health"
echo "   Embed:http://127.0.0.1:8082/health"
echo "═══════════════════════════════════════════════════"

open_browser "$BROWSER_URL"

# ── 6. Attendi segnali SIGINT/SIGTERM (per mantenere il processo) ───
wait $UVICORN_PID || true

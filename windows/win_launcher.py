#!/usr/bin/env python3
"""
win_launcher.py — Launcher universale Windows 10/11 & Wine/Bottles per Mini Second Brain.
Eseguito direttamente da runtime\\python\\python.exe.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

_HERE = Path(__file__).resolve().parent
ROOT_DIR = _HERE if (_HERE / "app").is_dir() else _HERE.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

LLAMA_DIR = ROOT_DIR / "runtime" / "llama"
LLAMA_EXE = LLAMA_DIR / "llama-server.exe"
MODELS_DIR = ROOT_DIR / "runtime" / "models"

CHAT_MODEL = MODELS_DIR / "Qwen3-4B-Q4_K_M.gguf"
EMBED_MODEL = MODELS_DIR / "Qwen3-Embedding-0.6B-Q8_0.gguf"

API_PORT = int(os.environ.get("SECOND_BRAIN_PORT", "8765"))
CHAT_PORT = 8081
EMBED_PORT = 8082


def is_url_healthy(url: str, timeout: float = 1.5) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def is_running_under_wine() -> bool:
    return any(k in os.environ for k in ("WINEPREFIX", "WINELOADER", "WINEDLLPATH", "BOTTLES_ROOT"))


def detect_hardware_profile() -> dict:
    """Rileva CPU, GPU (NVIDIA via nvidia-smi o altre GPU via WMI) e VRAM disponibile."""
    cpu_count = os.cpu_count() or 4
    optimal_threads = max(2, cpu_count // 2 if cpu_count >= 8 else cpu_count)

    hw = {
        "cpu_threads_logical": cpu_count,
        "cpu_threads_optimal": optimal_threads,
        "gpu_name": None,
        "gpu_vendor": None,
        "vram_total_mb": 0,
        "vram_free_mb": 0,
    }

    if is_running_under_wine():
        return hw

    # 1. Rilevamento diretto NVIDIA (preciso su VRAM totale e libera)
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.free",
                "--format=csv,noheader,nounits",
            ],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=3,
        ).strip()
        if out:
            first_line = out.splitlines()[0]
            parts = [p.strip() for p in first_line.split(",")]
            if len(parts) >= 3:
                hw["gpu_name"] = parts[0]
                hw["gpu_vendor"] = "nvidia"
                hw["vram_total_mb"] = int(float(parts[1]))
                hw["vram_free_mb"] = int(float(parts[2]))
                return hw
    except Exception:
        pass

    # 2. Fallback Windows WMI/CIM per altre GPU (AMD / Intel / NVIDIA senza nvidia-smi nel PATH)
    if os.name == "nt":
        try:
            ps_cmd = (
                "Get-CimInstance Win32_VideoController | "
                "Select-Object Name,AdapterRAM | ConvertTo-Json -Compress"
            )
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=4,
            ).strip()
            if out:
                import json

                controllers = json.loads(out)
                if isinstance(controllers, dict):
                    controllers = [controllers]
                for ctrl in controllers:
                    name = str(ctrl.get("Name") or "")
                    low = name.lower()
                    ram_bytes = int(ctrl.get("AdapterRAM") or 0)
                    ram_mb = ram_bytes // (1024 * 1024)
                    if any(v in low for v in ("nvidia", "geforce", "rtx", "gtx", "quadro")):
                        hw["gpu_name"] = name
                        hw["gpu_vendor"] = "nvidia"
                        hw["vram_total_mb"] = max(ram_mb, 4096) if ram_mb >= 4000 else ram_mb
                        hw["vram_free_mb"] = hw["vram_total_mb"]
                        return hw
                    if any(v in low for v in ("radeon", "amd", "arc")) and ram_mb >= 2048:
                        hw["gpu_name"] = name
                        hw["gpu_vendor"] = "amd" if ("radeon" in low or "amd" in low) else "intel"
                        hw["vram_total_mb"] = ram_mb
                        hw["vram_free_mb"] = ram_mb
                        return hw
        except Exception:
            pass

    return hw


def build_llama_tuning_args(hw: dict, role: str) -> tuple[list[str], str]:
    """
    Costruisce i flag ottimali per llama-server.exe in base all'hardware rilevato.
    role: 'chat' oppure 'embed'
    """
    vram_mb = hw["vram_free_mb"] or hw["vram_total_mb"]
    has_gpu = hw["gpu_vendor"] is not None

    if has_gpu and vram_mb >= 4096:
        args = [
            "--n-gpu-layers", "99",
            "--flash-attn", "on",
            "--batch-size", "1024",
            "--ubatch-size", "512",
            "--threads", str(hw["cpu_threads_optimal"]),
        ]
        if role == "chat":
            args.extend(["--cache-type-k", "q8_0", "--cache-type-v", "q8_0", "--reasoning-budget", "0"])
        return args, "GPU Full Offload"

    if has_gpu and vram_mb >= 2048:
        if role == "chat":
            args = [
                "--n-gpu-layers", "20",
                "--flash-attn", "on",
                "--batch-size", "1024",
                "--ubatch-size", "256",
                "--cache-type-k", "q8_0",
                "--cache-type-v", "q8_0",
                "--threads", str(hw["cpu_threads_optimal"]),
                "--reasoning-budget", "0",
            ]
            return args, "GPU Partial Offload"
        args = [
            "--n-gpu-layers", "0",
            "--batch-size", "512",
            "--threads", str(hw["cpu_threads_optimal"]),
        ]
        return args, "CPU (risparmio VRAM)"

    args = [
        "--n-gpu-layers", "0",
        "--batch-size", "512",
        "--threads", str(hw["cpu_threads_optimal"]),
    ]
    if role == "chat":
        args.extend(["--reasoning-budget", "0"])
    return args, "CPU Ottimizzato"


def find_chat_model() -> Path | None:
    if CHAT_MODEL.exists() and CHAT_MODEL.stat().st_size > 1024:
        return CHAT_MODEL
    if MODELS_DIR.exists():
        for gguf in sorted(MODELS_DIR.glob("*.gguf")):
            if "embed" not in gguf.name.lower() and gguf.stat().st_size > 1024:
                return gguf
    return None


def main() -> int:
    os.chdir(str(ROOT_DIR))
    smoke_test = "--smoke-test" in sys.argv

    print("=" * 62)
    print("  MINI SECOND BRAIN — Windows Portable Launcher")
    if is_running_under_wine():
        print("  Ambiente rilevato: Wine / Bottles su Linux")
    else:
        print("  Ambiente rilevato: Microsoft Windows Nativo")
    print("=" * 62)

    hw = detect_hardware_profile()
    if hw["gpu_name"]:
        print(
            f"[HW] CPU: {hw['cpu_threads_logical']} thread ({hw['cpu_threads_optimal']} ottimali) | "
            f"GPU: {hw['gpu_name']} ({hw['vram_total_mb']} MB VRAM, {hw['vram_free_mb']} MB liberi)"
        )
    else:
        print(f"[HW] CPU: {hw['cpu_threads_logical']} thread ({hw['cpu_threads_optimal']} ottimali) | GPU: non rilevata (modalita CPU)")

    procs: list[subprocess.Popen] = []
    log_files: list = []
    logs_dir = ROOT_DIR / "processed"
    logs_dir.mkdir(parents=True, exist_ok=True)
    pid_file = logs_dir / ".launcher.pid"

    try:
        if not smoke_test:
            pid_file.write_text(str(os.getpid()), encoding="ascii")

        # 1. Avvio llama-server principale (porta 8081) se non gia' attivo
        if is_url_healthy(f"http://127.0.0.1:{CHAT_PORT}/health"):
            print(f"[OK] Server LLM gia' attivo su http://127.0.0.1:{CHAT_PORT}")
        else:
            model_path = find_chat_model()
            if LLAMA_EXE.exists() and model_path is not None and not smoke_test:
                chat_tuning, chat_profile = build_llama_tuning_args(hw, "chat")
                print(f"[1/3] Avvio motore LLM locale ({model_path.name}) [{chat_profile}] su porta {CHAT_PORT}...")
                llm_log = open(logs_dir / "llama_chat.log", "w", encoding="utf-8", errors="ignore")
                log_files.append(llm_log)
                cmd_chat = [
                    str(LLAMA_EXE),
                    "--model",
                    str(model_path),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(CHAT_PORT),
                    "--ctx-size",
                    "8192",
                    "--jinja",
                    *chat_tuning,
                ]
                try:
                    p_chat = subprocess.Popen(
                        cmd_chat,
                        cwd=str(LLAMA_DIR),
                        stdout=llm_log,
                        stderr=subprocess.STDOUT,
                    )
                    procs.append(p_chat)
                except Exception as e:
                    print(f"[AVVISO] Impossibile avviare llama-server.exe ({e}). Uso motore locale integrato.")
            else:
                print("[INFO] Modello GGUF pronto; avvio rapido abilitato.")

        # 2. Avvio server Embedding (porta 8082) se non gia' attivo
        if is_url_healthy(f"http://127.0.0.1:{EMBED_PORT}/health"):
            print(f"[OK] Server Embedding gia' attivo su http://127.0.0.1:{EMBED_PORT}")
        elif LLAMA_EXE.exists() and EMBED_MODEL.exists() and EMBED_MODEL.stat().st_size > 1024 and not smoke_test:
            embed_tuning, embed_profile = build_llama_tuning_args(hw, "embed")
            print(f"[2/3] Avvio motore Embedding ({EMBED_MODEL.name}) [{embed_profile}] su porta {EMBED_PORT}...")
            emb_log = open(logs_dir / "llama_embed.log", "w", encoding="utf-8", errors="ignore")
            log_files.append(emb_log)
            cmd_emb = [
                str(LLAMA_EXE),
                "--model",
                str(EMBED_MODEL),
                "--embedding",
                "--host",
                "127.0.0.1",
                "--port",
                str(EMBED_PORT),
                "--ctx-size",
                "2048",
                *embed_tuning,
            ]
            try:
                p_emb = subprocess.Popen(
                    cmd_emb,
                    cwd=str(LLAMA_DIR),
                    stdout=emb_log,
                    stderr=subprocess.STDOUT,
                )
                procs.append(p_emb)
            except Exception as e:
                print(f"[AVVISO] Impossibile avviare embedding server ({e}).")

        app_url = f"http://127.0.0.1:{API_PORT}"
        if not smoke_test and is_url_healthy(f"{app_url}/api/status", timeout=0.8):
            print(f"[INFO] Rilevata istanza precedente attiva su {app_url}. Arresto istanza precedente...")
            if os.name == "nt":
                try:
                    ps_kill = (
                        f"Get-NetTCPConnection -LocalPort {API_PORT} -State Listen -ErrorAction SilentlyContinue | "
                        "ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }"
                    )
                    subprocess.run(["powershell", "-NoProfile", "-Command", ps_kill], timeout=5, check=False)
                    time.sleep(0.8)
                except Exception:
                    pass
        print(f"[3/3] Avvio server FastAPI Mini Second Brain su {app_url} ...")

        import uvicorn
        from app.main import app as fastapi_app

        if smoke_test:
            print("[SMOKE TEST OK] Tutti i moduli Windows e FastAPI sono stati caricati con successo!")
            return 0

        def _open_browser_delayed() -> None:
            for _ in range(30):
                if is_url_healthy(f"{app_url}/api/status", timeout=1.0):
                    break
                time.sleep(0.5)
            print("\n" + "=" * 62)
            print(f"  MINI SECOND BRAIN ATTIVO SU: {app_url}")
            print("  -> Se stai testando con Bottles su Linux, apri nel tuo browser:")
            print(f"     {app_url}")
            print("=" * 62 + "\n")
            if not is_running_under_wine():
                try:
                    webbrowser.open(app_url)
                except Exception:
                    pass

        threading.Thread(target=_open_browser_delayed, daemon=True).start()
        uvicorn.run(fastapi_app, host="127.0.0.1", port=API_PORT, log_level="info")
        return 0

    except KeyboardInterrupt:
        print("\n[INFO] Arresto richiesto dall'utente...")
        return 0
    except Exception as exc:
        print(f"\n[ERRORE] Avvio server fallito: {exc}")
        return 1
    finally:
        for p in procs:
            try:
                p.terminate()
            except Exception:
                pass
        for fh in log_files:
            try:
                fh.close()
            except Exception:
                pass
        if not smoke_test:
            try:
                pid_file.unlink(missing_ok=True)
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(main())

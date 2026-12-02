#!/usr/bin/env python3
"""build_windows_portable.py

Costruttore automatico del pacchetto standalone "Mini Second Brain Windows Portable".
Genera una distribuzione portatile completa e auto-consistente per sistemi Windows x64.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path
from typing import Dict

PYTHON_EMBED_URL = "https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip"
LLAMA_CPP_RELEASES_API = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=10"
LOCAL_GGUF_DIR = Path(os.environ.get("SECOND_BRAIN_MODELS_DIR", Path.home() / "LLM" / "GGUF"))

AVAILABLE_MODELS = {
    "qwen3-4b": "Qwen3-4B-Q4_K_M.gguf",
    "llama-3.2-3b": "Llama-3.2-3B-Instruct-Q4_K_M.gguf",
    "llama-3.2-1b": "Llama-3.2-1B-Instruct-Q4_K_M.gguf",
}
EMBEDDING_MODEL_NAME = "Qwen3-Embedding-0.6B-Q8_0.gguf"

# Dipendenze Windows-compatibili (senza uvloop che e' solo POSIX)
WINDOWS_REQUIREMENTS = [
    "fastapi>=0.110.0",
    "uvicorn>=0.29.0",
    "python-multipart>=0.0.9",
    "pydantic>=2.6.0",
    "httpx>=0.27.0",
    "pypdf>=4.1.0",
    "beautifulsoup4>=4.12.3",
    "lxml>=5.1.0",
    "fpdf2>=2.7.8",
    "numpy>=1.26.0",
    "pyyaml>=6.0.1",
    "python-docx>=1.1.0",
    "olefile>=0.47",
]


def get_dir_size_mb(path: Path) -> float:
    """Calcola la dimensione totale di una cartella o file in megabyte."""
    if not path.exists():
        return 0.0
    if path.is_file():
        return path.stat().st_size / (1024 * 1024)
    total = 0
    for entry in path.rglob("*"):
        if entry.is_file():
            total += entry.stat().st_size
    return total / (1024 * 1024)


def download_file(url: str, dest: Path) -> None:
    """Scarica un file remoto visualizzando l'avanzamento."""
    print(f"  [DOWNLOAD] {url} -> {dest.name}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "MiniSecondBrainBuilder/1.0"})
    with urllib.request.urlopen(req, timeout=120) as resp, open(dest, "wb") as out_file:
        shutil.copyfileobj(resp, out_file)


def extract_zip(zip_path: Path, target_dir: Path) -> None:
    """Estrae un archivio zip in una cartella."""
    print(f"  [EXTRACT] {zip_path.name} -> {target_dir}")
    target_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as z:
        z.extractall(target_dir)


def resolve_llama_cpp_win_urls() -> list[str]:
    """Interroga l'API GitHub di llama.cpp per ottenere l'URL della release Windows x64 (preferendo Vulkan GPU con fallback CPU)."""
    req = urllib.request.Request(
        LLAMA_CPP_RELEASES_API,
        headers={"User-Agent": "MiniSecondBrainBuilder/1.0", "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        releases = json.loads(resp.read().decode("utf-8"))
    if isinstance(releases, dict):
        releases = [releases]
    for rel in releases:
        assets = rel.get("assets", [])
        for preferred in ("bin-win-vulkan-x64.zip", "bin-win-avx2-x64.zip", "bin-win-cpu-x64.zip", "bin-win-x64.zip"):
            for a in assets:
                name = a.get("name", "")
                if preferred in name and "arm64" not in name and "cuda" not in name:
                    return [a["browser_download_url"]]
    return []


def setup_python_embed(runtime_python: Path, cache_dir: Path, skip_downloads: bool = False) -> None:
    """Installa ed abilita l'ambiente Python Embeddable 3.11 Windows x64."""
    zip_dest = cache_dir / "python-3.11.9-embed-amd64.zip"
    runtime_python.mkdir(parents=True, exist_ok=True)

    if not skip_downloads:
        if not zip_dest.exists():
            download_file(PYTHON_EMBED_URL, zip_dest)
        extract_zip(zip_dest, runtime_python)
    else:
        (runtime_python / "python.exe").touch(exist_ok=True)
        (runtime_python / "python311._pth").touch(exist_ok=True)

    pth_file = runtime_python / "python311._pth"
    if pth_file.exists():
        pth_content = "python311.zip\r\n.\r\n..\\..\r\nLib\\site-packages\r\nimport site\r\n"
        pth_file.write_bytes(pth_content.encode("utf-8"))
        print("  [CONFIG] Configurato python311._pth con CRLF e percorsi Windows (..\\.. e Lib\\site-packages)")

    site_packages = runtime_python / "Lib" / "site-packages"
    site_packages.mkdir(parents=True, exist_ok=True)


def install_wheels(requirements_file: Path, runtime_python: Path, cache_dir: Path, skip_downloads: bool = False) -> None:
    """Scarica tutte le wheel precompilate (incluse dipendenze transitive) per Windows x64 ed estrae i pacchetti."""
    site_packages = runtime_python / "Lib" / "site-packages"
    site_packages.mkdir(parents=True, exist_ok=True)

    if skip_downloads or not requirements_file.exists():
        print("  [PIP] Skip download wheel (modalita offline/test).")
        return

    wheel_cache = cache_dir / "wheels_win_amd64"
    wheel_cache.mkdir(parents=True, exist_ok=True)

    # Assicura che pip sia disponibile nell'interprete corrente
    try:
        subprocess.run([sys.executable, "-m", "pip", "--version"], check=True, capture_output=True)
    except Exception:
        try:
            subprocess.run([sys.executable, "-m", "ensurepip", "--upgrade"], check=True, capture_output=True)
        except Exception:
            if shutil.which("uv"):
                subprocess.run(["uv", "pip", "install", "pip"], check=True)
            else:
                raise RuntimeError("pip non disponibile nell'interprete Python corrente (installare python3-pip o uv).")

    print("  [PIP] Download wheel complete (con dipendenze transitive) per Windows win_amd64 (Python 3.11)...")
    cmd = [
        sys.executable,
        "-m",
        "pip",
        "download",
        "--dest",
        str(wheel_cache),
        "--platform",
        "win_amd64",
        "--python-version",
        "311",
        "--only-binary=:all:",
        *WINDOWS_REQUIREMENTS,
    ]
    subprocess.run(cmd, check=True)

    wheel_files = sorted(wheel_cache.glob("*.whl"))
    for whl in wheel_files:
        with zipfile.ZipFile(whl, "r") as z:
            z.extractall(site_packages)
    print(f"  [PIP] Estratte {len(wheel_files)} wheel Windows in {site_packages}")


def setup_llama_server(runtime_llama: Path, cache_dir: Path, skip_downloads: bool = False) -> None:
    """Scarica ed estrae il binario ufficiale llama-server.exe e le relative DLL per Windows x64."""
    runtime_llama.mkdir(parents=True, exist_ok=True)

    if skip_downloads:
        (runtime_llama / "llama-server.exe").touch(exist_ok=True)
        (runtime_llama / "ggml.dll").touch(exist_ok=True)
        (runtime_llama / "llama.dll").touch(exist_ok=True)
        return

    urls = resolve_llama_cpp_win_urls()
    for url in urls:
        fname = url.split("/")[-1]
        zip_dest = cache_dir / fname
        if not zip_dest.exists():
            download_file(url, zip_dest)
        extract_zip(zip_dest, runtime_llama)

    # Se i file sono stati estratti in una sottocartella (es. build/bin/), spostali in runtime_llama
    found_exe = list(runtime_llama.rglob("llama-server.exe"))
    if found_exe and found_exe[0].parent != runtime_llama:
        sub_dir = found_exe[0].parent
        for item in sub_dir.iterdir():
            target = runtime_llama / item.name
            if target.exists():
                if target.is_dir():
                    shutil.rmtree(target)
                else:
                    target.unlink()
            shutil.move(str(item), str(target))


def copy_models(runtime_models: Path, model_choice: str, skip_large_downloads: bool = False) -> None:
    """Copia i modelli GGUF locali da LOCAL_GGUF_DIR (default ~/LLM/GGUF) a runtime/models."""
    runtime_models.mkdir(parents=True, exist_ok=True)
    model_filename = AVAILABLE_MODELS.get(model_choice, AVAILABLE_MODELS["qwen3-4b"])

    src_llm = LOCAL_GGUF_DIR / model_filename
    dst_llm = runtime_models / model_filename
    src_embed = LOCAL_GGUF_DIR / EMBEDDING_MODEL_NAME
    dst_embed = runtime_models / EMBEDDING_MODEL_NAME

    if not skip_large_downloads and src_llm.exists():
        if dst_llm.exists() and dst_llm.stat().st_size == src_llm.stat().st_size:
            print(f"  [MODEL] LLM {src_llm.name} gia' presente ({get_dir_size_mb(dst_llm):.1f} MB).")
        else:
            print(f"  [MODEL] Copia LLM {src_llm.name} ({get_dir_size_mb(src_llm):.1f} MB)...")
            shutil.copy2(src_llm, dst_llm)
    else:
        print(f"  [MODEL] Placeholder o skip LLM: {dst_llm.name}")
        dst_llm.touch(exist_ok=True)

    if not skip_large_downloads and src_embed.exists():
        if dst_embed.exists() and dst_embed.stat().st_size == src_embed.stat().st_size:
            print(f"  [MODEL] Embeddings {src_embed.name} gia' presente ({get_dir_size_mb(dst_embed):.1f} MB).")
        else:
            print(f"  [MODEL] Copia Embeddings {src_embed.name} ({get_dir_size_mb(src_embed):.1f} MB)...")
            shutil.copy2(src_embed, dst_embed)
    else:
        print(f"  [MODEL] Placeholder o skip Embeddings: {dst_embed.name}")
        dst_embed.touch(exist_ok=True)


def assemble_bundle(
    src_dir: Path,
    output_dir: Path,
    model_choice: str,
    skip_large_downloads: bool = False,
    check_only: bool = False,
    create_zip: bool = False,
) -> Dict[str, float]:
    """Assembla la distribuzione completa e restituisce le statistiche sulle dimensioni."""
    cache_dir = Path.home() / ".cache" / "mini_second_brain_builder"
    cache_dir.mkdir(parents=True, exist_ok=True)

    print(f"\n=======================================================")
    print(f" Mini Second Brain - Windows Portable Bundle Builder")
    print(f" Output Target: {output_dir}")
    print(f" Model Choice:  {model_choice} ({AVAILABLE_MODELS.get(model_choice)})")
    print(f" Mode:          {'CHECK-ONLY / DRY RUN' if check_only else 'BUILD'}")
    print(f"=======================================================\n")

    if check_only:
        print("[CHECK] Verifica disponibilita asset locali:")
        print(f"  - Repository src:  {src_dir.resolve()} (Esiste: {src_dir.exists()})")
        print(f"  - App source:      {src_dir / 'app'} (Esiste: {(src_dir / 'app').exists()})")
        print(f"  - Windows batch:   {src_dir / 'windows'} (Esiste: {(src_dir / 'windows').exists()})")
        print(f"  - GGUF directory:  {LOCAL_GGUF_DIR} (Esiste: {LOCAL_GGUF_DIR.exists()})")

        sel_model = LOCAL_GGUF_DIR / AVAILABLE_MODELS.get(model_choice, "")
        emb_model = LOCAL_GGUF_DIR / EMBEDDING_MODEL_NAME
        print(f"  - Modello LLM:     {sel_model} (Esiste: {sel_model.exists()}, Size: {get_dir_size_mb(sel_model):.1f} MB)")
        print(f"  - Modello Embed:   {emb_model} (Esiste: {emb_model.exists()}, Size: {get_dir_size_mb(emb_model):.1f} MB)")

        stats = {
            "app": get_dir_size_mb(src_dir / "app"),
            "python_runtime_est": 25.0,
            "site_packages_est": 110.0,
            "llama_runtime_est": 45.0,
            "llm_model": get_dir_size_mb(sel_model) if sel_model.exists() else 2381.6,
            "embedding_model": get_dir_size_mb(emb_model) if emb_model.exists() else 609.5,
        }
        total_est = sum(stats.values())
        print(f"\n[STIMA DIMENSIONI PACCHETTO]")
        for k, v in stats.items():
            print(f"  - {k:<20}: {v:>8.1f} MB")
        print(f"  - {'TOTALE ESTIMATO':<20}: {total_est:>8.1f} MB")
        return stats

    output_dir.mkdir(parents=True, exist_ok=True)

    # 1. Copia file applicativi e conoscenza iniziale
    print("[1/5] Copia file di progetto e struttura cartelle...")
    dest_app = output_dir / "app"
    if dest_app.exists():
        shutil.rmtree(dest_app)
    shutil.copytree(src_dir / "app", dest_app, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

    (output_dir / "input" / "failed").mkdir(parents=True, exist_ok=True)
    for sub in ("notes", "raw", "index", "exports"):
        (output_dir / "processed" / sub).mkdir(parents=True, exist_ok=True)

    # Copia le note iniziali di benvenuto se presenti
    src_notes = src_dir / "processed" / "notes"
    src_raw = src_dir / "processed" / "raw"
    if src_notes.exists():
        for md_file in src_notes.glob("*.md"):
            shutil.copy2(md_file, output_dir / "processed" / "notes" / md_file.name)
    if src_raw.exists():
        for raw_file in src_raw.glob("*"):
            if raw_file.is_file() and raw_file.name != ".gitkeep":
                shutil.copy2(raw_file, output_dir / "processed" / "raw" / raw_file.name)

    for doc_name in [
        "README.md",
        "requirements.txt",
        "Manuale_Utente_Windows_Portable.pdf",
        "Guida_Grafica_Operativa_Windows.pdf",
    ]:
        f_src = src_dir / doc_name
        if f_src.exists():
            shutil.copy2(f_src, output_dir / doc_name)

    windows_dir = src_dir / "windows"
    if windows_dir.exists():
        for f_win in list(windows_dir.glob("*.bat")) + list(windows_dir.glob("*.py")):
            dst_win = output_dir / f_win.name
            if f_win.suffix.lower() == ".bat":
                # Forza fine riga CRLF (\r\n) per compatibilita' garantita con cmd.exe su Windows
                raw_text = f_win.read_text(encoding="utf-8", errors="replace")
                crlf_text = raw_text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
                dst_win.write_bytes(crlf_text.encode("ascii", errors="replace"))
            else:
                shutil.copy2(f_win, dst_win)
            print(f"  [WIN] Copiato {f_win.name} nella root del pacchetto")

    # 2. Setup Python Embeddable
    print("[2/5] Configurazione Python 3.11.9 Embeddable...")
    runtime_python = output_dir / "runtime" / "python"
    setup_python_embed(runtime_python, cache_dir, skip_downloads=skip_large_downloads)

    # 3. Download ed estrazione wheel
    print("[3/5] Installazione dipendenze Windows in site-packages...")
    install_wheels(src_dir / "requirements.txt", runtime_python, cache_dir, skip_downloads=skip_large_downloads)

    # 4. Binario llama-server Windows
    print("[4/5] Configurazione llama-server.exe Windows x64...")
    runtime_llama = output_dir / "runtime" / "llama"
    setup_llama_server(runtime_llama, cache_dir, skip_downloads=skip_large_downloads)

    # Copia le DLL Visual C++ (vcruntime140, msvcp140) in runtime/llama per compatibilita' Wine/Bottles e Windows pulito
    for vc_dll in ("vcruntime140.dll", "vcruntime140_1.dll"):
        src_vc = runtime_python / vc_dll
        if src_vc.exists():
            shutil.copy2(src_vc, runtime_llama / vc_dll)
    for msvcp in (runtime_python / "Lib" / "site-packages").rglob("msvcp140*.dll"):
        shutil.copy2(msvcp, runtime_llama / "msvcp140.dll")
        break

    # 5. Modelli GGUF
    print("[5/5] Copia modelli GGUF locali...")
    runtime_models = output_dir / "runtime" / "models"
    copy_models(runtime_models, model_choice, skip_large_downloads=skip_large_downloads)

    stats = {
        "app": get_dir_size_mb(dest_app),
        "runtime_python": get_dir_size_mb(runtime_python),
        "runtime_llama": get_dir_size_mb(runtime_llama),
        "runtime_models": get_dir_size_mb(runtime_models),
        "totale": get_dir_size_mb(output_dir),
    }

    print("\n================ RIEPILOGO DIMENSIONI BUNDLE ================")
    for k, v in stats.items():
        print(f"  - {k:<18}: {v:>8.1f} MB")
    print(f"=============================================================")

    if create_zip:
        zip_output = output_dir.parent / f"{output_dir.name}.zip"
        print(f"\n[COMPRESSIONE] Creazione archivio ZIP veloce: {zip_output} ...")
        with zipfile.ZipFile(zip_output, "w", allowZip64=True) as zf:
            for item in output_dir.rglob("*"):
                if item.is_file():
                    rel_path = item.relative_to(output_dir.parent)
                    # Usa ZIP_STORED per i pesi GGUF gia' quantizzati (molto piu' veloce) e ZIP_DEFLATED per il resto
                    compress_type = zipfile.ZIP_STORED if item.suffix.lower() == ".gguf" else zipfile.ZIP_DEFLATED
                    zf.write(item, arcname=str(rel_path), compress_type=compress_type)
        print(f"[COMPRESSIONE] File creato con successo ({get_dir_size_mb(zip_output):.1f} MB)")

    print(f"\n[SUCCESSO] Bundle portable pronto in: {output_dir}\n")
    return stats


def main() -> None:
    default_out = Path.home() / "Builds" / "Mini_Second_Brain_Windows_Portable"

    parser = argparse.ArgumentParser(description="Builder pacchetto Windows Portable per Mini Second Brain")
    parser.add_argument("--output-dir", type=Path, default=default_out, help="Percorso destinazione pacchetto")
    parser.add_argument(
        "--model-choice",
        choices=list(AVAILABLE_MODELS.keys()),
        default="qwen3-4b",
        help="Modello LLM da includere nel bundle",
    )
    parser.add_argument("--skip-large-downloads", action="store_true", help="Salta download pesanti e usa placeholder")
    parser.add_argument("--check-only", action="store_true", help="Esegue solo controllo requisiti e stima senza modifiche")
    parser.add_argument("--zip", action="store_true", help="Crea anche l'archivio ZIP compresso finale")

    args = parser.parse_args()
    script_dir = Path(__file__).resolve().parent

    assemble_bundle(
        src_dir=script_dir,
        output_dir=args.output_dir,
        model_choice=args.model_choice,
        skip_large_downloads=args.skip_large_downloads,
        check_only=args.check_only,
        create_zip=args.zip,
    )


if __name__ == "__main__":
    main()

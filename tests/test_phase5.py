"""tests/test_phase5.py

Test di validazione per la Fase 5:
- Launcher Linux (run_linux.sh)
- Script Windows Batch (Start_Second_Brain.bat, Stop_Second_Brain.bat)
- Builder Windows Portable (build_windows_portable.py)
- Documentazione (README.md)
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path
import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent


def test_linux_launcher_syntax_and_permissions():
    """Verifica che run_linux.sh sia eseguibile e abbia sintassi bash valida."""
    launcher = ROOT_DIR / "run_linux.sh"
    assert launcher.exists(), "run_linux.sh non trovato"
    assert os.access(launcher, os.X_OK), "run_linux.sh deve avere permessi di esecuzione"

    res = subprocess.run(["bash", "-n", str(launcher)], capture_output=True, text=True)
    assert res.returncode == 0, f"Errore sintassi in run_linux.sh: {res.stderr}"

    content = launcher.read_text(encoding="utf-8")
    assert "llama-server" in content
    assert "8765" in content
    assert "trap" in content


def test_windows_batch_files_exist():
    """Verifica che gli script .bat per Windows siano presenti e ben strutturati."""
    start_bat = ROOT_DIR / "windows" / "Start_Second_Brain.bat"
    stop_bat = ROOT_DIR / "windows" / "Stop_Second_Brain.bat"

    assert start_bat.exists(), "Start_Second_Brain.bat non trovato"
    assert stop_bat.exists(), "Stop_Second_Brain.bat non trovato"

    start_content = start_bat.read_text(encoding="utf-8", errors="ignore")
    assert "llama-server.exe" in start_content
    assert "8765" in start_content

    stop_content = stop_bat.read_text(encoding="utf-8", errors="ignore")
    assert "taskkill" in stop_content or "Stop" in stop_content

    # Verifica CRLF (\r\n) e ASCII puro per evitare errori di parsing su cmd.exe Windows
    for bat in (start_bat, stop_bat):
        raw = bat.read_bytes()
        assert b"\r\n" in raw, f"{bat.name} deve usare fine riga CRLF"
        assert b"\n" not in raw.replace(b"\r\n", b""), f"{bat.name} contiene LF isolati"
        raw.decode("ascii")


def test_builder_check_only():
    """Verifica che il builder python supporti il flag --check-only senza errori."""
    builder = ROOT_DIR / "build_windows_portable.py"
    assert builder.exists(), "build_windows_portable.py non trovato"

    cmd = [sys.executable, str(builder), "--check-only"]
    res = subprocess.run(cmd, cwd=str(ROOT_DIR), capture_output=True, text=True)
    assert res.returncode == 0, f"build_windows_portable.py --check-only ha fallito: {res.stderr}"
    assert "CHECK-ONLY" in res.stdout or "STIMA DIMENSIONI" in res.stdout


def test_builder_scaffold_creation(tmp_path):
    """Verifica che il builder assembli correttamente la struttura della cartella portable con --skip-large-downloads."""
    from build_windows_portable import assemble_bundle

    out_bundle = tmp_path / "Test_Bundle"
    stats = assemble_bundle(
        src_dir=ROOT_DIR,
        output_dir=out_bundle,
        model_choice="qwen3-4b",
        skip_large_downloads=True,
        check_only=False,
        create_zip=False,
    )

    assert out_bundle.exists()
    assert (out_bundle / "app").exists()
    assert (out_bundle / "input").exists()
    assert (out_bundle / "processed").exists()
    assert (out_bundle / "Start_Second_Brain.bat").exists()
    assert (out_bundle / "Stop_Second_Brain.bat").exists()
    assert (out_bundle / "runtime" / "python").exists()
    assert (out_bundle / "runtime" / "llama").exists()
    assert (out_bundle / "runtime" / "models").exists()

    assert "app" in stats
    assert "totale" in stats


def test_readme_exists_and_contains_sections():
    """Verifica che il file README.md sia presente e contenga istruzioni chiare per Linux e Windows."""
    readme = ROOT_DIR / "README.md"
    assert readme.exists(), "README.md non trovato"
    content = readme.read_text(encoding="utf-8")
    assert "Linux" in content
    assert "Windows" in content
    assert "run_linux.sh" in content
    assert "Start_Second_Brain.bat" in content

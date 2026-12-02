"""
Test di verifica per la barra di progressione dell'import dei file
e per il contatore multi-file y/x.
"""
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    return TestClient(app)


def test_html_contains_progress_bar_and_counter_elements():
    """Verifica la presenza degli elementi UI dedicati alla barra di progresso e contatore y/x in index.html."""
    html_path = Path("app/static/index.html")
    assert html_path.exists(), "index.html non trovato"
    content = html_path.read_text(encoding="utf-8")

    assert 'id="upload-progress-container"' in content
    assert 'id="upload-progress-bar"' in content
    assert 'id="upload-counter-badge"' in content
    assert 'id="upload-counter-y"' in content
    assert 'id="upload-counter-x"' in content
    assert 'id="upload-current-filename"' in content
    assert 'id="upload-progress-pct"' in content
    assert 'id="upload-substatus"' in content


def test_css_contains_progress_bar_styling():
    """Verifica che styles.css contenga le classi di stile per la barra e il badge contatore."""
    css_path = Path("app/static/styles.css")
    assert css_path.exists(), "styles.css non trovato"
    content = css_path.read_text(encoding="utf-8")

    assert ".upload-progress-card" in content
    assert ".progress-track" in content
    assert ".progress-bar-fill" in content
    assert ".badge-counter" in content
    assert ".progress-pct" in content


def test_js_contains_multi_file_counter_logic():
    """Verifica che app.js gestisca il ciclo file per file con contatore y/x e avanzamento progressivo."""
    js_path = Path("app/static/app.js")
    assert js_path.exists(), "app.js non trovato"
    content = js_path.read_text(encoding="utf-8")

    assert "upload-progress-container" in content
    assert "upload-counter-badge" in content
    assert "upload-counter-y" in content
    assert "upload-counter-x" in content
    assert "upload-progress-bar" in content
    assert "totalFiles > 1" in content


def test_api_upload_single_and_multiple_files(client, tmp_path):
    """Verifica che l'endpoint REST /api/ingest/upload funzioni correttamente sia per singolo file che per più file."""
    # Singolo file
    files_single = [
        ("files", ("test_nota_1.txt", b"Contenuto di prova per nota 1", "text/plain"))
    ]
    res_single = client.post("/api/ingest/upload", files=files_single)
    assert res_single.status_code == 200
    data_single = res_single.json()
    assert "results" in data_single
    assert len(data_single["results"]) == 1

    # File multipli
    files_multi = [
        ("files", ("test_nota_2.txt", b"Contenuto di prova per nota 2", "text/plain")),
        ("files", ("test_nota_3.md", b"# Titolo Markdown\nCorpo nota 3", "text/markdown")),
    ]
    res_multi = client.post("/api/ingest/upload", files=files_multi)
    assert res_multi.status_code == 200
    data_multi = res_multi.json()
    assert "results" in data_multi
    assert len(data_multi["results"]) == 2

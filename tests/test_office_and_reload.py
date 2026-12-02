import docx
import pytest
from pathlib import Path
from fastapi.testclient import TestClient

from app.main import app, pipeline, watcher
from app.config import INPUT_DIR, PROCESSED_DIR, NOTES_DIR, RAW_DIR

client = TestClient(app)

def test_office_docx_ingestion(tmp_path):
    test_docx = tmp_path / "documento_strategico.docx"
    doc = docx.Document()
    doc.add_heading("Strategia Second Brain 2026", level=1)
    doc.add_paragraph("Questa e una nota di test in formato Microsoft Word docx.")
    doc.add_paragraph("Include concetti chiave come automazione, RAG locale e integrazione office.")
    doc.save(str(test_docx))

    # Ingestion diretta
    res = pipeline.ingest_office_file(test_docx, move_to_processed=False)
    assert res["status"] == "success"
    assert "Strategia" in res["title"]
    assert Path(res["note_path"]).exists()

    # Test duplicato
    dup_res = pipeline.ingest_office_file(test_docx, move_to_processed=False)
    assert dup_res["status"] == "duplicate"

def test_office_doc_ingestion_legacy(tmp_path):
    # Test per file .doc con simulazione di contenuto binario / fallback testuale (hash univoco per test)
    import time
    test_doc = tmp_path / f"vecchio_documento_{time.time_ns()}.doc"
    test_doc.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + str(time.time_ns()).encode() + b" " * 50 + b"Questo e un documento Word legacy estratto con fallback resiliente. " * 5)

    res = pipeline.ingest_office_file(test_doc, move_to_processed=False)
    assert res["status"] == "success"
    assert Path(res["note_path"]).exists()

def test_api_upload_docx(tmp_path):
    upload_docx = tmp_path / "report_mensile.docx"
    doc = docx.Document()
    doc.add_heading("Report Mensile Vendite", level=1)
    doc.add_paragraph("Analisi dettagliata delle metriche di performance.")
    doc.save(str(upload_docx))

    with open(upload_docx, "rb") as f:
        response = client.post("/api/ingest/upload", files={"files": ("report_mensile.docx", f, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
    assert response.status_code == 200
    data = response.json()
    assert data["total_processed"] == 1
    assert data["results"][0]["status"] == "success"

def test_api_scan_input_dir(tmp_path):
    # Scrivi un file docx direttamente nella cartella input reale
    test_in_docx = INPUT_DIR / "file_da_cartella_input.docx"
    doc = docx.Document()
    doc.add_heading("Appunto Automatico Input", level=1)
    doc.add_paragraph("Questo file e stato copiato manualmente nella cartella input.")
    doc.save(str(test_in_docx))

    # Chiamata all'endpoint di reload / scan
    response = client.post("/api/ingest/scan")
    assert response.status_code == 200
    res_data = response.json()
    # watcher.trigger_scan_now ritorna dizionario con processed / duplicates / failed
    assert "processed" in res_data
    processed_titles = [p.get("title") for p in res_data.get("processed", [])]
    assert any("Appunto Automatico Input" in t or "Input" in t for t in processed_titles)

import datetime
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import fpdf
import pytest

from app.database import BrainDatabase
from app.ingestion import IngestionPipeline, is_video_source, slugify
from app.llm_engine import LocalLLMEngine
from app.watcher import InputFolderWatcher


@pytest.fixture
def temp_environment(tmp_path: Path):
    """Sets up an isolated database and directory structure for testing."""
    db_file = tmp_path / "brain_test.db"
    db = BrainDatabase(db_file)
    llm = LocalLLMEngine()

    input_dir = tmp_path / "input"
    notes_dir = tmp_path / "processed" / "notes"
    raw_dir = tmp_path / "processed" / "raw"
    failed_dir = tmp_path / "input" / "failed"

    pipeline = IngestionPipeline(
        db=db,
        llm=llm,
        input_dir=input_dir,
        notes_dir=notes_dir,
        raw_dir=raw_dir,
        failed_dir=failed_dir,
    )

    return {
        "db": db,
        "llm": llm,
        "pipeline": pipeline,
        "input_dir": input_dir,
        "notes_dir": notes_dir,
        "raw_dir": raw_dir,
        "failed_dir": failed_dir,
        "tmp_path": tmp_path,
    }


def create_sample_pdf(file_path: Path, num_pages: int = 5) -> Path:
    """Helper that creates a multi-page PDF using fpdf2."""
    pdf = fpdf.FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    for i in range(1, num_pages + 1):
        pdf.add_page()
        pdf.set_font("Helvetica", size=14)
        pdf.cell(w=0, h=10, text=f"Capitolo {i}: Fondamenti di Sistemi Operativi e Architetture", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", size=10)
        content = (
            f"Questa e la pagina numero {i} del documento di specifica architetturale. "
            "I sistemi operativi moderni gestiscono la memoria virtuale, la concorrenza tra processi "
            "e l'I/O asincrono tramite primitive efficienti a basso livello del kernel. "
            "La virtualizzazione delle risorse garantisce isolamento, scalabilita e sicurezza nelle esecuzioni.\n\n"
            * 8
        )
        pdf.multi_cell(w=0, h=6, text=content)
    pdf.output(str(file_path))
    return file_path


def test_slugify_and_video_exclusion():
    assert slugify("Progettazione Architetturale & Best Practices 2026!") == "progettazione-architetturale-best-practices-2026"
    assert slugify("---Test---") == "test"

    # Video exclusions
    assert is_video_source("https://www.youtube.com/watch?v=dQw4w9WgXcQ") is True
    assert is_video_source("https://youtu.be/abcdef123") is True
    assert is_video_source("https://vimeo.com/123456789") is True
    assert is_video_source("video_lezione.mp4") is True
    assert is_video_source("registrazione.mkv") is True
    assert is_video_source("documento_testo.pdf") is False
    assert is_video_source("https://example.com/article.html") is False


def test_ingest_text_file(temp_environment):
    pipeline: IngestionPipeline = temp_environment["pipeline"]
    input_dir: Path = temp_environment["input_dir"]
    notes_dir: Path = temp_environment["notes_dir"]
    raw_dir: Path = temp_environment["raw_dir"]
    db: BrainDatabase = temp_environment["db"]

    test_file = input_dir / "second_brain_guide.txt"
    test_content = (
        "# Metodo Building a Second Brain\n\n"
        "Il metodo Second Brain permette di salvare, distillare e connettere idee e appunti. "
        "Le quattro fasi del metodo CODE sono: Cattura (Capture), Organizza (Organize), "
        "Distilla (Distill) ed Esprimi (Express). "
        "L'obiettivo e trasformare le informazioni frammentate in conoscenza fruibile e progetti completati.\n\n"
        "Organizzazione PARA: Progetti, Aree, Risorse, Archivi. "
        "Ogni nota deve avere una sintesi esecutiva e collegamenti bidirezionali con altri temi correlati."
    )
    test_file.write_text(test_content, encoding="utf-8")

    result = pipeline.ingest_text_file(test_file, move_to_processed=True)

    assert result["status"] == "success"
    doc_id = result["doc_id"]
    assert doc_id > 0
    assert result["title"].lower() == "metodo building a second brain"

    # Check note file created in notes_dir
    note_path = Path(result["note_path"])
    assert note_path.is_file()
    assert note_path.parent == notes_dir
    note_content = note_path.read_text(encoding="utf-8")

    # Frontmatter and structure verification
    assert "---" in note_content
    assert f"id: {doc_id}" in note_content
    assert 'title: "Metodo Building a Second Brain"' in note_content or 'title: "Metodo Building A Second Brain"' in note_content
    assert 'source_type: "file"' in note_content
    assert "## Sintesi Esecutiva" in note_content
    assert "## Punti Chiave" in note_content
    assert "## Citazioni e Dati Rilevanti" in note_content
    assert "## Spunti Operativi & Idee (Metodo CODE)" in note_content
    assert "## Tag" in note_content
    assert "## Collegamenti nel Second Brain (Auto-Backlinks)" in note_content

    # Original file in input was moved to raw_dir
    assert not test_file.exists()
    raw_path = Path(result["raw_path"])
    assert raw_path.is_file()
    assert raw_path.parent == raw_dir

    # DB verification
    doc_in_db = db.get_document(doc_id)
    assert doc_in_db is not None
    assert doc_in_db["title"].lower() == "metodo building a second brain"
    assert len(doc_in_db["tags"]) > 0
    assert doc_in_db["chunks_count"] >= 1


def test_ingest_pdf_multipage_and_map_reduce(temp_environment):
    pipeline: IngestionPipeline = temp_environment["pipeline"]
    input_dir: Path = temp_environment["input_dir"]
    notes_dir: Path = temp_environment["notes_dir"]
    raw_dir: Path = temp_environment["raw_dir"]
    db: BrainDatabase = temp_environment["db"]

    pdf_file = input_dir / "sistemi_operativi.pdf"
    create_sample_pdf(pdf_file, num_pages=5)

    result = pipeline.ingest_pdf_file(pdf_file, move_to_processed=True)

    assert result["status"] == "success"
    assert result["page_count"] == 5
    doc_id = result["doc_id"]

    # Verify original moved to raw
    assert not pdf_file.exists()
    assert Path(result["raw_path"]).is_file()
    assert Path(result["note_path"]).is_file()

    # Verify chunks in DB have page_num preserved
    with db._get_connection() as conn:
        rows = conn.execute(
            "SELECT chunk_index, page_num, section_title, content FROM chunks WHERE doc_id = ? ORDER BY chunk_index",
            (doc_id,),
        ).fetchall()
        assert len(rows) >= 5
        pages_found = {r["page_num"] for r in rows}
        assert 1 in pages_found
        assert 5 in pages_found
        for r in rows:
            assert "Pagina" in r["section_title"]
            assert len(r["content"]) > 0


def test_ingest_url_and_exclusions(temp_environment):
    pipeline: IngestionPipeline = temp_environment["pipeline"]
    notes_dir: Path = temp_environment["notes_dir"]
    raw_dir: Path = temp_environment["raw_dir"]

    # Video URL rejection
    with pytest.raises(ValueError, match="I contenuti video non sono supportati"):
        pipeline.ingest_url("https://www.youtube.com/watch?v=123456")

    with pytest.raises(ValueError, match="I contenuti video non sono supportati"):
        pipeline.ingest_url("https://vimeo.com/987654")

    # Mock HTTP responses for verify_and_fetch_url
    mock_html = """
    <!DOCTYPE html>
    <html>
    <head><title>Architettura Modulare in Python 3.12</title></head>
    <body>
        <nav><a href="/">Home</a></nav>
        <article>
            <h1>Guida ai Microservizi e Moduli Autonomi</h1>
            <p>La modularita nel software consente di separare le responsabilita e facilitare i test di integrazione.
            Ogni componente deve esporre un'interfaccia chiara e disaccoppiata dall'infrastruttura sottostante.
            L'adozione di un database leggero come SQLite per metadati e vettori permette architetture serverless
            robuste ed estremamente performanti anche in scenari edge computing o desktop offline.</p>
        </article>
        <footer>Copyright 2026</footer>
    </body>
    </html>
    """

    # Successful URL fetch test
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.url = "https://example.com/python-modulare"
    mock_response.headers = {"content-type": "text/html; charset=utf-8"}
    mock_response.text = mock_html

    with patch("httpx.Client.get", return_value=mock_response):
        res = pipeline.ingest_url("https://example.com/python-modulare")
        assert res["status"] == "success"
        doc_id = res["doc_id"]
        assert doc_id > 0

        note_file = Path(res["note_path"])
        assert note_file.is_file()
        content = note_file.read_text(encoding="utf-8")
        assert "Snapshot statico acquisito il" in content
        assert "Architettura Modulare In Python 3.12" in content or "Guida ai Microservizi" in content

        # Check raw snapshot
        snapshot_file = Path(res["raw_path"])
        assert snapshot_file.is_file()
        snapshot_content = snapshot_file.read_text(encoding="utf-8")
        assert "URL: https://example.com/python-modulare" in snapshot_content
        assert "La modularita nel software" in snapshot_content

    # Blocked URL tests (403 forbidden & paywall)
    mock_forbidden = MagicMock()
    mock_forbidden.status_code = 403
    mock_forbidden.url = "https://example.com/paywalled"
    mock_forbidden.headers = {"content-type": "text/html"}
    mock_forbidden.text = "Forbidden"

    with patch("httpx.Client.get", return_value=mock_forbidden):
        with pytest.raises(ValueError, match="Impossibile accedere alla pagina web"):
            pipeline.ingest_url("https://example.com/paywalled")

    # Short content / captcha block test (< 80 chars)
    mock_short = MagicMock()
    mock_short.status_code = 200
    mock_short.url = "https://example.com/captcha"
    mock_short.headers = {"content-type": "text/html"}
    mock_short.text = "<html><body><h1>Access Denied</h1><p>Please verify you are human.</p></body></html>"

    with patch("httpx.Client.get", return_value=mock_short):
        with pytest.raises(ValueError, match="Impossibile accedere alla pagina web"):
            pipeline.ingest_url("https://example.com/captcha")


def test_deduplication_and_auto_backlinks(temp_environment):
    pipeline: IngestionPipeline = temp_environment["pipeline"]
    db: BrainDatabase = temp_environment["db"]

    text_ai_1 = (
        "Algoritmi di Apprendimento Automatico e Reti Neurali Convoluzionali. "
        "Le architetture deep learning sfruttano backpropagation, gradient descent "
        "e funzioni di attivazione come ReLU e GeLU per ottimizzare i pesi sinaptici. "
        "I modelli di embedding proiettano concetti testuali in spazi vettoriali densi per similarita semantica."
    )

    # 1. Ingest first doc
    res1 = pipeline.ingest_raw_text(
        title="Deep Learning e Reti Neurali",
        content=text_ai_1,
        source_origin="Manuale AI",
    )
    assert res1["status"] == "success"
    doc_id_1 = res1["doc_id"]

    # 2. Test exact duplicate
    res_dup = pipeline.ingest_raw_text(
        title="Duplicato Deep Learning",
        content=text_ai_1,
        source_origin="Copia Manuale",
    )
    assert res_dup["status"] == "duplicate"
    assert res_dup["doc_id"] == doc_id_1

    # 3. Ingest second closely related doc on same topic
    text_ai_2 = (
        "Reti Neurali e Modelli di Embedding Vettoriali per la Ricerca Semantica. "
        "L'apprendimento automatico moderno calcola la similarita coseno tra vettori densi "
        "generati da modelli deep learning. Ottimizzazione tramite gradient descent e backpropagation."
    )
    res2 = pipeline.ingest_raw_text(
        title="Ricerca Semantica e Modelli Vettoriali",
        content=text_ai_2,
        source_origin="Articolo Vettori",
    )
    assert res2["status"] == "success"
    doc_id_2 = res2["doc_id"]
    assert doc_id_2 != doc_id_1

    # Verify bidirectional backlinks created
    doc1 = db.get_document(doc_id_1)
    doc2 = db.get_document(doc_id_2)

    assert len(doc1["backlinks"]) >= 1
    assert any(b["target_doc_id"] == doc_id_2 for b in doc1["backlinks"])

    assert len(doc2["backlinks"]) >= 1
    assert any(b["target_doc_id"] == doc_id_1 for b in doc2["backlinks"])

    # Verify markdown files were updated with [[slug|Title]] syntax
    note1_text = Path(doc1["note_path"]).read_text(encoding="utf-8")
    note2_text = Path(doc2["note_path"]).read_text(encoding="utf-8")

    assert f"[[{doc2['slug']}|{doc2['title']}]]" in note1_text
    assert f"[[{doc1['slug']}|{doc1['title']}]]" in note2_text


def test_scan_and_process_input_dir_and_watcher(temp_environment):
    pipeline: IngestionPipeline = temp_environment["pipeline"]
    input_dir: Path = temp_environment["input_dir"]
    failed_dir: Path = temp_environment["failed_dir"]
    raw_dir: Path = temp_environment["raw_dir"]

    # 1. Create a valid text file in input
    valid_txt = input_dir / "valid_note.txt"
    valid_txt.write_text("Concetto chiave per la produttività personale e second brain.", encoding="utf-8")

    # 2. Create an invalid file in input (e.g. video .mp4)
    invalid_video = input_dir / "lezione.mp4"
    invalid_video.write_bytes(b"dummy video data")

    # 3. Create a valid .links file with mocked URL
    links_file = input_dir / "fonti.links"
    links_file.write_text("# Commento\nhttps://example.com/articolo-test\n", encoding="utf-8")

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.url = "https://example.com/articolo-test"
    mock_resp.headers = {"content-type": "text/html"}
    mock_resp.text = (
        "<html><head><title>Articolo Valido</title></head><body><main>"
        "<p>Questo e un articolo completo con sufficiente lunghezza per superare la validazione minima "
        "di caratteri estratti ed essere inserito senza problemi nel Second Brain.</p>"
        "</main></body></html>"
    )

    with patch("httpx.Client.get", return_value=mock_resp):
        watcher = InputFolderWatcher(pipeline=pipeline, poll_interval=1.0)
        status_before = watcher.get_status()
        assert status_before["is_running"] is False
        assert status_before["processed_count"] == 0

        # Trigger immediate scan
        scan_results = watcher.trigger_scan_now()

        # Check valid processed
        assert len(scan_results["processed"]) >= 2
        # Check failed
        assert len(scan_results["failed"]) >= 1
        assert any(f["file"] == "lezione.mp4" for f in scan_results["failed"])

        # Check file was moved to failed_dir with error log
        assert (failed_dir / "lezione.mp4").is_file()
        assert (failed_dir / "lezione.mp4.error.txt").is_file()
        error_content = (failed_dir / "lezione.mp4.error.txt").read_text(encoding="utf-8")
        assert "I contenuti video non sono supportati" in error_content

        # Watcher lifecycle
        status_after = watcher.get_status()
        assert status_after["processed_count"] >= 2
        assert status_after["failed_count"] >= 1
        assert status_after["last_scan_at"] is not None

        # Start and stop watcher thread cleanly
        watcher.start()
        assert watcher.is_running is True
        watcher.stop()
        assert watcher.is_running is False


def test_regenerate_note_synthesis(temp_environment):
    pipeline: IngestionPipeline = temp_environment["pipeline"]
    db: BrainDatabase = temp_environment["db"]

    res = pipeline.ingest_raw_text(
        title="Nota Originaria da Rigenerare",
        content="Contenuto sintetico su metodologie agili e architettura ad eventi in contesti distribuiti.",
        source_origin="Note Manuali",
    )
    doc_id = res["doc_id"]

    regen_res = pipeline.regenerate_note_synthesis(doc_id)
    assert regen_res["status"] == "success"
    assert regen_res["doc_id"] == doc_id
    assert Path(regen_res["note_path"]).is_file()

    doc_after = db.get_document(doc_id)
    assert doc_after is not None
    assert doc_after["title"] is not None


"""
Test di integrazione e unitari per la Fase 3:
- SecondBrainRAG con citazioni verificabili e collegamenti
- SearchPDFExporter per report PDF della ricerca
- Backend API FastAPI completo di tutti gli endpoint REST
"""
import io
from pathlib import Path
from unittest.mock import MagicMock, patch

import fpdf
from fastapi.testclient import TestClient
import pytest

from app.database import BrainDatabase
from app.ingestion import IngestionPipeline
from app.llm_engine import LocalLLMEngine
import app.main as main_module
from app.pdf_exporter import SearchPDFExporter
from app.rag_chat import SecondBrainRAG
from app.watcher import InputFolderWatcher


def create_sample_pdf_bytes(title: str, text: str) -> bytes:
    """Crea un file PDF in memoria per i test di upload."""
    pdf = fpdf.FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 10, title, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.multi_cell(0, 5, text)
    return pdf.output()


@pytest.fixture
def client_env(tmp_path: Path):
    """
    Configura un ambiente isolato con database temporaneo, pipeline, rag e pdf_exporter,
    iniettandoli nel modulo app.main per i test con TestClient.
    """
    test_db_path = tmp_path / "test_brain.db"
    test_exports_dir = tmp_path / "exports"
    test_input_dir = tmp_path / "input"
    test_notes_dir = tmp_path / "notes"
    test_raw_dir = tmp_path / "raw"
    test_failed_dir = tmp_path / "failed"

    test_db = BrainDatabase(test_db_path)
    test_llm = LocalLLMEngine()
    test_pipeline = IngestionPipeline(
        db=test_db,
        llm=test_llm,
        input_dir=test_input_dir,
        notes_dir=test_notes_dir,
        raw_dir=test_raw_dir,
        failed_dir=test_failed_dir,
    )
    test_watcher = InputFolderWatcher(pipeline=test_pipeline, poll_interval=1.0)
    test_rag = SecondBrainRAG(db=test_db, llm=test_llm)
    test_pdf_exporter = SearchPDFExporter(exports_dir=test_exports_dir)

    # Patch dei singleton in app.main
    with patch.object(main_module, "db", test_db), \
         patch.object(main_module, "llm", test_llm), \
         patch.object(main_module, "pipeline", test_pipeline), \
         patch.object(main_module, "watcher", test_watcher), \
         patch.object(main_module, "rag", test_rag), \
         patch.object(main_module, "pdf_exporter", test_pdf_exporter), \
         patch.object(main_module, "INPUT_DIR", test_input_dir), \
         patch.object(main_module, "EXPORTS_DIR", test_exports_dir):

        with TestClient(main_module.app) as client:
            yield {
                "client": client,
                "db": test_db,
                "llm": test_llm,
                "pipeline": test_pipeline,
                "rag": test_rag,
                "pdf_exporter": test_pdf_exporter,
                "tmp_path": tmp_path,
            }


# ============================================================================
# Test Endpoint: Status & Root
# ============================================================================

def test_api_status(client_env):
    client = client_env["client"]
    res = client.get("/api/status")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "healthy"
    assert "database" in data
    assert "total_documents" in data["database"]
    assert "llm_engine" in data
    assert "watcher" in data
    assert "input_queue" in data


def test_api_root_fallback(client_env):
    client = client_env["client"]
    res = client.get("/")
    assert res.status_code == 200
    assert "Mini Second Brain" in res.text


# ============================================================================
# Test Ingestione: Testo, Upload TXT e PDF, Check URL
# ============================================================================

def test_api_ingest_text(client_env):
    client = client_env["client"]
    payload = {
        "title": "Architettura dei Sistemi Distribuiti",
        "content": (
            "I sistemi distribuiti moderni adottano il paradigma a microservizi con comunicazione asincrona. "
            "Il teorema CAP sancisce che in presenza di partizione di rete è necessario scegliere "
            "tra consistenza (Consistency) e disponibilità (Availability). "
            "I pattern di Saga e Outbox garantiscono la consistenza eventuale tra database eterogenei."
        ),
        "source_origin": "Test Unitario Ingestione",
    }
    res = client.post("/api/ingest/text", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["status"] in ["ok", "success"]
    assert data["title"] == "Architettura dei Sistemi Distribuiti"
    assert data["doc_id"] > 0
    doc_in_db = client_env["db"].get_document(data["doc_id"])
    assert doc_in_db is not None
    assert doc_in_db["chunks_count"] >= 1


def test_api_ingest_upload_txt_and_pdf(client_env):
    client = client_env["client"]

    txt_content = (
        "Le reti neurali trasformazionali (Transformer) utilizzano il meccanismo di Self-Attention "
        "per calcolare le dipendenze contestuali tra tutti i token della sequenza in parallelo."
    ).encode("utf-8")

    pdf_bytes = create_sample_pdf_bytes(
        title="Guida al Deep Learning e RAG",
        text=(
            "La tecnica RAG (Retrieval-Augmented Generation) combina un database vettoriale "
            "con un modello di linguaggio generativo per ancorare le risposte a fonti certe e verificabili."
        ),
    )

    files = [
        ("files", ("transformers.txt", io.BytesIO(txt_content), "text/plain")),
        ("files", ("rag_guide.pdf", io.BytesIO(pdf_bytes), "application/pdf")),
    ]

    res = client.post("/api/ingest/upload", files=files)
    assert res.status_code == 200
    data = res.json()
    assert data["total_processed"] == 2
    results = data["results"]
    assert len(results) == 2
    assert any(r.get("status") in ["ok", "success"] and "transformers" in r.get("title", "").lower() for r in results)
    assert any(r.get("status") in ["ok", "success"] and "rag" in r.get("title", "").lower() for r in results)


def test_api_check_url_and_video_rejection(client_env):
    client = client_env["client"]

    # 1. YouTube deve essere rifiutato categoricamente
    yt_res = client.post("/api/ingest/check-url", json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"})
    assert yt_res.status_code == 200
    yt_data = yt_res.json()
    assert yt_data["accessible"] is False
    assert yt_data["is_video"] is True

    # 2. URL finto o non raggiungibile gestito elegantemente
    fake_res = client.post("/api/ingest/check-url", json={"url": "http://127.0.0.1:54321/non-existent-page"})
    assert fake_res.status_code == 200
    fake_data = fake_res.json()
    assert fake_data["accessible"] is False


# ============================================================================
# Test CRUD Note, Knowledge Graph e Tag
# ============================================================================

def test_api_notes_crud_and_graph(client_env):
    client = client_env["client"]

    # Creiamo prima una nota
    create_res = client.post(
        "/api/ingest/text",
        json={
            "title": "Design Pattern e Refactoring",
            "content": "I design pattern come Factory, Singleton e Strategy offrono soluzioni consolidate a problemi ricorrenti.",
        },
    )
    assert create_res.status_code == 200
    doc_id = create_res.json()["doc_id"]

    # GET /api/notes
    list_res = client.get("/api/notes")
    assert list_res.status_code == 200
    docs = list_res.json()["documents"]
    assert any(d["id"] == doc_id for d in docs)

    # GET /api/notes/{id}
    detail_res = client.get(f"/api/notes/{doc_id}")
    assert detail_res.status_code == 200
    detail_data = detail_res.json()
    assert detail_data["id"] == doc_id
    assert "markdown_content" in detail_data

    # PUT /api/notes/{id}
    update_res = client.put(
        f"/api/notes/{doc_id}",
        json={
            "title": "Design Pattern Avanzati e Refactoring Modulare",
            "tags": ["architettura", "software", "pattern"],
        },
    )
    assert update_res.status_code == 200
    updated_data = update_res.json()
    assert updated_data["title"] == "Design Pattern Avanzati e Refactoring Modulare"
    assert "architettura" in updated_data["tags"]

    # GET /api/tags
    tags_res = client.get("/api/tags")
    assert tags_res.status_code == 200
    tags = tags_res.json()["tags"]
    assert any(t["name"] == "architettura" for t in tags)

    # GET /api/graph
    graph_res = client.get("/api/graph")
    assert graph_res.status_code == 200
    graph_data = graph_res.json()
    assert "nodes" in graph_data
    assert "edges" in graph_data
    assert any(n["id"] == f"doc_{doc_id}" for n in graph_data["nodes"])

    # DELETE /api/notes/{id}
    del_res = client.delete(f"/api/notes/{doc_id}")
    assert del_res.status_code == 200
    assert del_res.json()["status"] == "deleted"

    # Verifica 404 dopo eliminazione
    del_check = client.get(f"/api/notes/{doc_id}")
    assert del_check.status_code == 404


# ============================================================================
# Test RAG Chat con Citazioni Verificate e Numeri di Pagina
# ============================================================================

def test_api_chat_rag_with_citations(client_env):
    client = client_env["client"]

    # Inseriamo un documento strutturato
    ingest_res = client.post(
        "/api/ingest/text",
        json={
            "title": "Sicurezza Crittografica dei Dati",
            "content": (
                "La cifratura AES-256 in modalità GCM fornisce sia riservatezza che integrità dei dati salvati. "
                "Per la gestione delle chiavi, l'algoritmo di scambio Diffie-Hellman su curve ellittiche (ECDH) "
                "garantisce la Forward Secrecy per tutte le sessioni protette."
            ),
        },
    )
    assert ingest_res.status_code == 200

    chat_payload = {
        "question": "Quale algoritmo garantisce la Forward Secrecy nelle comunicazioni protette?",
    }
    chat_res = client.post("/api/chat", json=chat_payload)
    assert chat_res.status_code == 200
    chat_data = chat_res.json()

    assert "answer_md" in chat_data
    assert len(chat_data["answer_md"]) > 10
    assert "citations" in chat_data
    assert len(chat_data["citations"]) > 0

    first_citation = chat_data["citations"][0]
    assert "doc_id" in first_citation
    assert "title" in first_citation
    assert "page_num" in first_citation
    assert "score" in first_citation
    assert "excerpt" in first_citation

    # Verifica recupero ultima ricerca
    last_res = client.get("/api/chat/last")
    assert last_res.status_code == 200
    last_data = last_res.json()
    assert last_data["search"] is not None
    assert last_data["search"]["query"] == chat_payload["question"]


# ============================================================================
# Test Esportazione PDF
# ============================================================================

def test_api_export_pdf(client_env):
    client = client_env["client"]

    # Inseriamo un documento e facciamo una query chat
    client.post(
        "/api/ingest/text",
        json={
            "title": "Compilatori e Ottimizzazioni AST",
            "content": "L'albero sintattico astratto (AST) consente trasformazioni del codice intermedio e ottimizzazioni di inline.",
        },
    )
    client.post("/api/chat", json={"question": "A cosa serve l'albero sintattico astratto AST?"})

    # 1. GET /api/export/pdf
    get_pdf_res = client.get("/api/export/pdf")
    assert get_pdf_res.status_code == 200
    assert get_pdf_res.headers["content-type"] == "application/pdf"
    assert get_pdf_res.content.startswith(b"%PDF-")

    # 2. POST /api/export/pdf con payload personalizzato
    post_payload = {
        "question": "Come funziona la garbage collection in Go?",
        "answer_md": "Il runtime di Go utilizza un concurrent mark-and-sweep collector tri-color.",
        "citations": [
            {
                "title": "Manuale Runtime Go",
                "source_type": "pdf",
                "page_num": 42,
                "score": 0.95,
                "excerpt": "Go runtime implementa la GC concorrente con pause STW minime.",
            }
        ],
        "tags_filter": ["golang", "concorrenza"],
    }
    post_pdf_res = client.post("/api/export/pdf", json=post_payload)
    assert post_pdf_res.status_code == 200
    assert post_pdf_res.headers["content-type"] == "application/pdf"
    assert post_pdf_res.content.startswith(b"%PDF-")
    assert len(post_pdf_res.content) > 500


def test_api_regenerate_note(client_env):
    client = client_env["client"]
    create_res = client.post(
        "/api/ingest/text",
        json={
            "title": "Quantum Computing e Algoritmo di Shor",
            "content": "L'algoritmo di Shor fattorizza numeri interi in tempo polinomiale su computer quantistici.",
        },
    )
    assert create_res.status_code == 200
    doc_id = create_res.json()["doc_id"]

    regen_res = client.post(f"/api/notes/{doc_id}/regenerate")
    assert regen_res.status_code == 200
    regen_data = regen_res.json()
    assert regen_data.get("status") in ["ok", "success"]


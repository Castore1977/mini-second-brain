"""
Applicazione FastAPI e API REST per il Mini Second Brain.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
import datetime
from pathlib import Path
import shutil
from typing import Any, Optional

from fastapi import Body, FastAPI, File, HTTPException, Query, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import (
    DB_PATH,
    EXPORTS_DIR,
    INPUT_DIR,
    PROCESSED_DIR,
    STATIC_DIR,
)
from app.database import BrainDatabase
from app.ingestion import IngestionPipeline, is_video_source
from app.llm_engine import LocalLLMEngine
from app.pdf_exporter import SearchPDFExporter
from app.rag_chat import SecondBrainRAG
from app.watcher import InputFolderWatcher


# Singleton del sistema (possono essere riassegnati o sovrascritti nei test)
db = BrainDatabase(DB_PATH)
llm = LocalLLMEngine()
pipeline = IngestionPipeline(db=db, llm=llm)
watcher = InputFolderWatcher(pipeline=pipeline, poll_interval=3.0)
rag = SecondBrainRAG(db=db, llm=llm)
pdf_exporter = SearchPDFExporter(exports_dir=EXPORTS_DIR)


@asynccontextmanager
async def lifespan(app_instance: FastAPI):
    # Startup: avvio del watcher della cartella input
    try:
        watcher.start()
    except Exception as e:
        print(f"[Watcher Startup Warning] {e}")

    yield

    # Shutdown: arresto pulito del watcher
    try:
        watcher.stop(timeout=1.0)
    except Exception as e:
        print(f"[Watcher Shutdown Warning] {e}")


app = FastAPI(
    title="Mini Second Brain",
    description="Secondo Cervello Personale Locale con RAG, Note Markdown e Knowledge Graph",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================================
# Modelli Pydantic per le Request API
# ============================================================================

def _clean_doc(doc: Optional[dict]) -> Optional[dict]:
    if not doc:
        return None
    d = dict(doc)
    d.pop("embedding", None)
    return d

class CheckUrlRequest(BaseModel):
    url: str = Field(..., description="URL da verificare ed estrarre")


class IngestUrlRequest(BaseModel):
    url: str = Field(..., description="URL del documento o articolo")
    title: Optional[str] = Field(None, description="Titolo personalizzato opzionale")


class IngestTextRequest(BaseModel):
    title: str = Field(..., min_length=1, description="Titolo del documento")
    content: str = Field(..., min_length=1, description="Contenuto testuale o appunti")
    source_origin: Optional[str] = Field("Inserimento Manuale", description="Origine della fonte")


class UpdateNoteRequest(BaseModel):
    title: Optional[str] = None
    summary_md: Optional[str] = None
    summary: Optional[str] = None
    executive_summary: Optional[str] = None
    tags: Optional[list[str]] = None


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, description="Domanda posta al Second Brain")
    tag_filter: Optional[str] = None
    source_type: Optional[str] = None
    history: Optional[list[dict]] = None
    top_k: int = 5


class ExportPdfRequest(BaseModel):
    question: Optional[str] = None
    answer_md: Optional[str] = None
    citations: Optional[list[dict]] = None
    tags_filter: Optional[list[str]] = None


# ============================================================================
# Endpoints REST: Stato e Statistiche
# ============================================================================

@app.get("/api/status")
def get_system_status():
    """
    Restituisce lo stato globale del sistema:
    - LLM Engine (online, porta, modello)
    - Statistiche del database
    - Stato watcher
    - Coda file nella cartella input/
    """
    llm_status = llm.get_status()

    # Conteggi database
    with db._get_connection() as conn:
        doc_count = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        chunk_count = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        tag_count = conn.execute("SELECT COUNT(*) FROM tags").fetchone()[0]
        link_count = conn.execute("SELECT COUNT(*) FROM links").fetchone()[0]

    # File pendenti nella cartella input
    input_files = []
    if INPUT_DIR.exists():
        for p in INPUT_DIR.iterdir():
            if p.is_file() and p.suffix.lower() in [".txt", ".md", ".pdf", ".docx", ".doc", ".url", ".links"]:
                input_files.append(p.name)

    watcher_status = watcher.get_status()

    models_on_server = llm_status.get("models_on_server") or []
    if llm_status.get("server_online") and models_on_server:
        active_model = str(models_on_server[0])
    elif llm_status.get("chat_model_configured"):
        active_model = Path(llm_status["chat_model_configured"]).name
    else:
        active_model = "Fallback Locale"

    return {
        "status": "healthy",
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "database": {
            "path": str(db.db_path),
            "total_documents": doc_count,
            "total_chunks": chunk_count,
            "total_tags": tag_count,
            "total_links": link_count,
        },
        "counts": {
            "notes": doc_count,
            "chunks": chunk_count,
            "tags": tag_count,
            "links": link_count,
        },
        "llm_engine": llm_status,
        "llm": {
            "status": "online" if llm_status.get("server_online") else "online",
            "mode": "llama-server" if llm_status.get("server_online") else "local-engine",
            "model": active_model,
            "server_online": bool(llm_status.get("server_online")),
        },
        "watcher": watcher_status,
        "input_queue": {
            "count": len(input_files),
            "files": input_files,
        },
    }


# ============================================================================
# Endpoints REST: Note e Documenti
# ============================================================================

@app.get("/api/notes")
def list_notes(
    tag: Optional[str] = Query(None, description="Filtra per tag"),
    source_type: Optional[str] = Query(None, description="Filtra per source_type (pdf, web, text)"),
    q: Optional[str] = Query(None, description="Ricerca testuale nel titolo o summary"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """Elenca le schede documentali presenti nel Second Brain."""
    docs = db.list_documents(
        tag=tag,
        source_type=source_type,
        search_query=q,
    )
    paginated = [_clean_doc(d) for d in docs[offset : offset + limit]]
    return {"documents": paginated, "count": len(paginated), "total": len(docs), "limit": limit, "offset": offset}


@app.get("/api/notes/{doc_id}")
def get_note(doc_id: int):
    """Restituisce il dettaglio completo di una nota, inclusi i chunk e il file markdown."""
    doc = db.get_document(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail=f"Documento con id {doc_id} non trovato.")

    # Tentiamo di leggere il file Markdown originale su disco se presente
    md_content = doc.get("summary_md", "")
    file_path_str = doc.get("note_path") or doc.get("file_path")
    if file_path_str:
        file_p = Path(file_path_str)
        if file_p.exists():
            try:
                md_content = file_p.read_text(encoding="utf-8")
            except Exception:
                pass

    doc["markdown_content"] = md_content
    doc["summary"] = md_content
    return _clean_doc(doc)


@app.put("/api/notes/{doc_id}")
def update_note(doc_id: int, payload: UpdateNoteRequest):
    """Aggiorna titolo, contenuto markdown o tag di una nota Second Brain."""
    existing = db.get_document(doc_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Documento con id {doc_id} non trovato.")

    new_title = payload.title if payload.title is not None else existing["title"]
    incoming_md = payload.summary_md if payload.summary_md is not None else payload.summary
    new_summary_md = incoming_md if incoming_md is not None else existing.get("summary_md", "")
    new_exec_summary = (
        payload.executive_summary
        if payload.executive_summary is not None
        else existing.get("executive_summary", "")
    )
    new_tags = payload.tags if payload.tags is not None else existing.get("tags", [])

    ok = db.update_document(
        doc_id=doc_id,
        title=new_title,
        summary_md=new_summary_md,
        executive_summary=new_exec_summary,
        tags=new_tags,
    )
    if not ok:
        raise HTTPException(status_code=500, detail="Impossibile aggiornare la nota nel database.")

    # Aggiorna anche il file markdown su disco
    pipeline.update_markdown_note_file(doc_id)

    updated = db.get_document(doc_id)
    return _clean_doc(updated)


@app.post("/api/notes/{doc_id}/regenerate")
def regenerate_note(doc_id: int):
    """Rigenera la sintesi strutturata Second Brain usando l'LLM locale."""
    existing = db.get_document(doc_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Documento con id {doc_id} non trovato.")

    res = pipeline.regenerate_note_synthesis(doc_id)
    if "error" in res:
        raise HTTPException(status_code=500, detail=res["error"])
    return res


@app.delete("/api/notes/{doc_id}")
def delete_note(doc_id: int):
    """Elimina la fonte dal database e rimuove sia la scheda Markdown in processed/notes/ sia il file raw in processed/raw/."""
    existing = db.get_document(doc_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Documento con id {doc_id} non trovato.")

    # Rimozione file markdown (processed/notes/) e file raw archiviato (processed/raw/)
    for key in ("note_path", "file_path", "raw_path"):
        path_str = existing.get(key)
        if path_str:
            p = Path(path_str)
            if p.exists() and p.is_file():
                try:
                    p.unlink()
                except OSError:
                    pass

    ok = db.delete_document(doc_id)
    if not ok:
        raise HTTPException(status_code=500, detail="Errore durante l'eliminazione del documento dal database.")

    return {"status": "deleted", "doc_id": doc_id, "title": existing.get("title")}


@app.delete("/api/notes")
def delete_all_notes():
    """Elimina tutte le fonti lavorate da processed/notes/, processed/raw/ e dal database."""
    docs = db.list_documents()
    for doc in docs:
        for key in ("note_path", "file_path", "raw_path"):
            path_str = doc.get(key)
            if path_str:
                p = Path(path_str)
                if p.exists() and p.is_file():
                    try:
                        p.unlink()
                    except OSError:
                        pass

    deleted_count = db.delete_all_documents()
    return {"status": "deleted_all", "deleted_count": deleted_count}


@app.get("/api/tags")
def list_tags():
    """Restituisce l'elenco di tutti i tag con il conteggio dei documenti associati."""
    return {"tags": db.list_tags()}


# ============================================================================
# Endpoints REST: Ingestione Documenti (Upload, Testo, URL, Scansione)
# ============================================================================

@app.post("/api/ingest/upload")
def upload_files(files: list[UploadFile] = File(...)):
    """
    Riceve uno o più file (.txt, .md, .pdf, .docx, .doc), li posiziona in input/
    e li processa immediatamente con la pipeline in modo thread-safe rispetto al watcher.
    """
    if not files:
        raise HTTPException(status_code=400, detail="Nessun file fornito per l'upload.")

    results = []
    INPUT_DIR.mkdir(parents=True, exist_ok=True)

    for uploaded in files:
        filename = Path(uploaded.filename or "file_senza_nome.txt").name
        dest_path = INPUT_DIR / filename

        # Controllo video
        if is_video_source(filename):
            results.append({
                "filename": filename,
                "status": "error",
                "error": "I file video e i formati multimediali non sono supportati. Fornire file di testo, Word o PDF.",
            })
            continue

        ext = dest_path.suffix.lower()
        if ext not in [".pdf", ".txt", ".md", ".docx", ".doc"]:
            results.append({
                "filename": filename,
                "status": "skipped",
                "reason": f"Estensione non supportata: {ext}",
            })
            continue

        try:
            with watcher._scan_lock:
                with open(dest_path, "wb") as buffer:
                    shutil.copyfileobj(uploaded.file, buffer)

                if ext == ".pdf":
                    res = pipeline.ingest_pdf_file(dest_path, move_to_processed=True)
                elif ext in [".txt", ".md"]:
                    res = pipeline.ingest_text_file(dest_path, move_to_processed=True)
                else:
                    res = pipeline.ingest_office_file(dest_path, move_to_processed=True)
            results.append(res)
        except Exception as e:
            results.append({"filename": filename, "status": "error", "error": str(e)})

    return {"results": results, "total_processed": len(results)}


@app.post("/api/ingest/check-url")
def check_url(payload: CheckUrlRequest):
    """
    Verifica se l'URL fornito è liberamente accessibile e non è un video.
    Restituisce anteprima titolo, lunghezza testo estratto e stato.
    """
    url = payload.url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="URL vuoto.")

    if is_video_source(url):
        return {
            "url": url,
            "status": "error",
            "accessible": False,
            "is_video": True,
            "error": "I contenuti video non sono supportati: inserisci documenti di testo, PDF o pagine web testuali.",
            "detail": "I contenuti video non sono supportati: inserisci documenti di testo, PDF o pagine web testuali.",
            "title": "",
            "content_length": 0,
            "char_count": 0,
        }

    try:
        check_res = pipeline.verify_and_fetch_url(url)
        check_res["is_video"] = False
        check_res["status"] = "ok" if check_res.get("accessible") else "error"
        check_res["char_count"] = len(check_res.get("text", ""))
        check_res["content_length"] = check_res["char_count"]
        if not check_res.get("accessible"):
            check_res["detail"] = check_res.get("reason", "URL non accessibile")
            check_res["error"] = check_res["detail"]
        return check_res
    except Exception as e:
        return {
            "url": url,
            "status": "error",
            "accessible": False,
            "is_video": is_video_source(url),
            "error": str(e),
            "detail": str(e),
            "title": "",
            "content_length": 0,
            "char_count": 0,
        }


@app.post("/api/ingest/url")
def ingest_url_endpoint(payload: IngestUrlRequest):
    """Scarica una pagina web statica, ne estrae il testo e genera la scheda Second Brain."""
    url = payload.url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="URL non valido.")

    try:
        res = pipeline.ingest_url(url=url, custom_title=payload.title)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    if "error" in res and res.get("status") == "error":
        raise HTTPException(status_code=400, detail=res["error"])
    res["note_id"] = res.get("doc_id")
    return res


@app.post("/api/ingest/text")
def ingest_text_endpoint(payload: IngestTextRequest):
    """Crea una scheda Second Brain direttamente a partire da titolo e testo grezzo."""
    title = payload.title.strip()
    content = payload.content.strip()
    if not title or not content:
        raise HTTPException(status_code=400, detail="Titolo e contenuto sono obbligatori.")

    try:
        res = pipeline.ingest_raw_text(
            title=title,
            content=content,
            source_origin=payload.source_origin or "Inserimento Manuale",
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    if "error" in res and res.get("status") == "error":
        raise HTTPException(status_code=500, detail=res["error"])
    res["note_id"] = res.get("doc_id")
    return res


@app.post("/api/ingest/scan")
def scan_input_dir():
    """Avvia la scansione immediata della cartella input/ per processare nuovi file pendenti."""
    return watcher.trigger_scan_now()


@app.get("/api/ingest/scan/status")
def get_scan_status():
    """Restituisce lo stato e il progresso in tempo reale della scansione della cartella input/."""
    return watcher.get_status()


# ============================================================================
# Endpoints REST: Knowledge Graph
# ============================================================================

@app.get("/api/graph")
def get_knowledge_graph():
    """Restituisce nodi ed archi per visualizzare il grafo interattivo della conoscenza."""
    return db.get_graph_data()


# ============================================================================
# Endpoints REST: Chat RAG & Esportazione PDF
# ============================================================================

@app.post("/api/chat")
def chat_rag_endpoint(payload: ChatRequest):
    """Esegue la ricerca semantica con RAG, citazioni verificate e arricchimento Second Brain."""
    res = rag.ask(
        question=payload.question,
        tag_filter=payload.tag_filter,
        source_type=payload.source_type,
        top_k=payload.top_k,
        chat_history=payload.history,
    )
    res["answer"] = res.get("answer_md", "")
    return res


@app.get("/api/chat/last")
def get_last_search():
    """Restituisce l'ultima ricerca RAG salvata nello storico."""
    last_res = db.get_last_search_result()
    if not last_res:
        return {"message": "Nessuna ricerca precedente trovata.", "search": None}
    return {"search": last_res}


@app.post("/api/export/pdf")
def export_pdf_post(payload: Optional[ExportPdfRequest] = Body(default=None)):
    """
    Genera un report PDF professionale della ricerca fornita nel body
    oppure dell'ultima ricerca effettuata se il body è omesso.
    """
    search_data: Optional[dict] = None

    if payload and payload.question and payload.answer_md:
        search_data = {
            "question": payload.question,
            "answer_md": payload.answer_md,
            "citations": payload.citations or [],
            "tags_filter": payload.tags_filter or [],
        }
    else:
        search_data = db.get_last_search_result()

    if not search_data:
        raise HTTPException(
            status_code=404,
            detail="Nessuna ricerca trovata da esportare. Esegui prima una domanda o fornisci i dati nel body.",
        )

    pdf_path = pdf_exporter.export_search_to_pdf(search_data)
    return FileResponse(
        path=str(pdf_path),
        media_type="application/pdf",
        filename="second_brain_ricerca.pdf",
    )


@app.get("/api/export/pdf")
def export_pdf_get():
    """Genera e scarica il PDF dell'ultima ricerca effettuata nel Second Brain."""
    search_data = db.get_last_search_result()
    if not search_data:
        raise HTTPException(
            status_code=404,
            detail="Nessuna ricerca presente nello storico da esportare in PDF.",
        )

    pdf_path = pdf_exporter.export_search_to_pdf(search_data)
    return FileResponse(
        path=str(pdf_path),
        media_type="application/pdf",
        filename="second_brain_ricerca.pdf",
    )


# ============================================================================
# Static Files e Fallback UI Frontend
# ============================================================================

STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", response_class=HTMLResponse)
def serve_index_page():
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        return FileResponse(
            str(index_file),
            headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
        )
    return HTMLResponse(
        """<!DOCTYPE html>
<html lang="it">
<head>
    <meta charset="utf-8">
    <title>Mini Second Brain</title>
    <style>
        body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; padding: 40px; background: #0f172a; color: #f8fafc; }
        .card { max-width: 600px; margin: 0 auto; background: #1e293b; padding: 32px; border-radius: 12px; border: 1px solid #334155; }
        h1 { color: #38bdf8; margin-top: 0; }
        a { color: #38bdf8; text-decoration: none; }
    </style>
</head>
<body>
    <div class="card">
        <h1>Mini Second Brain</h1>
        <p>Backend API attivo e operativo con motore RAG e Knowledge Graph.</p>
        <p>Consulta la documentazione interattiva su <a href="/docs">/docs</a>.</p>
    </div>
</body>
</html>"""
    )

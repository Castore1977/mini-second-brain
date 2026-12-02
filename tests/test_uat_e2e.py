"""tests/test_uat_e2e.py

Suite di User Acceptance Testing (UAT) e Collaudo Integrale End-to-End (Fase 6).
Verifica l'intero ciclo di vita del Mini Second Brain su tutti i 5 scenari richiesti.
"""
from __future__ import annotations

import http.server
import io
import socketserver
import subprocess
import sys
import threading
from pathlib import Path
from unittest.mock import patch

import fpdf
from fastapi.testclient import TestClient
import pypdf
import pytest

from app.config import (
    BASE_DIR,
    DB_PATH,
    EXPORTS_DIR,
    FAILED_DIR,
    INPUT_DIR,
    NOTES_DIR,
    RAW_DIR,
)
from app.database import BrainDatabase
from app.ingestion import IngestionPipeline
from app.llm_engine import LocalLLMEngine
import app.main as main_module
from app.pdf_exporter import SearchPDFExporter
from app.rag_chat import SecondBrainRAG
from app.watcher import InputFolderWatcher


def _build_6page_pdf(pdf_path: Path) -> None:
    """
    Genera un documento PDF di 6 pagine (> 7.500 caratteri totali)
    sul dominio 'Architettura Second Brain, RAG Locale e Knowledge Graph'
    per attivare lo spezzettamento multi-chunk e la sintesi Map-Reduce.
    """
    pdf = fpdf.FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)

    pages_data = [
        (
            "Pagina 1: Fondamenti di Architettura Second Brain e Memoria Esterna",
            "Il sistema Second Brain rappresenta un'architettura cognitiva progettata per "
            "catturare, distillare e interconnettere conoscenza complessa in un archivio locale "
            "permanente. Attraverso il metodo CODE (Capture, Organize, Distill, Express) e la "
            "tassonomia PARA, gli sviluppatori e i ricercatori trasformano flussi informativi "
            "frammentati in asset riutilizzabili. L'indicizzazione ibrida SQLite combina "
            "ricerca vettoriale densa e corrispondenza lessicale per garantire latenze inferiori "
            "a 15 millisecondi su migliaia di appunti interconnessi. ",
        ),
        (
            "Pagina 2: Pipeline di Ingestione Multi-Formato e Snapshot Statici",
            "La pipeline di acquisizione monitora costantemente la cartella input per intercettare "
            "documenti PDF, file Markdown, note testuali e riferimenti web. Ogni risorsa viene "
            "sottoposta a hashing crittografico SHA-256 per prevenire duplicazioni involontarie "
            "nel database conoscenza. Le pagine web vengono congelate in snapshot statici "
            "immutabili salvati in processed/raw/, proteggendo il patrimonio informativo dal "
            "fenomeno del link rot e dalle modifiche arbitrarie delle fonti online. ",
        ),
        (
            "Pagina 3: Spezzettamento Semantico e Sintesi Gerarchica Map-Reduce",
            "Per gestire manuali tecnici e pubblicazioni scientifiche di grandi dimensioni senza "
            "saturare la finestra di contesto dei modelli linguistici locali, il motore applica "
            "una strategia Map-Reduce. Nella fase Map, i blocchi di testo vengono suddivisi "
            "preservando i confini naturali di paragrafo e il numero esatto di pagina. Nella "
            "fase Reduce, le sintesi intermedie vengono distillate in una scheda Markdown con "
            "frontmatter YAML, sintesi esecutiva, punti chiave e citazioni quantitative. ",
        ),
        (
            "Pagina 4: Protocollo di Quantizzazione GGUF e Inferenza Locale Qwen3",
            "A pagina 4 analizziamo i benchmark prestazionali del motore LLM locale basato su "
            "llama-server e modelli quantizzati GGUF a 4 bit (Q4_K_M). Il protocollo Qwen3-RAG "
            "raggiunge una velocita di generazione di 68 token al secondo su GPU consumer e "
            "24 token al secondo su CPU multi-core grazie alle istruzioni AVX2. Il consumo di "
            "memoria RAM si attesta a soli 2.8 GB per il modello da 4 miliardi di parametri, "
            "garantendo privacy totale e operativita 100% offline senza alcuna API cloud. ",
        ),
        (
            "Pagina 5: Metriche di Precisione del Retrieval Ibrido e Citazioni Verificate",
            "A pagina 5 sono riportati i dati sperimentali del motore di Retrieval-Augmented "
            "Generation (RAG): la combinazione pesata tra similarita coseno (65%) su vettori "
            "normalizzati L2 a 384 dimensioni e sovrapposizione lessicale (35%) incrementa il "
            "Recall@5 al 94.6%. Ogni affermazione generata dal chatbot viene ancorata in modo "
            "deterministico al documento sorgente e al numero di pagina esatto tramite il "
            "formato standard [Fonte: Titolo, Pag. N], azzerando le allucinazioni. ",
        ),
        (
            "Pagina 6: Grafo della Conoscenza e Auto-Backlinking Bidirezionale",
            "Nella sesta e ultima pagina viene formalizzato l'algoritmo di Auto-Backlinking. "
            "Ogni nuova nota calcola la matrice di affinita con tutti i nodi esistenti nel "
            "Second Brain combinando similarita vettoriale e bonus per i tag condivisi. "
            "Quando lo score supera la soglia di rilevanza, il sistema aggiorna automaticamente "
            "la tabella links e riscrive la sezione Collegamenti nel Second Brain con sintassi "
            "WikiLink [[slug|Titolo]] in entrambi i file Markdown coinvolti. ",
        ),
    ]

    for page_idx, (heading, paragraph) in enumerate(pages_data, start=1):
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 13)
        pdf.cell(0, 10, heading, new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 10)
        # Ripetiamo il paragrafo per superare ampiamente i 1.300 caratteri per pagina (> 7.800 totali)
        body_text = (paragraph * 4) + f"\n\n[Riferimento Tecnico Verificato Pagina {page_idx} - Codice Specifica: SB-2026-P{page_idx}]"
        pdf.multi_cell(0, 5.5, body_text)

    pdf.output(str(pdf_path))


class _TestWebHandler(http.server.BaseHTTPRequestHandler):
    """Server HTTP locale per testare acquisizione snapshot 200 OK e blocco 403 Forbidden."""

    def log_message(self, format: str, *args) -> None:
        pass  # Silenzia l'output nei log di pytest

    def do_GET(self) -> None:
        if self.path == "/articolo-rag-locale":
            html = """<!DOCTYPE html>
<html lang="it">
<head>
    <meta charset="utf-8">
    <title>Guida Operativa al Second Brain con RAG Locale e Grafo SQLite</title>
</head>
<body>
    <header><nav>Menu Principale</nav></header>
    <article>
        <h1>Guida Operativa al Second Brain con RAG Locale e Grafo SQLite</h1>
        <p>L'integrazione tra Second Brain locale, modelli GGUF quantizzati e database SQLite
        permette di costruire una memoria digitale privata ed estremamente reattiva.</p>
        <p>Secondo lo studio pubblicato nel portale tecnico, l'uso di snapshot statici per le
        pagine web garantisce la conservazione del 100% delle fonti citate anche dopo anni,
        mentre il protocollo Qwen3-RAG con Recall@5 al 94.6% assicura risposte verificabili
        con indicazione puntuale della pagina e collegamenti WikiLink automatici.</p>
        <p>I concetti chiave includono: metodo CODE, organizzazione PARA, sintesi Map-Reduce,
        embedding deterministici a 384 dimensioni e auto-backlinks bidirezionali.</p>
    </article>
    <footer>Footer Sito</footer>
</body>
</html>"""
            data = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif self.path == "/protetto-403":
            data = b"<html><body><h1>403 Forbidden - Paywall Attivo</h1></body></html>"
            self.send_response(403)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:
            self.send_response(404)
            self.end_headers()


@pytest.fixture(scope="module")
def local_http_server():
    """Avvia un server HTTP locale su una porta effimera per lo Scenario 2."""
    socketserver.TCPServer.allow_reuse_address = True
    server = socketserver.TCPServer(("127.0.0.1", 0), _TestWebHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{port}"
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def uat_env(tmp_path_factory):
    """
    Ambiente UAT completo isolato per eseguire in sequenza gli Scenari 1, 2, 3 e 4
    verificando l'interazione reale tra tutti i componenti del sistema.
    """
    root_tmp = tmp_path_factory.mktemp("uat_second_brain")
    input_dir = root_tmp / "input"
    failed_dir = input_dir / "failed"
    processed_dir = root_tmp / "processed"
    notes_dir = processed_dir / "notes"
    raw_dir = processed_dir / "raw"
    exports_dir = processed_dir / "exports"
    index_dir = processed_dir / "index"
    db_path = index_dir / "brain.db"

    for d in (input_dir, failed_dir, notes_dir, raw_dir, exports_dir, index_dir):
        d.mkdir(parents=True, exist_ok=True)

    test_db = BrainDatabase(db_path)
    test_llm = LocalLLMEngine(
        server_url="http://127.0.0.1:59998",  # Garantisce test deterministico e veloce
        embed_url="http://127.0.0.1:59999",
    )
    test_pipeline = IngestionPipeline(
        db=test_db,
        llm=test_llm,
        input_dir=input_dir,
        notes_dir=notes_dir,
        raw_dir=raw_dir,
        failed_dir=failed_dir,
    )
    test_watcher = InputFolderWatcher(pipeline=test_pipeline, poll_interval=60.0)
    test_rag = SecondBrainRAG(db=test_db, llm=test_llm)
    test_exporter = SearchPDFExporter(exports_dir=exports_dir)

    with patch.object(main_module, "db", test_db), \
         patch.object(main_module, "llm", test_llm), \
         patch.object(main_module, "pipeline", test_pipeline), \
         patch.object(main_module, "watcher", test_watcher), \
         patch.object(main_module, "rag", test_rag), \
         patch.object(main_module, "pdf_exporter", test_exporter), \
         patch.object(main_module, "INPUT_DIR", input_dir), \
         patch.object(main_module, "PROCESSED_DIR", processed_dir), \
         patch.object(main_module, "EXPORTS_DIR", exports_dir):

        with TestClient(main_module.app) as client:
            # Attendiamo che il primo ciclo immediato del watcher all'avvio termini sulla cartella vuota
            import time
            time.sleep(0.05)
            yield {
                "client": client,
                "db": test_db,
                "llm": test_llm,
                "pipeline": test_pipeline,
                "rag": test_rag,
                "exporter": test_exporter,
                "input_dir": input_dir,
                "notes_dir": notes_dir,
                "raw_dir": raw_dir,
                "exports_dir": exports_dir,
                "failed_dir": failed_dir,
            }


def test_scenario_1_full_ingestion_from_input_to_processed(uat_env):
    """
    Scenario 1: Ingestione completa da input/ a processed/ di un file .txt ricco di dati
    e di un PDF multipagina lungo (6 pagine, > 7.000 caratteri) con Map-Reduce.
    """
    client: TestClient = uat_env["client"]
    input_dir: Path = uat_env["input_dir"]
    raw_dir: Path = uat_env["raw_dir"]
    notes_dir: Path = uat_env["notes_dir"]
    db: BrainDatabase = uat_env["db"]

    # 1. Posizioniamo il file .txt in input/
    txt_file = input_dir / "architettura_second_brain_rag.txt"
    txt_content = (
        "# Architettura Second Brain e Metodologia CODE\n\n"
        "Il sistema Mini Second Brain organizza la conoscenza personale tramite SQLite, "
        "vettori di embedding a 384 dimensioni e note strutturate in Markdown. "
        "I dati raccolti su 120 progetti software dimostrano una riduzione del 42% nei tempi "
        "di recupero delle specifiche tecniche grazie al sistema di Auto-Backlinks e al "
        "Retrieval-Augmented Generation (RAG) locale con modelli Qwen3 GGUF.\n\n"
        "Punti cardine dell'implementazione:\n"
        "- Cattura immediata da cartella input, upload multi-file e snapshot di pagine web.\n"
        "- Sintesi gerarchica Map-Reduce per documenti PDF lunghi oltre 6.000 caratteri.\n"
        "- Grafo interattivo della conoscenza con nodi documento, tag e archi semantici."
    )
    txt_file.write_text(txt_content, encoding="utf-8")

    # 2. Posizioniamo il PDF di 6 pagine (> 7.000 caratteri) in input/
    pdf_file = input_dir / "manuale_rag_locale_6pagine.pdf"
    _build_6page_pdf(pdf_file)

    reader_check = pypdf.PdfReader(str(pdf_file))
    assert len(reader_check.pages) == 6
    extracted_total_len = sum(len(p.extract_text() or "") for p in reader_check.pages)
    assert extracted_total_len > 7000, f"Lunghezza testo PDF insufficiente: {extracted_total_len}"

    # 3. Eseguiamo la scansione via API POST /api/ingest/scan
    res = client.post("/api/ingest/scan")
    assert res.status_code == 200
    scan_data = res.json()
    assert len(scan_data["processed"]) == 2
    assert len(scan_data["failed"]) == 0

    # 4. Verifica che i file siano stati rimossi da input/ e archiviati in processed/raw/
    assert not txt_file.exists(), "Il file .txt deve essere stato rimosso da input/"
    assert not pdf_file.exists(), "Il file .pdf deve essere stato rimosso da input/"

    raw_files = list(raw_dir.iterdir())
    assert len(raw_files) >= 2
    assert any(f.suffix == ".txt" for f in raw_files)
    assert any(f.suffix == ".pdf" for f in raw_files)

    # 5. Verifica le schede Markdown in processed/notes/
    note_files = list(notes_dir.glob("*.md"))
    assert len(note_files) == 2

    for nf in note_files:
        md_text = nf.read_text(encoding="utf-8")
        assert md_text.startswith("---\n")
        assert "title:" in md_text
        assert "source_type:" in md_text
        assert "tags: [" in md_text
        assert "## Sintesi Esecutiva" in md_text
        assert "## Punti Chiave" in md_text
        assert "## Citazioni e Dati Rilevanti" in md_text
        assert "## Spunti Operativi & Idee (Metodo CODE)" in md_text
        assert "## Tag" in md_text
        assert "#" in md_text
        assert "## Collegamenti nel Second Brain (Auto-Backlinks)" in md_text

    # 6. Verifica che il PDF lungo sia stato diviso in chunk con page_num da 1 a 6 nel DB
    pdf_doc = next(item for item in scan_data["processed"] if item.get("page_count") == 6)
    pdf_doc_id = pdf_doc["doc_id"]
    uat_env["pdf_doc_id"] = pdf_doc_id

    with db._get_connection() as conn:
        chunk_rows = conn.execute(
            "SELECT chunk_index, page_num, content FROM chunks WHERE doc_id = ? ORDER BY chunk_index",
            (pdf_doc_id,),
        ).fetchall()

    assert len(chunk_rows) >= 6
    pages_present = {r["page_num"] for r in chunk_rows}
    assert pages_present == {1, 2, 3, 4, 5, 6}, f"Pagine salvate nei chunk non complete: {pages_present}"


def test_scenario_2_web_link_ingestion_accessibility_and_video_block(uat_env, local_http_server):
    """
    Scenario 2: Rifiuto categorico link YouTube/video, verifica HTTP 200 vs 403 Forbidden
    tramite server HTTP locale, e salvataggio snapshot statico + scheda Markdown.
    """
    client: TestClient = uat_env["client"]
    raw_dir: Path = uat_env["raw_dir"]
    notes_dir: Path = uat_env["notes_dir"]

    youtube_url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

    # 1. Rifiuto YouTube su /api/ingest/check-url
    chk_yt = client.post("/api/ingest/check-url", json={"url": youtube_url})
    assert chk_yt.status_code == 200
    chk_yt_data = chk_yt.json()
    assert chk_yt_data["accessible"] is False
    assert chk_yt_data["is_video"] is True
    assert "video non sono supportati" in chk_yt_data["error"].lower()

    # 2. Rifiuto YouTube su /api/ingest/url
    ing_yt = client.post("/api/ingest/url", json={"url": youtube_url})
    assert ing_yt.status_code == 400
    assert "video non sono supportati" in ing_yt.json()["detail"].lower()

    # 3. Verifica pagina protetta 403 Forbidden
    forbidden_url = f"{local_http_server}/protetto-403"
    chk_403 = client.post("/api/ingest/check-url", json={"url": forbidden_url})
    assert chk_403.status_code == 200
    chk_403_data = chk_403.json()
    assert chk_403_data["accessible"] is False
    assert chk_403_data["status_code"] == 403

    # 4. Verifica pagina accessibile 200 OK
    valid_url = f"{local_http_server}/articolo-rag-locale"
    chk_200 = client.post("/api/ingest/check-url", json={"url": valid_url})
    assert chk_200.status_code == 200
    chk_200_data = chk_200.json()
    assert chk_200_data["accessible"] is True
    assert chk_200_data["is_video"] is False
    assert "Guida Operativa al Second Brain" in chk_200_data["title"]
    assert chk_200_data["char_count"] > 200

    # 5. Importazione effettiva della pagina web con /api/ingest/url
    ing_200 = client.post("/api/ingest/url", json={"url": valid_url})
    assert ing_200.status_code == 200
    ing_data = ing_200.json()
    assert ing_data["status"] == "success"
    web_doc_id = ing_data["doc_id"]
    uat_env["web_doc_id"] = web_doc_id

    snapshot_path = Path(ing_data["raw_path"])
    note_path = Path(ing_data["note_path"])
    assert snapshot_path.is_file()
    assert snapshot_path.parent == raw_dir
    assert valid_url in snapshot_path.read_text(encoding="utf-8")

    assert note_path.is_file()
    assert note_path.parent == notes_dir
    note_md = note_path.read_text(encoding="utf-8")
    assert "Snapshot statico acquisito il" in note_md
    assert 'source_type: "web"' in note_md


def test_scenario_3_auto_backlinks_and_knowledge_graph(uat_env):
    """
    Scenario 3: Verifica i collegamenti automatici (Auto-Backlinks) nel DB e nei file Markdown
    tra le 3 fonti caricate (Testo, PDF 6 pagine, Pagina Web) e la struttura di GET /api/graph.
    """
    client: TestClient = uat_env["client"]
    db: BrainDatabase = uat_env["db"]
    notes_dir: Path = uat_env["notes_dir"]

    # Verifica che ci siano 3 documenti nel DB
    notes_res = client.get("/api/notes")
    assert notes_res.status_code == 200
    docs = notes_res.json()["documents"]
    assert len(docs) == 3

    # Verifica presenza collegamenti nella tabella links
    with db._get_connection() as conn:
        links_count = conn.execute("SELECT COUNT(*) FROM links").fetchone()[0]
    assert links_count >= 2, "Devono essere stati generati collegamenti semantici automatici tra le 3 fonti"

    # Verifica che almeno due file Markdown contengano WikiLink [[slug|Titolo]]
    wikilink_Found = 0
    for md_file in notes_dir.glob("*.md"):
        content = md_file.read_text(encoding="utf-8")
        if "[[" in content and "]]" in content:
            wikilink_Found += 1
    assert wikilink_Found >= 2, "I file Markdown devono riportare i WikiLink [[slug|Titolo]] nella sezione Auto-Backlinks"

    # Verifica GET /api/graph
    graph_res = client.get("/api/graph")
    assert graph_res.status_code == 200
    graph = graph_res.json()
    assert "nodes" in graph
    assert "edges" in graph

    doc_nodes = [n for n in graph["nodes"] if n["type"] == "document"]
    tag_nodes = [n for n in graph["nodes"] if n["type"] == "tag"]
    semantic_edges = [e for e in graph["edges"] if e["type"] == "semantic"]
    tagged_edges = [e for e in graph["edges"] if e["type"] == "tagged"]

    assert len(doc_nodes) == 3
    assert len(tag_nodes) >= 2
    assert len(semantic_edges) >= 1
    assert len(tagged_edges) >= 3


def test_scenario_4_rag_chat_citations_and_pdf_export(uat_env):
    """
    Scenario 4: Interroga il chatbot su dettagli presenti a pagina 4-5 del PDF e nella pagina web,
    verifica le citazioni con numero di pagina e controlla il PDF generato da GET /api/export/pdf.
    """
    client: TestClient = uat_env["client"]
    exports_dir: Path = uat_env["exports_dir"]

    question = (
        "Quali sono i benchmark di velocita e RAM del protocollo Qwen3-RAG con modelli GGUF "
        "e qual e la precisione Recall@5 del retrieval ibrido?"
    )
    chat_res = client.post("/api/chat", json={"question": question, "top_k": 6})
    assert chat_res.status_code == 200
    chat_data = chat_res.json()

    assert "answer_md" in chat_data
    assert "[Fonte:" in chat_data["answer_md"]
    assert "Pag." in chat_data["answer_md"]

    citations = chat_data["citations"]
    assert len(citations) >= 2

    # Verifica che tra le citazioni compaiano le pagine 4 o 5 del PDF e/o la pagina web
    cited_pages = {c["page_num"] for c in citations if c["source_type"] == "pdf"}
    assert 4 in cited_pages or 5 in cited_pages, f"Le pagine 4 o 5 del PDF devono essere citate, trovate: {cited_pages}"

    # Esporta l'ultima ricerca con GET /api/export/pdf
    pdf_res = client.get("/api/export/pdf")
    assert pdf_res.status_code == 200
    assert pdf_res.headers["content-type"] == "application/pdf"

    pdf_bytes = pdf_res.content
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 1500, f"Il PDF esportato e troppo piccolo ({len(pdf_bytes)} byte)"

    # Verifica che il file sia stato salvato anche in processed/exports/
    exported_files = list(exports_dir.glob("*.pdf"))
    assert len(exported_files) >= 1

    # Verifica leggibilita con pypdf.PdfReader e presenza della domanda e dei titoli delle fonti citate
    pdf_reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
    assert len(pdf_reader.pages) >= 1
    extracted_pdf_text = "\n".join(page.extract_text() or "" for page in pdf_reader.pages)

    assert "Qwen3-RAG" in extracted_pdf_text
    assert "Report di Ricerca" in extracted_pdf_text
    assert any(c["title"][:20] in extracted_pdf_text for c in citations)


def test_scenario_5_static_ui_packaging_and_initial_seed():
    """
    Scenario 5: Verifica gli endpoint statici UI, gli script di avvio/build dual-platform
    e popola la cartella processed/ reale con 3 fonti di esempio pronte all'uso per l'utente.
    """
    with TestClient(main_module.app) as real_client:
        # 1. Verifica HTML, CSS e JS
        res_html = real_client.get("/")
        assert res_html.status_code == 200
        html_text = res_html.text
        for required_id in (
            "view-ingest",
            "view-vault",
            "view-graph",
            "view-chat",
            "knowledge-graph",
            "btn-check-url",
            "btn-export-pdf",
        ):
            assert required_id in html_text, f"Componente UI mancante in index.html: {required_id}"

        res_css = real_client.get("/static/styles.css")
        assert res_css.status_code == 200
        assert len(res_css.text) > 1000

        res_js = real_client.get("/static/app.js")
        assert res_js.status_code == 200
        assert "setupGraphPhysics" in res_js.text
        assert "/api/export/pdf" in res_js.text

    # 2. Verifica bash -n run_linux.sh
    run_sh = BASE_DIR / "run_linux.sh"
    chk_bash = subprocess.run(["bash", "-n", str(run_sh)], capture_output=True, text=True)
    assert chk_bash.returncode == 0, f"Errore sintassi in run_linux.sh: {chk_bash.stderr}"

    # 3. Verifica python3 build_windows_portable.py --check-only
    builder_py = BASE_DIR / "build_windows_portable.py"
    chk_win = subprocess.run(
        [sys.executable, str(builder_py), "--check-only"],
        cwd=str(BASE_DIR),
        capture_output=True,
        text=True,
    )
    assert chk_win.returncode == 0, f"Errore in build_windows_portable.py: {chk_win.stderr}"

    # 4. Popola l'archivio reale processed/ con 3 note di benvenuto interconnesse se vuoto
    real_db = BrainDatabase(DB_PATH)
    real_llm = LocalLLMEngine(
        server_url="http://127.0.0.1:59998",
        embed_url="http://127.0.0.1:59999",
    )
    real_pipeline = IngestionPipeline(
        db=real_db,
        llm=real_llm,
        input_dir=INPUT_DIR,
        notes_dir=NOTES_DIR,
        raw_dir=RAW_DIR,
        failed_dir=FAILED_DIR,
    )

    existing_docs = real_db.list_documents()
    if len(existing_docs) < 3:
        seed_notes = [
            (
                "Benvenuto nel Mini Second Brain: Guida Rapida & Metodo CODE",
                "Il tuo Mini Second Brain locale è pronto all'uso. Segue la metodologia CODE "
                "(Capture, Organize, Distill, Express) per trasformare file PDF, pagine web e "
                "appunti sparsi in conoscenza strutturata e interconnessa. "
                "Copia qualsiasi documento nella cartella input/ o caricalo dall'interfaccia web "
                "per generare automaticamente sintesi esecutive, tag, citazioni e collegamenti "
                "semantici bidirezionali nel Grafo della Conoscenza.",
                "Guida di Sistema",
            ),
            (
                "Architettura RAG Locale con Citazioni Verificate e Esportazione PDF",
                "Il motore di Retrieval-Augmented Generation (RAG) combina embedding vettoriali "
                "a 384 dimensioni e ricerca lessicale su SQLite per recuperare i frammenti più "
                "rilevanti dalle tue fonti. Ogni risposta nella Chat RAG cita puntualmente il "
                "documento d'origine e il numero di pagina [Fonte: Titolo, Pag. N] e può essere "
                "esportata in un report PDF professionale nella cartella processed/exports/.",
                "Documentazione Architetturale",
            ),
            (
                "Snapshot Statici Web e Sintesi Map-Reduce per Documenti Lunghi",
                "Quando importi un link web nel Second Brain, il sistema verifica che la pagina "
                "sia accessibile e salva uno snapshot statico permanente in processed/raw/, "
                "proteggendo le tue ricerche da modifiche future o link non più attivi. "
                "I documenti PDF lunghi vengono suddivisi pagina per pagina e sintetizzati con "
                "pipeline gerarchica Map-Reduce tramite modelli LLM locali GGUF.",
                "Manuale Funzionalità",
            ),
        ]
        for title, content, origin in seed_notes:
            real_pipeline.ingest_raw_text(title=title, content=content, source_origin=origin)

        # Creiamo anche una ricerca iniziale così l'esportazione PDF immediata funziona subito
        real_rag = SecondBrainRAG(db=real_db, llm=real_llm)
        real_rag.ask("Come funziona il metodo CODE e il motore RAG con citazioni nel Mini Second Brain?")

    final_docs = real_db.list_documents()
    assert len(final_docs) >= 3
    graph_data = real_db.get_graph_data()
    assert len(graph_data["nodes"]) >= 5
    assert len(graph_data["edges"]) >= 3

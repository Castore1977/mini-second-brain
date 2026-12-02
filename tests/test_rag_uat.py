"""
UAT approfonditi per la qualità della ricerca RAG, soglia di pertinenza,
citazioni verificabili, risposta negativa su query non pertinenti e indicatore di pensiero UI.
"""
from pathlib import Path
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.database import BrainDatabase, _cosine_similarity
from app.llm_engine import LocalLLMEngine, compute_local_embedding
from app.rag_chat import SecondBrainRAG


@pytest.fixture
def rag_env(tmp_path):
    db = BrainDatabase(db_path=tmp_path / "uat_brain.db")
    llm = LocalLLMEngine(
        server_url="http://127.0.0.1:59999",  # forza test deterministico offline
        embed_url="http://127.0.0.1:59998",
        chat_model_path=None,
        embed_model_path=None,
    )
    rag = SecondBrainRAG(db=db, llm=llm)

    # Documento 1: pertinente alla query "Parlami di come tornare ad una vita più umana"
    text_umano = (
        "Riscoprire i ritmi naturali significa ridurre l'iperconnessione digitale "
        "e tornare ad una vita più umana, fatta di relazioni autentiche, ascolto e "
        "tempo lento. Limitare le notifiche e dedicare ore alla lettura profonda "
        "migliora la presenza mentale e il benessere quotidiano."
    )
    emb_umano = compute_local_embedding(text_umano, dim=384)
    db.save_document(
        title="Il Ritorno all'Umano",
        slug="il-ritorno-all-umano",
        source_type="doc",
        source_origin="IL RITORNO ALLUMANO.docx",
        content_hash="hash_umano_1",
        summary_md=text_umano,
        executive_summary="Riflessione su come tornare ad una vita più umana.",
        note_path=str(tmp_path / "umano.md"),
        raw_path=str(tmp_path / "umano.docx"),
        page_count=1,
        embedding=emb_umano,
        tags=["benessere", "digitale"],
        chunks=[
            {
                "chunk_index": 0,
                "page_num": 1,
                "section_title": "Introduzione",
                "content": text_umano,
                "embedding": emb_umano,
            }
        ],
    )

    # Documento 2: irrilevante ma pieno di stopword italiane ("di", "come", "una", "più")
    text_fisco = (
        "Guida pratica su come compilare una dichiarazione fiscale più precisa "
        "di anno in anno, con scadenze trimestrali, aliquote IVA e moduli contabili."
    )
    emb_fisco = compute_local_embedding(text_fisco, dim=384)
    db.save_document(
        title="Manuale Fiscale Trimestrale",
        slug="manuale-fiscale",
        source_type="pdf",
        source_origin="fiscale.pdf",
        content_hash="hash_fisco_2",
        summary_md=text_fisco,
        executive_summary="Scadenze e moduli IVA.",
        note_path=str(tmp_path / "fisco.md"),
        raw_path=str(tmp_path / "fisco.pdf"),
        page_count=1,
        embedding=emb_fisco,
        tags=["fisco"],
        chunks=[
            {
                "chunk_index": 0,
                "page_num": 1,
                "section_title": "Scadenze",
                "content": text_fisco,
                "embedding": emb_fisco,
            }
        ],
    )

    return db, llm, rag


def test_uat_rag_discursive_synthesis_and_citation(rag_env):
    _, _, rag = rag_env
    res = rag.ask("Parlami di come tornare ad una vita più umana")

    assert res["citations"], "Deve trovare e citare la fonte pertinente"
    cited_titles = [c["title"] for c in res["citations"]]
    assert "Il Ritorno all'Umano" in cited_titles
    assert "Manuale Fiscale Trimestrale" not in cited_titles, (
        "Un documento con sole stopword in comune non deve essere citato"
    )
    assert "[Fonte: Il Ritorno all'Umano, Pag. 1]" in res["answer_md"]
    assert "ritmi naturali" in res["answer_md"].lower() or "vita più umana" in res["answer_md"].lower()


def test_uat_rag_irrelevant_query_returns_no_match(rag_env):
    _, _, rag = rag_env
    res = rag.ask("Qual è la ricetta originale della pasta alla carbonara con guanciale?")

    assert res["citations"] == [], "Nessuna fonte deve essere citata per query fuori tema"
    assert "non ho trovato informazioni pertinenti" in res["answer_md"].lower()


def test_uat_rag_handles_mixed_embedding_dimensions_1024_vs_384(tmp_path):
    db = BrainDatabase(db_path=tmp_path / "mixed_dim.db")
    llm = LocalLLMEngine(
        server_url="http://127.0.0.1:59999",
        embed_url="http://127.0.0.1:59998",
        chat_model_path=None,
        embed_model_path=None,
    )
    rag = SecondBrainRAG(db=db, llm=llm)

    # Inserisce un chunk con embedding da 1024 dimensioni (es. Qwen3-Embedding)
    emb_1024 = np.ones(1024, dtype=np.float32).tolist()
    db.save_document(
        title="Architettura Reti Neurali",
        slug="architettura-reti-neurali",
        source_type="doc",
        source_origin="reti.docx",
        content_hash="hash_1024",
        summary_md="Le reti neurali profonde utilizzano attenzione multi-testa.",
        executive_summary="Reti neurali e attenzione.",
        note_path=str(tmp_path / "reti.md"),
        raw_path=str(tmp_path / "reti.docx"),
        page_count=1,
        embedding=emb_1024,
        tags=["ai"],
        chunks=[
            {
                "chunk_index": 0,
                "page_num": 1,
                "section_title": "Transformer",
                "content": "Le reti neurali profonde utilizzano attenzione multi-testa e transformer.",
                "embedding": emb_1024,
            }
        ],
    )

    # Verifica che _cosine_similarity non crashi su 384 vs 1024
    assert _cosine_similarity(np.ones(384, dtype=np.float32), np.ones(1024, dtype=np.float32)) == 0.0

    # Query offline (embedding 384-dim) su DB con chunk 1024-dim: deve trovare comunque via keyword
    res = rag.ask("Spiegami come funzionano le reti neurali profonde")
    assert len(res["citations"]) == 1
    assert res["citations"][0]["title"] == "Architettura Reti Neurali"


def test_uat_ui_thinking_and_live_scan_assets():
    root = Path(__file__).resolve().parent.parent
    css = (root / "app" / "static" / "styles.css").read_text(encoding="utf-8")
    js = (root / "app" / "static" / "app.js").read_text(encoding="utf-8")
    html = (root / "app" / "static" / "index.html").read_text(encoding="utf-8")

    assert ".thinking-indicator" in css
    assert ".thinking-spinner" in css
    assert "thinking-indicator" in js
    assert "pollScanProgress" in js
    assert "scan-progress-container" in html

import math
from pathlib import Path
import numpy as np
import pytest

from app.database import BrainDatabase
from app.llm_engine import LocalLLMEngine, compute_local_embedding


@pytest.fixture
def temp_db(tmp_path: Path):
    db_file = tmp_path / "test_brain.db"
    return BrainDatabase(db_file)


@pytest.fixture
def llm_engine():
    return LocalLLMEngine()


def test_compute_local_embedding():
    text1 = "Intelligenza artificiale e reti neurali per il second brain"
    text2 = "Intelligenza artificiale e modelli linguistici di grandi dimensioni"
    text3 = "Ricetta della torta di mele con cannella"

    emb1 = compute_local_embedding(text1, dim=384)
    emb2 = compute_local_embedding(text2, dim=384)
    emb3 = compute_local_embedding(text3, dim=384)

    assert len(emb1) == 384
    assert len(emb2) == 384
    assert len(emb3) == 384

    # Verify L2 norm is ~1.0
    norm1 = np.linalg.norm(np.array(emb1))
    assert math.isclose(norm1, 1.0, rel_tol=1e-4)

    # Cosine similarity between related texts should be higher than unrelated
    sim_related = np.dot(emb1, emb2)
    sim_unrelated = np.dot(emb1, emb3)
    assert sim_related > sim_unrelated


def test_database_lifecycle_and_deduplication(temp_db: BrainDatabase):
    emb1 = compute_local_embedding("Manuale di Architettura Software", dim=384)
    chunks1 = [
        {
            "chunk_index": 0,
            "page_num": 1,
            "section_title": "Introduzione",
            "content": "Questo capitolo illustra i pattern architetturali a microservizi.",
            "embedding": compute_local_embedding("pattern architetturali a microservizi"),
        },
        {
            "chunk_index": 1,
            "page_num": 2,
            "section_title": "Database",
            "content": "I database ibridi combinano relazioni SQL e vettori per ricerca semantica.",
            "embedding": compute_local_embedding("database ibridi relazioni SQL vettori"),
        },
    ]

    doc_id = temp_db.save_document(
        title="Architettura Software Moderna",
        slug="architettura-software-moderna",
        source_type="pdf",
        source_origin="manuale.pdf",
        content_hash="hash_doc_123",
        summary_md="# Architettura Software\nSintesi completa.",
        executive_summary="Una guida pratica ai sistemi distribuiti moderni.",
        note_path="/notes/architettura.md",
        raw_path="/raw/manuale.pdf",
        page_count=2,
        embedding=emb1,
        tags=["architettura", "software", "microservizi"],
        chunks=chunks1,
    )

    assert doc_id > 0

    # Deduplication test
    dup = temp_db.find_by_hash("hash_doc_123")
    assert dup is not None
    assert dup["id"] == doc_id
    assert dup["title"] == "Architettura Software Moderna"
    assert "software" in dup["tags"]

    not_found = temp_db.find_by_hash("hash_inesistente")
    assert not_found is None

    # Get document details
    doc = temp_db.get_document(doc_id)
    assert doc is not None
    assert doc["chunks_count"] == 2
    assert "architettura" in doc["tags"]

    # Update document
    updated = temp_db.update_document(
        doc_id=doc_id,
        title="Architettura Software Aggiornata",
        summary_md="# Titolo Aggiornato",
        executive_summary="Sintesi aggiornata con successo.",
        tags=["architettura", "cloud"],
    )
    assert updated is True

    doc_updated = temp_db.get_document(doc_id)
    assert doc_updated["title"] == "Architettura Software Aggiornata"
    assert "cloud" in doc_updated["tags"]
    assert "microservizi" not in doc_updated["tags"]


def test_links_and_graph_data(temp_db: BrainDatabase):
    emb_ai1 = compute_local_embedding("Machine learning e deep learning con trasformatori", dim=384)
    emb_ai2 = compute_local_embedding("Reti neurali e modelli di linguaggio deep learning", dim=384)
    emb_cook = compute_local_embedding("Ricette di cucina mediterranea e pasta fatta in casa", dim=384)

    doc1_id = temp_db.save_document(
        title="Deep Learning Avanzato",
        slug="deep-learning-avanzato",
        source_type="text",
        source_origin="ai1.txt",
        content_hash="hash_ai1",
        summary_md="Sintesi AI 1",
        executive_summary="Sintesi Deep Learning.",
        note_path="/notes/ai1.md",
        raw_path="/raw/ai1.txt",
        page_count=1,
        embedding=emb_ai1,
        tags=["ai", "deep-learning"],
        chunks=[],
    )

    doc2_id = temp_db.save_document(
        title="Modelli di Linguaggio",
        slug="modelli-di-linguaggio",
        source_type="text",
        source_origin="ai2.txt",
        content_hash="hash_ai2",
        summary_md="Sintesi AI 2",
        executive_summary="Sintesi NLP.",
        note_path="/notes/ai2.md",
        raw_path="/raw/ai2.txt",
        page_count=1,
        embedding=emb_ai2,
        tags=["ai", "nlp"],
        chunks=[],
    )

    doc3_id = temp_db.save_document(
        title="Guida alla Cucina",
        slug="guida-alla-cucina",
        source_type="text",
        source_origin="cook.txt",
        content_hash="hash_cook",
        summary_md="Sintesi Cucina",
        executive_summary="Cucina sana.",
        note_path="/notes/cook.md",
        raw_path="/raw/cook.txt",
        page_count=1,
        embedding=emb_cook,
        tags=["cucina"],
        chunks=[],
    )

    # Compute links for doc1
    related = temp_db.compute_and_save_links(doc1_id, threshold=0.2)
    assert len(related) >= 1
    # doc2 should be related because of semantic similarity and shared 'ai' tag
    related_ids = [r["id"] for r in related]
    assert doc2_id in related_ids

    # Check backlinks on doc2
    doc2_info = temp_db.get_document(doc2_id)
    assert doc2_info is not None
    backlink_ids = [b["target_doc_id"] for b in doc2_info["backlinks"]]
    assert doc1_id in backlink_ids

    # Graph data
    graph = temp_db.get_graph_data()
    assert "nodes" in graph
    assert "edges" in graph
    node_ids = [n["id"] for n in graph["nodes"]]
    assert f"doc_{doc1_id}" in node_ids
    assert f"doc_{doc2_id}" in node_ids
    assert f"doc_{doc3_id}" in node_ids
    assert any(n["type"] == "tag" and n["label"] == "ai" for n in graph["nodes"])

    # List tags count
    tags_list = temp_db.list_tags()
    ai_tag = next((t for t in tags_list if t["name"] == "ai"), None)
    assert ai_tag is not None
    assert ai_tag["doc_count"] == 2


def test_chunk_search_and_search_history(temp_db: BrainDatabase):
    emb = compute_local_embedding("Documento di test per ricerca", dim=384)
    chunks = [
        {
            "chunk_index": 0,
            "page_num": 1,
            "section_title": "Concetto Chiave",
            "content": "La memoria a lungo termine per sviluppatori aumenta esponenzialmente la produttività.",
            "embedding": compute_local_embedding("memoria a lungo termine sviluppatori produttivita"),
        },
        {
            "chunk_index": 1,
            "page_num": 2,
            "section_title": "Dettagli Operativi",
            "content": "Utilizzare SQLite in modalità locale permette di operare senza dipendenze cloud complesse.",
            "embedding": compute_local_embedding("SQLite modalita locale senza dipendenze cloud"),
        },
    ]

    doc_id = temp_db.save_document(
        title="Produttività con Second Brain",
        slug="produttivita-second-brain",
        source_type="web",
        source_origin="https://example.com/productivity",
        content_hash="hash_prod_1",
        summary_md="Sintesi produttività.",
        executive_summary="Approfondimento su memoria e produttività.",
        note_path="/notes/prod.md",
        raw_path="/raw/prod.html",
        page_count=2,
        embedding=emb,
        tags=["produttivita", "sqlite"],
        chunks=chunks,
    )

    # Search chunks
    q_emb = compute_local_embedding("memoria sviluppatori produttività")
    results = temp_db.search_chunks(
        query_embedding=q_emb,
        query_text="memoria sviluppatori produttività",
        top_k=2,
        tag_filter="produttivita",
    )

    assert len(results) > 0
    top_hit = results[0]
    assert top_hit["doc_id"] == doc_id
    assert "produttività" in top_hit["content"]
    assert top_hit["score"] > 0.3

    # Search history
    history_id = temp_db.save_search_result(
        query="Come funziona la memoria per sviluppatori?",
        answer_md="Funziona memorizzando frammenti con SQLite [Fonte: Produttività con Second Brain, Pag. 1].",
        citations=[{"citation_label": "Fonte: Produttività con Second Brain, Pag. 1", "doc_id": doc_id}],
        tags_filter=["produttivita"],
    )
    assert history_id > 0

    last_res = temp_db.get_last_search_result()
    assert last_res is not None
    assert last_res["query"] == "Come funziona la memoria per sviluppatori?"
    assert len(last_res["citations"]) == 1
    assert last_res["tags_filter"] == ["produttivita"]

    # Delete doc test
    deleted = temp_db.delete_document(doc_id)
    assert deleted is True
    assert temp_db.get_document(doc_id) is None


def test_llm_engine_offline_capabilities(llm_engine: LocalLLMEngine):
    # Test status
    status = llm_engine.get_status()
    assert "server_online" in status
    assert "server_url" in status
    assert "local_gguf_files" in status

    # Test chunk summarization fallback
    sample_text = (
        "Il Second Brain è una metodologia di gestione della conoscenza personale. "
        "Permette di salvare note, documenti e idee in un archivio ricercabile. "
        "Questo approccio riduce il carico cognitivo e stimola la creatività."
    )
    chunk_summary = llm_engine.summarize_chunk(sample_text, page_info="Pag. 3")
    assert "Pag. 3" in chunk_summary
    assert len(chunk_summary) > 20

    # Test structured note synthesis fallback
    raw_content = (
        "Rapporto 2026 sull'efficienza cognitiva nei team di ingegneria. "
        "Lo studio ha coinvolto oltre 450 ingegneri evidenziando un incremento del 35% nella velocità di rilascio. "
        "«La centralizzazione delle note aziendali elimina ore di ricerca ridondante», afferma il report. "
        "Punti chiave: standardizzazione formati, indicizzazione vettoriale locale e automazione cartelle."
    )
    note_dict = llm_engine.synthesize_second_brain_note(
        title="Rapporto Efficienza Cognitiva 2026",
        raw_text_or_chunk_summaries=raw_content,
        source_type="pdf",
        source_origin="rapporto_efficienza.pdf",
    )

    assert "title" in note_dict
    assert "executive_summary" in note_dict
    assert len(note_dict["executive_summary"]) > 0
    assert "key_points" in note_dict
    assert isinstance(note_dict["key_points"], list)
    assert len(note_dict["key_points"]) > 0
    assert "quotes_and_data" in note_dict
    assert "actionable_insights" in note_dict
    assert "tags" in note_dict
    assert len(note_dict["tags"]) >= 2
    # Verify tags format
    for t in note_dict["tags"]:
        assert t.islower()
        assert not t.startswith("#")

    # Test RAG answering fallback with explicit citation
    retrieved_chunks = [
        {
            "doc_id": 10,
            "doc_title": "Manuale Second Brain",
            "slug": "manuale-second-brain",
            "page_num": 4,
            "section_title": "Architettura Ibrida",
            "content": "La combinazione di ricerca semantica ed esatta garantisce il recupero delle informazioni anche con query incomplete.",
            "score": 0.89,
        }
    ]

    rag_response = llm_engine.answer_with_rag(
        question="Quali sono i vantaggi della ricerca ibrida?",
        retrieved_chunks=retrieved_chunks,
    )

    assert "answer_md" in rag_response
    assert "citations" in rag_response
    assert len(rag_response["citations"]) == 1
    assert "Fonte: Manuale Second Brain, Pag. 4" in rag_response["answer_md"]
    assert rag_response["citations"][0]["doc_id"] == 10

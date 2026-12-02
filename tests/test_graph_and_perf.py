from pathlib import Path
from app.database import BrainDatabase
from app.llm_engine import LocalLLMEngine


def test_graph_data_includes_summaries_and_tag_info(tmp_path: Path):
    db = BrainDatabase(tmp_path / "test_graph.db")
    doc_id = db.save_document(
        slug="nota-test",
        title="Nota di Prova",
        source_type="text",
        source_origin="manuale",
        content_hash="hash123",
        summary_md="Sintesi markdown",
        executive_summary="Questo è il riassunto esecutivo della nota.",
        note_path=str(tmp_path / "nota.md"),
        raw_path="",
        page_count=1,
        tags=["ai", "python"],
        embedding=[0.1] * 384,
        chunks=[],
    )
    assert doc_id > 0

    graph = db.get_graph_data()
    doc_nodes = [n for n in graph["nodes"] if n["type"] == "document"]
    tag_nodes = [n for n in graph["nodes"] if n["type"] == "tag"]

    assert len(doc_nodes) == 1
    assert doc_nodes[0]["id"] == f"doc_{doc_id}"
    assert doc_nodes[0]["summary"] == "Questo è il riassunto esecutivo della nota."
    assert doc_nodes[0]["created_at"] != ""

    assert len(tag_nodes) == 2
    for tn in tag_nodes:
        assert tn["id"].startswith("tag_")
        assert tn["count"] == 1
        assert "Clicca per filtrare" in tn["summary"]


def test_database_wal_mode_enabled(tmp_path: Path):
    db = BrainDatabase(tmp_path / "test_wal.db")
    with db._get_connection() as conn:
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
    assert str(mode).lower() == "wal"


def test_llm_engine_caches_status_and_reuses_clients():
    engine = LocalLLMEngine(server_url="http://127.0.0.1:59999")
    assert hasattr(engine, "_chat_client")
    assert hasattr(engine, "_embed_client")
    assert hasattr(engine, "_status_client")
    status = engine.get_status()
    assert status["server_online"] is False
    assert engine._gguf_cache_ts > 0

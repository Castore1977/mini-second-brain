"""
Motore RAG con citazioni verificabili e arricchimento con collegamenti del Second Brain.
"""
from __future__ import annotations

import datetime
from typing import Optional

from app.database import BrainDatabase
from app.llm_engine import LocalLLMEngine


class SecondBrainRAG:
    def __init__(self, db: BrainDatabase, llm: LocalLLMEngine) -> None:
        self.db = db
        self.llm = llm

    def ask(
        self,
        question: str,
        tag_filter: Optional[str] = None,
        source_type: Optional[str] = None,
        top_k: int = 6,
        chat_history: Optional[list[dict]] = None,
    ) -> dict:
        """
        Esegue la pipeline RAG:
        1. Calcolo embedding semantico della query.
        2. Recupero ibrido chunk (semantico + lessicale + filtri).
        3. Arricchimento contesto e citazioni con collegamenti (backlink/interlink).
        4. Risposta RAG generata da LLM con citazioni [Fonte: <Titolo>, Pag. <N>].
        5. Persistenza della ricerca e restituzione metadati strutturati.
        """
        clean_question = question.strip()
        if not clean_question:
            return {
                "search_id": 0,
                "question": "",
                "answer_md": "Domanda vuota.",
                "citations": [],
                "related_notes": [],
                "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            }

        # 1. Calcolo embedding
        query_emb = self.llm.compute_embedding(clean_question)

        # 2. Ricerca chunk con filtro di pertinenza minima
        raw_chunks = self.db.search_chunks(
            query_embedding=query_emb,
            query_text=clean_question,
            top_k=top_k,
            tag_filter=tag_filter,
            source_type=source_type,
        )
        MIN_RELEVANCE_SCORE = 0.20
        top_score = raw_chunks[0].get("score", 0.0) if raw_chunks else 0.0
        min_threshold = max(MIN_RELEVANCE_SCORE, top_score * 0.5)
        retrieved_chunks = [c for c in raw_chunks if c.get("score", 0.0) >= min_threshold]

        if not retrieved_chunks:
            now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
            no_match_msg = (
                "Non ho trovato informazioni pertinenti nelle fonti presenti nel Second Brain "
                "per rispondere alla tua domanda."
            )
            tags_filter = [tag_filter] if tag_filter else []
            search_id = self.db.save_search_result(
                query=clean_question,
                answer_md=no_match_msg,
                citations=[],
                tags_filter=tags_filter,
            )
            return {
                "search_id": search_id,
                "question": clean_question,
                "answer_md": no_match_msg,
                "citations": [],
                "related_notes": [],
                "created_at": now_iso,
            }

        # 3. Mappatura documenti unici e collegamenti Second Brain
        found_doc_ids = list(dict.fromkeys(chunk["doc_id"] for chunk in retrieved_chunks))
        doc_cache: dict[int, dict] = {}
        related_notes_map: dict[int, list[dict]] = {}

        for doc_id in found_doc_ids:
            doc_data = self.db.get_document(doc_id)
            if doc_data:
                doc_cache[doc_id] = doc_data
                # Estraiamo i collegamenti verso altre note (outbound e inbound)
                links = doc_data.get("backlinks") or doc_data.get("links") or []
                related_notes_map[doc_id] = [
                    {
                        "target_doc_id": l.get("target_doc_id") or l.get("id"),
                        "target_title": l.get("target_title") or l.get("title", ""),
                        "target_slug": l.get("target_slug") or l.get("slug", ""),
                        "similarity": l.get("similarity", 0.0),
                        "reason": l.get("reason", ""),
                    }
                    for l in links
                ]

        # 4. Sintesi RAG tramite LLM Engine
        rag_output = self.llm.answer_with_rag(
            question=clean_question,
            retrieved_chunks=retrieved_chunks,
            chat_history=chat_history,
        )
        answer_md = rag_output.get("answer_md", "")

        # 5. Costruzione citazioni verificate strutturate
        citations = []
        seen_citations = set()
        for chunk in retrieved_chunks:
            doc_id = chunk["doc_id"]
            page_num = chunk.get("page_num", 1)
            citation_key = (doc_id, page_num, chunk.get("section_title", ""))
            if citation_key in seen_citations:
                continue
            seen_citations.add(citation_key)

            doc_info = doc_cache.get(doc_id, {})
            excerpt = (chunk.get("content") or "").strip()
            if len(excerpt) > 350:
                excerpt = excerpt[:350] + "..."

            citations.append(
                {
                    "doc_id": doc_id,
                    "title": chunk.get("doc_title") or doc_info.get("title", f"Documento #{doc_id}"),
                    "slug": chunk.get("slug") or doc_info.get("slug", ""),
                    "source_type": chunk.get("source_type") or doc_info.get("source_type", "text"),
                    "source_origin": chunk.get("source_origin") or doc_info.get("source_origin", ""),
                    "page_num": page_num,
                    "excerpt": excerpt,
                    "score": chunk.get("score", 0.0),
                    "related_links": related_notes_map.get(doc_id, [])[:3],
                }
            )

        # Raccogliamo tutte le note collegate emergenti
        all_related_notes: list[dict] = []
        seen_targets = set(found_doc_ids)
        for doc_id, links in related_notes_map.items():
            for link in links:
                t_id = link["target_doc_id"]
                if t_id not in seen_targets:
                    seen_targets.add(t_id)
                    all_related_notes.append(link)

        # 6. Salvataggio nel DB
        tags_filter = [tag_filter] if tag_filter else []
        search_id = self.db.save_search_result(
            query=clean_question,
            answer_md=answer_md,
            citations=citations,
            tags_filter=tags_filter,
        )

        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        return {
            "search_id": search_id,
            "question": clean_question,
            "answer_md": answer_md,
            "citations": citations,
            "related_notes": all_related_notes,
            "created_at": now_iso,
        }

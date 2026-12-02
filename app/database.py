import datetime
import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Optional, Union

import numpy as np

from app.config import DB_PATH


def _serialize_embedding(emb: Optional[Union[list[float], np.ndarray]]) -> Optional[bytes]:
    if emb is None:
        return None
    arr = np.asarray(emb, dtype=np.float32)
    if arr.size == 0:
        return None
    return arr.tobytes()


def _deserialize_embedding(blob: Optional[bytes]) -> Optional[np.ndarray]:
    if not blob:
        return None
    return np.frombuffer(blob, dtype=np.float32)


def _cosine_similarity(vec_a: np.ndarray, vec_b: np.ndarray) -> float:
    if vec_a.size == 0 or vec_b.size == 0 or vec_a.shape != vec_b.shape:
        return 0.0
    norm_a = np.linalg.norm(vec_a)
    norm_b = np.linalg.norm(vec_b)
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return float(np.dot(vec_a, vec_b) / (norm_a * norm_b))


_STOPWORDS = frozenset({
    "il", "lo", "la", "i", "gli", "le", "un", "uno", "una", "di", "a", "da", "in",
    "con", "su", "per", "tra", "fra", "del", "dello", "della", "dei", "degli", "delle",
    "al", "allo", "alla", "ai", "agli", "alle", "dal", "dallo", "dalla", "dai", "dagli",
    "dalle", "nel", "nello", "nella", "nei", "negli", "nelle", "sul", "sullo", "sulla",
    "sui", "sugli", "sulle", "e", "ed", "o", "od", "ma", "che", "chi", "cui", "come",
    "dove", "quando", "quanto", "quale", "quali", "questo", "questa", "questi", "queste",
    "quello", "quella", "quelli", "quelle", "più", "meno", "molto", "poco", "tutto",
    "tutti", "tutte", "essere", "avere", "fare", "dire", "parlare", "parlami", "spiega",
    "spiegami", "dimmi", "cosa", "sono", "è", "si", "no", "non", "ad", "al", "se",
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "what",
    "how", "about", "into", "your", "have", "has",
})


def _extract_keywords(text: str) -> set[str]:
    tokens = re.findall(r"\w+", text.lower())
    return {t for t in tokens if len(t) >= 3 and t not in _STOPWORDS}


def _lexical_similarity(query_text: str, content: str) -> float:
    if not query_text or not content:
        return 0.0
    query_tokens = _extract_keywords(query_text)
    if not query_tokens:
        query_tokens = {t for t in re.findall(r"\w+", query_text.lower()) if len(t) >= 2}
    content_tokens = _extract_keywords(content)
    if not query_tokens or not content_tokens:
        return 0.0
    overlap = len(query_tokens.intersection(content_tokens))
    return overlap / len(query_tokens)


class BrainDatabase:
    def __init__(self, db_path: Path = DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.execute("PRAGMA temp_store = MEMORY;")
        conn.execute("PRAGMA cache_size = -16000;")
        return conn

    def _init_db(self) -> None:
        with self._get_connection() as conn:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS documents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    slug TEXT UNIQUE,
                    title TEXT,
                    source_type TEXT,
                    source_origin TEXT,
                    content_hash TEXT UNIQUE,
                    summary_md TEXT,
                    executive_summary TEXT,
                    note_path TEXT,
                    raw_path TEXT,
                    page_count INTEGER DEFAULT 1,
                    embedding BLOB,
                    created_at TEXT,
                    updated_at TEXT
                );

                CREATE TABLE IF NOT EXISTS chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    doc_id INTEGER,
                    chunk_index INTEGER,
                    page_num INTEGER DEFAULT 1,
                    section_title TEXT,
                    content TEXT,
                    embedding BLOB,
                    FOREIGN KEY(doc_id) REFERENCES documents(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS tags (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT UNIQUE
                );

                CREATE TABLE IF NOT EXISTS document_tags (
                    doc_id INTEGER,
                    tag_id INTEGER,
                    PRIMARY KEY(doc_id, tag_id),
                    FOREIGN KEY(doc_id) REFERENCES documents(id) ON DELETE CASCADE,
                    FOREIGN KEY(tag_id) REFERENCES tags(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS links (
                    source_doc_id INTEGER,
                    target_doc_id INTEGER,
                    similarity REAL,
                    reason TEXT,
                    PRIMARY KEY(source_doc_id, target_doc_id),
                    FOREIGN KEY(source_doc_id) REFERENCES documents(id) ON DELETE CASCADE,
                    FOREIGN KEY(target_doc_id) REFERENCES documents(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS search_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    query TEXT,
                    answer_md TEXT,
                    citations_json TEXT,
                    tags_filter_json TEXT,
                    created_at TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_documents_hash ON documents(content_hash);
                CREATE INDEX IF NOT EXISTS idx_chunks_doc_id ON chunks(doc_id);
                """
            )

    def find_by_hash(self, content_hash: str) -> Optional[dict]:
        with self._get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM documents WHERE content_hash = ?", (content_hash,)
            ).fetchone()
            if not row:
                return None
            doc = dict(row)
            doc["tags"] = self._get_doc_tags(conn, doc["id"])
            return doc

    def _get_doc_tags(self, conn: sqlite3.Connection, doc_id: int) -> list[str]:
        rows = conn.execute(
            """
            SELECT t.name FROM tags t
            JOIN document_tags dt ON t.id = dt.tag_id
            WHERE dt.doc_id = ?
            ORDER BY t.name
            """,
            (doc_id,),
        ).fetchall()
        return [r["name"] for r in rows]

    def _sync_tags(self, conn: sqlite3.Connection, doc_id: int, tags: list[str]) -> None:
        conn.execute("DELETE FROM document_tags WHERE doc_id = ?", (doc_id,))
        for tag in tags:
            clean_tag = tag.strip().lower().lstrip("#")
            if not clean_tag:
                continue
            conn.execute("INSERT OR IGNORE INTO tags (name) VALUES (?)", (clean_tag,))
            tag_row = conn.execute("SELECT id FROM tags WHERE name = ?", (clean_tag,)).fetchone()
            if tag_row:
                conn.execute(
                    "INSERT OR IGNORE INTO document_tags (doc_id, tag_id) VALUES (?, ?)",
                    (doc_id, tag_row["id"]),
                )

    def save_document(
        self,
        title: str,
        slug: str,
        source_type: str,
        source_origin: str,
        content_hash: str,
        summary_md: str,
        executive_summary: str,
        note_path: str,
        raw_path: str,
        page_count: int,
        embedding: Optional[list[float]],
        tags: list[str],
        chunks: list[dict],
    ) -> int:
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        emb_blob = _serialize_embedding(embedding)

        with self._get_connection() as conn:
            # Handle unique slug collision
            base_slug = slug
            collision_count = 1
            while True:
                existing = conn.execute("SELECT id FROM documents WHERE slug = ?", (slug,)).fetchone()
                if not existing:
                    break
                slug = f"{base_slug}-{collision_count}"
                collision_count += 1

            cursor = conn.execute(
                """
                INSERT INTO documents (
                    slug, title, source_type, source_origin, content_hash,
                    summary_md, executive_summary, note_path, raw_path,
                    page_count, embedding, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    slug,
                    title,
                    source_type,
                    source_origin,
                    content_hash,
                    summary_md,
                    executive_summary,
                    str(note_path),
                    str(raw_path),
                    page_count,
                    emb_blob,
                    now,
                    now,
                ),
            )
            doc_id = cursor.lastrowid

            # Insert chunks
            for idx, chunk in enumerate(chunks):
                c_emb = chunk.get("embedding")
                c_blob = _serialize_embedding(c_emb)
                conn.execute(
                    """
                    INSERT INTO chunks (
                        doc_id, chunk_index, page_num, section_title, content, embedding
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        doc_id,
                        chunk.get("chunk_index", idx),
                        chunk.get("page_num", 1),
                        chunk.get("section_title", f"Sezione {idx + 1}"),
                        chunk.get("content", ""),
                        c_blob,
                    ),
                )

            # Sync tags
            self._sync_tags(conn, doc_id, tags)

        return doc_id

    def update_document(
        self,
        doc_id: int,
        title: str,
        summary_md: str,
        executive_summary: str,
        tags: list[str],
    ) -> bool:
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with self._get_connection() as conn:
            cursor = conn.execute(
                """
                UPDATE documents
                SET title = ?, summary_md = ?, executive_summary = ?, updated_at = ?
                WHERE id = ?
                """,
                (title, summary_md, executive_summary, now, doc_id),
            )
            if cursor.rowcount == 0:
                return False
            self._sync_tags(conn, doc_id, tags)
            return True

    def delete_document(self, doc_id: int) -> bool:
        with self._get_connection() as conn:
            conn.execute("DELETE FROM links WHERE source_doc_id = ? OR target_doc_id = ?", (doc_id, doc_id))
            conn.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
            conn.execute("DELETE FROM document_tags WHERE doc_id = ?", (doc_id,))
            cursor = conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
            # Pulisce eventuali tag rimasti orfani
            conn.execute("DELETE FROM tags WHERE id NOT IN (SELECT DISTINCT tag_id FROM document_tags)")
            return cursor.rowcount > 0

    def delete_all_documents(self) -> int:
        with self._get_connection() as conn:
            count_row = conn.execute("SELECT COUNT(*) FROM documents").fetchone()
            total = count_row[0] if count_row else 0
            conn.execute("DELETE FROM links")
            conn.execute("DELETE FROM chunks")
            conn.execute("DELETE FROM document_tags")
            conn.execute("DELETE FROM tags")
            conn.execute("DELETE FROM documents")
            return total

    def get_document(self, doc_id: int) -> Optional[dict]:
        with self._get_connection() as conn:
            row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
            if not row:
                return None
            doc = dict(row)
            doc["tags"] = self._get_doc_tags(conn, doc_id)

            # Chunks count
            chunk_row = conn.execute(
                "SELECT COUNT(*) as count FROM chunks WHERE doc_id = ?", (doc_id,)
            ).fetchone()
            doc["chunks_count"] = chunk_row["count"] if chunk_row else 0

            # Backlinks / Links
            link_rows = conn.execute(
                """
                SELECT l.target_doc_id, l.similarity, l.reason, d.title, d.slug, d.source_type
                FROM links l
                JOIN documents d ON d.id = l.target_doc_id
                WHERE l.source_doc_id = ?
                ORDER BY l.similarity DESC
                """,
                (doc_id,),
            ).fetchall()
            doc["backlinks"] = [dict(lr) for lr in link_rows]
            return doc

    def list_documents(
        self,
        tag: Optional[str] = None,
        source_type: Optional[str] = None,
        search_query: Optional[str] = None,
    ) -> list[dict]:
        query = """
            SELECT DISTINCT d.*
            FROM documents d
        """
        joins = []
        conditions = []
        params: list[Any] = []

        if tag:
            clean_tag = tag.strip().lower().lstrip("#")
            joins.append("JOIN document_tags dt ON d.id = dt.doc_id")
            joins.append("JOIN tags t ON t.id = dt.tag_id")
            conditions.append("t.name = ?")
            params.append(clean_tag)

        if source_type:
            conditions.append("d.source_type = ?")
            params.append(source_type)

        if search_query:
            conditions.append(
                "(d.title LIKE ? OR d.summary_md LIKE ? OR d.executive_summary LIKE ?)"
            )
            wildcard = f"%{search_query}%"
            params.extend([wildcard, wildcard, wildcard])

        if joins:
            query += " " + " ".join(joins)
        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        query += " ORDER BY d.created_at DESC"

        with self._get_connection() as conn:
            rows = conn.execute(query, params).fetchall()
            docs = []
            for r in rows:
                doc = dict(r)
                doc["tags"] = self._get_doc_tags(conn, doc["id"])
                chunk_row = conn.execute(
                    "SELECT COUNT(*) as count FROM chunks WHERE doc_id = ?", (doc["id"],)
                ).fetchone()
                doc["chunks_count"] = chunk_row["count"] if chunk_row else 0
                docs.append(doc)
            return docs

    def list_tags(self) -> list[dict]:
        with self._get_connection() as conn:
            rows = conn.execute(
                """
                SELECT t.id, t.name, COUNT(dt.doc_id) as doc_count
                FROM tags t
                LEFT JOIN document_tags dt ON t.id = dt.tag_id
                GROUP BY t.id, t.name
                ORDER BY doc_count DESC, t.name ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def compute_and_save_links(self, doc_id: int, threshold: float = 0.35) -> list[dict]:
        with self._get_connection() as conn:
            target_row = conn.execute(
                "SELECT id, title, slug, embedding FROM documents WHERE id = ?", (doc_id,)
            ).fetchone()
            if not target_row:
                return []

            target_emb = _deserialize_embedding(target_row["embedding"])
            target_tags = set(self._get_doc_tags(conn, doc_id))

            other_rows = conn.execute(
                "SELECT id, title, slug, embedding FROM documents WHERE id != ?", (doc_id,)
            ).fetchall()

            # Remove previous links involving this doc_id
            conn.execute("DELETE FROM links WHERE source_doc_id = ? OR target_doc_id = ?", (doc_id, doc_id))

            related: list[dict] = []

            for other in other_rows:
                other_id = other["id"]
                other_emb = _deserialize_embedding(other["embedding"])
                other_tags = set(self._get_doc_tags(conn, other_id))

                sim = 0.0
                if target_emb is not None and other_emb is not None:
                    sim = _cosine_similarity(target_emb, other_emb)

                shared_tags = target_tags.intersection(other_tags)
                tag_bonus = min(0.3, len(shared_tags) * 0.1)
                combined_score = round(min(1.0, sim + tag_bonus), 4)

                reasons = []
                if sim >= 0.2:
                    reasons.append(f"Similarità semantica ({sim:.2f})")
                if shared_tags:
                    reasons.append(f"Tag condivisi: {', '.join(sorted(shared_tags))}")
                reason_str = " | ".join(reasons) if reasons else "Correlazione rilevata"

                if combined_score >= threshold:
                    # Save bidirectional links
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO links (source_doc_id, target_doc_id, similarity, reason)
                        VALUES (?, ?, ?, ?)
                        """,
                        (doc_id, other_id, combined_score, reason_str),
                    )
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO links (source_doc_id, target_doc_id, similarity, reason)
                        VALUES (?, ?, ?, ?)
                        """,
                        (other_id, doc_id, combined_score, reason_str),
                    )
                    related.append(
                        {
                            "id": other_id,
                            "title": other["title"],
                            "slug": other["slug"],
                            "similarity": combined_score,
                            "reason": reason_str,
                        }
                    )

            related.sort(key=lambda x: x["similarity"], reverse=True)
            return related

    def search_chunks(
        self,
        query_embedding: Optional[list[float]],
        query_text: str,
        top_k: int = 6,
        tag_filter: Optional[str] = None,
        source_type: Optional[str] = None,
    ) -> list[dict]:
        q_emb = np.asarray(query_embedding, dtype=np.float32) if query_embedding is not None else None

        query = """
            SELECT
                c.id as chunk_id,
                c.doc_id,
                c.chunk_index,
                c.page_num,
                c.section_title,
                c.content,
                c.embedding as chunk_embedding,
                d.title as doc_title,
                d.slug,
                d.source_type,
                d.source_origin
            FROM chunks c
            JOIN documents d ON d.id = c.doc_id
        """
        joins = []
        conditions = []
        params: list[Any] = []

        if tag_filter:
            clean_tag = tag_filter.strip().lower().lstrip("#")
            joins.append("JOIN document_tags dt ON d.id = dt.doc_id")
            joins.append("JOIN tags t ON t.id = dt.tag_id")
            conditions.append("t.name = ?")
            params.append(clean_tag)

        if source_type:
            conditions.append("d.source_type = ?")
            params.append(source_type)

        if joins:
            query += " " + " ".join(joins)
        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        with self._get_connection() as conn:
            rows = conn.execute(query, params).fetchall()

            scored_results = []
            for r in rows:
                row_dict = dict(r)
                chunk_emb_blob = row_dict.pop("chunk_embedding", None)
                chunk_emb = _deserialize_embedding(chunk_emb_blob)

                cos_sim = 0.0
                has_compatible_emb = (
                    q_emb is not None
                    and chunk_emb is not None
                    and q_emb.size > 0
                    and q_emb.shape == chunk_emb.shape
                )
                if has_compatible_emb:
                    cos_sim = _cosine_similarity(q_emb, chunk_emb)

                searchable_text = f"{row_dict.get('doc_title', '')} {row_dict['content']}"
                lex_sim = _lexical_similarity(query_text, searchable_text)

                if has_compatible_emb:
                    # Combined score: 65% vector similarity + 35% lexical keyword match
                    final_score = round(float(0.65 * max(0.0, cos_sim) + 0.35 * max(0.0, lex_sim)), 4)
                else:
                    # Fallback when embedding dimensions don't match (e.g. 384 vs 1024)
                    final_score = round(float(max(0.0, lex_sim)), 4)

                row_dict["score"] = final_score
                scored_results.append(row_dict)

            scored_results.sort(key=lambda x: x["score"], reverse=True)
            return scored_results[:top_k]

    def get_graph_data(self) -> dict:
        with self._get_connection() as conn:
            doc_rows = conn.execute(
                """
                SELECT id, slug, title, source_type, executive_summary, summary_md, created_at
                FROM documents
                ORDER BY id
                """
            ).fetchall()
            tag_rows = conn.execute(
                """
                SELECT t.id, t.name, COUNT(dt.doc_id) as doc_count
                FROM tags t
                JOIN document_tags dt ON t.id = dt.tag_id
                GROUP BY t.id, t.name
                HAVING doc_count > 0
                """
            ).fetchall()

            nodes = []
            for d in doc_rows:
                raw_summary = (d["executive_summary"] or d["summary_md"] or "").strip()
                clean_summary = " ".join(raw_summary.split())
                if len(clean_summary) > 220:
                    clean_summary = clean_summary[:217] + "..."
                nodes.append(
                    {
                        "id": f"doc_{d['id']}",
                        "type": "document",
                        "label": d["title"],
                        "slug": d["slug"],
                        "source_type": d["source_type"],
                        "summary": clean_summary,
                        "created_at": d["created_at"] or "",
                    }
                )

            for t in tag_rows:
                nodes.append(
                    {
                        "id": f"tag_{t['id']}",
                        "type": "tag",
                        "label": t["name"],
                        "count": t["doc_count"],
                        "summary": f"Tag collegato a {t['doc_count']} note nel Second Brain. Clicca per filtrare nel Vault.",
                    }
                )

            # Edges from links (deduplicate undirected edges)
            link_rows = conn.execute(
                "SELECT source_doc_id, target_doc_id, similarity, reason FROM links WHERE source_doc_id < target_doc_id"
            ).fetchall()
            edges = []
            for l in link_rows:
                edges.append(
                    {
                        "source": f"doc_{l['source_doc_id']}",
                        "target": f"doc_{l['target_doc_id']}",
                        "type": "semantic",
                        "weight": l["similarity"],
                        "reason": l["reason"],
                    }
                )

            # Edges from document_tags
            dt_rows = conn.execute("SELECT doc_id, tag_id FROM document_tags").fetchall()
            for dt in dt_rows:
                edges.append(
                    {
                        "source": f"doc_{dt['doc_id']}",
                        "target": f"tag_{dt['tag_id']}",
                        "type": "tagged",
                    }
                )

            return {"nodes": nodes, "edges": edges}

    def save_search_result(
        self,
        query: str,
        answer_md: str,
        citations: list[dict],
        tags_filter: Optional[list[str]] = None,
    ) -> int:
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with self._get_connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO search_history (
                    query, answer_md, citations_json, tags_filter_json, created_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    query,
                    answer_md,
                    json.dumps(citations, ensure_ascii=False),
                    json.dumps(tags_filter or [], ensure_ascii=False),
                    now,
                ),
            )
            return cursor.lastrowid

    def get_last_search_result(self) -> Optional[dict]:
        with self._get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM search_history ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if not row:
                return None
            res = dict(row)
            res["citations"] = json.loads(res["citations_json"]) if res["citations_json"] else []
            res["tags_filter"] = json.loads(res["tags_filter_json"]) if res["tags_filter_json"] else []
            return res

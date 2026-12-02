import hashlib
import json
import os
import re
import time
import unicodedata
from pathlib import Path
from typing import Any, Optional

import httpx
import numpy as np

_ORIGINAL_HTTPX_CLIENT = httpx.Client

from app.config import (
    DEFAULT_CHAT_MODEL_PATH,
    DEFAULT_EMBED_MODEL_PATH,
    LLAMA_EMBED_URL,
    LLAMA_SERVER_URL,
    MODEL_SEARCH_DIRS,
)


def compute_local_embedding(text: str, dim: int = 384) -> list[float]:
    """
    100% deterministic, cross-platform, multilingual text embedding at 384 dimensions.
    Uses character and subword n-gram hashing via SHA256 + L2 normalization.
    Works completely offline without network or heavy models.
    """
    if not text or not text.strip():
        return [0.0] * dim

    clean = unicodedata.normalize("NFKD", text).lower().strip()
    words = re.findall(r"\w+", clean)
    if not words:
        return [0.0] * dim

    vec = np.zeros(dim, dtype=np.float32)

    # Word-level features
    for word in words:
        # Token hash
        h = int(hashlib.sha256(word.encode("utf-8")).hexdigest(), 16)
        idx = h % dim
        sign = 1.0 if ((h >> 8) & 1) == 0 else -1.0
        vec[idx] += sign * (1.0 + len(word) * 0.1)

        # Character tri-grams and 4-grams for subword/multilingual robustness
        if len(word) >= 3:
            for n in (3, 4):
                for i in range(len(word) - n + 1):
                    sub = word[i : i + n]
                    sh = int(hashlib.sha256(sub.encode("utf-8")).hexdigest(), 16)
                    s_idx = sh % dim
                    s_sign = 1.0 if ((sh >> 8) & 1) == 0 else -1.0
                    vec[s_idx] += s_sign * 0.4

    norm = np.linalg.norm(vec)
    if norm > 0.0:
        vec = vec / norm
    return vec.tolist()


class LocalLLMEngine:
    def __init__(
        self,
        server_url: str = LLAMA_SERVER_URL,
        embed_url: str = LLAMA_EMBED_URL,
        chat_model_path: Optional[Path] = DEFAULT_CHAT_MODEL_PATH,
        embed_model_path: Optional[Path] = DEFAULT_EMBED_MODEL_PATH,
    ):
        self.server_url = server_url.rstrip("/")
        self.embed_url = embed_url.rstrip("/")
        self.chat_model_path = chat_model_path
        self.embed_model_path = embed_model_path
        self._status_client = httpx.Client(timeout=1.5)
        self._embed_client = httpx.Client(timeout=30.0)
        self._chat_client = httpx.Client(timeout=90.0)
        self._cached_gguf_files: list[str] = []
        self._gguf_cache_ts: float = 0.0

    def get_status(self) -> dict:
        """Verifies if llama-server is responding and what models are present."""
        server_online = False
        server_models = []
        try:
            res = self._status_client.get(f"{self.server_url}/v1/models")
            if res.status_code == 200:
                server_online = True
                data = res.json()
                server_models = [m.get("id") for m in data.get("data", [])]
        except Exception:
            server_online = False

        now = time.monotonic()
        if not self._cached_gguf_files or (now - self._gguf_cache_ts) > 30.0:
            found_local_files = []
            for d in MODEL_SEARCH_DIRS:
                if d.is_dir():
                    found_local_files.extend([str(f.name) for f in d.glob("*.gguf")])
            self._cached_gguf_files = sorted(list(set(found_local_files)))
            self._gguf_cache_ts = now

        return {
            "server_online": server_online,
            "server_url": self.server_url,
            "embed_url": self.embed_url,
            "chat_model_configured": str(self.chat_model_path) if self.chat_model_path else None,
            "embed_model_configured": str(self.embed_model_path) if self.embed_model_path else None,
            "models_on_server": server_models,
            "local_gguf_files": self._cached_gguf_files,
        }

    def ensure_server_running(self) -> bool:
        """Checks if server is available or ready to accept requests."""
        status = self.get_status()
        return status["server_online"]

    def get_embeddings_batch(self, texts: list[str]) -> list[list[float]]:
        """
        Generates normalized embedding vectors for a list of texts in a single HTTP request.
        Falls back deterministically to compute_local_embedding on error or offline server.
        """
        if not texts:
            return []

        results: list[Optional[list[float]]] = [None] * len(texts)
        non_empty_indices: list[int] = []
        non_empty_texts: list[str] = []

        for idx, text in enumerate(texts):
            if text and text.strip():
                non_empty_indices.append(idx)
                non_empty_texts.append(text)
            else:
                results[idx] = [0.0] * 384

        if not non_empty_texts:
            return [r if r is not None else [0.0] * 384 for r in results]

        urls_to_try = [
            f"{self.embed_url}/v1/embeddings",
            f"{self.server_url}/v1/embeddings",
        ]
        timeout_sec = max(5.0, min(30.0, 2.0 + 0.5 * len(non_empty_texts)))

        for url in urls_to_try:
            try:
                payload: dict[str, Any] = {
                    "input": non_empty_texts[0] if len(non_empty_texts) == 1 else non_empty_texts
                }
                if self.embed_model_path:
                    payload["model"] = self.embed_model_path.name

                if httpx.Client is not _ORIGINAL_HTTPX_CLIENT:
                    with httpx.Client(timeout=timeout_sec) as client:
                        resp = client.post(url, json=payload)
                else:
                    resp = self._embed_client.post(url, json=payload, timeout=timeout_sec)
                if resp.status_code == 200:
                    data = resp.json()
                    embeddings_list = data.get("data", [])
                    if len(embeddings_list) == len(non_empty_texts):
                        # Preserve order via index field if provided by server
                        if all("index" in item for item in embeddings_list):
                            embeddings_list = sorted(embeddings_list, key=lambda item: item["index"])
                        for out_pos, item in enumerate(embeddings_list):
                            raw_emb = item.get("embedding")
                            if raw_emb is None:
                                raise ValueError("Missing embedding field")
                            arr = np.asarray(raw_emb, dtype=np.float32)
                            norm = np.linalg.norm(arr)
                            if norm > 0:
                                arr = arr / norm
                            results[non_empty_indices[out_pos]] = arr.tolist()
                        return [r if r is not None else [0.0] * 384 for r in results]
            except Exception:
                continue

        # Deterministic offline fallback
        for idx, text in zip(non_empty_indices, non_empty_texts):
            results[idx] = compute_local_embedding(text, dim=384)
        return [r if r is not None else [0.0] * 384 for r in results]

    def get_embedding(self, text: str) -> list[float]:
        """
        Generates embedding vector. First queries llama-server /v1/embeddings,
        falling back deterministically to compute_local_embedding.
        """
        return self.get_embeddings_batch([text])[0]

    def compute_embedding(self, text: str) -> list[float]:
        """Alias for get_embedding for compatibility."""
        return self.get_embedding(text)

    def _call_chat_completions(
        self,
        messages: list[dict],
        temperature: float = 0.2,
        max_tokens: int = 2048,
        response_format: Optional[dict] = None,
    ) -> Optional[str]:
        """Call OpenAI-compatible /v1/chat/completions endpoint."""
        url = f"{self.server_url}/v1/chat/completions"
        payload: dict[str, Any] = {
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        if self.chat_model_path:
            payload["model"] = self.chat_model_path.name
        if response_format:
            payload["response_format"] = response_format

        try:
            resp = self._chat_client.post(url, json=payload)
            if resp.status_code == 200:
                data = resp.json()
                choices = data.get("choices", [])
                if choices and "message" in choices[0]:
                    return choices[0]["message"].get("content", "").strip()
        except Exception:
            pass
        return None

    def summarize_chunk(self, text: str, page_info: str = "") -> str:
        """
        Summarizes a single section or page block (Map phase).
        """
        prefix = f"[{page_info}] " if page_info else ""
        if not text or not text.strip():
            return f"{prefix}Sezione priva di contenuto."

        prompt = f"""Riassumi in modo sintetico e denso i concetti e dati chiave del seguente estratto:
{prefix}
{text}

Fornisci un riassunto conciso in 2-4 frasi in lingua italiana."""

        messages = [
            {"role": "system", "content": "Sei un analista esperto in sintesi documentale e note-taking."},
            {"role": "user", "content": prompt},
        ]

        llm_res = self._call_chat_completions(messages, temperature=0.2, max_tokens=350)
        if llm_res:
            return llm_res

        # Fallback: extractive extraction
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if len(s.strip()) > 20]
        selected = sentences[:3] if sentences else [text[:200]]
        return f"{prefix}" + " ".join(selected)

    def synthesize_second_brain_note(
        self,
        title: str,
        raw_text_or_chunk_summaries: str,
        source_type: str,
        source_origin: str,
    ) -> dict:
        """
        Synthesizes raw content into a structured Second Brain note.
        """
        prompt = f"""Analizza la seguente risorsa ed estrai una nota Second Brain strutturata in formato JSON.
Titolo provvisorio: {title}
Tipo di sorgente: {source_type} ({source_origin})

Contenuto:
{raw_text_or_chunk_summaries}

Devi restituire ESCLUSIVAMENTE un JSON valido con questa struttura esatta:
{{
  "title": "Titolo chiaro, pulito ed esaustivo",
  "executive_summary": "Sintesi esecutiva densa e chiara in 3-5 frasi",
  "key_points": ["Punto chiave 1", "Punto chiave 2", "Punto chiave 3", ...],
  "quotes_and_data": ["Citazione o dato rilevante [eventuale Pag. X]", ...],
  "actionable_insights": ["Spunto pratico / riflessione 1", ...],
  "tags": ["tag1", "tag2", "tag3", ...]
}}
I tag devono essere 3-7 parole chiave in minuscolo, senza cancelletto (#), separate da trattino se composte (es. "second-brain", "produttivita")."""

        messages = [
            {
                "role": "system",
                "content": "Sei l'assistente Second Brain. Rispondi solo ed esclusivamente in JSON valido, senza testo markdown introduttivo o conclusivo.",
            },
            {"role": "user", "content": prompt},
        ]

        llm_res = self._call_chat_completions(
            messages,
            temperature=0.2,
            max_tokens=1500,
            response_format={"type": "json_object"},
        )

        if llm_res:
            try:
                # Clean code blocks if present
                clean_json = re.sub(r"^```(?:json)?\s*", "", llm_res.strip(), flags=re.MULTILINE)
                clean_json = re.sub(r"```$", "", clean_json.strip(), flags=re.MULTILINE)
                parsed = json.loads(clean_json)
                return self._normalize_synthesized_dict(parsed, title, raw_text_or_chunk_summaries)
            except Exception:
                pass

        # Fallback structured generation
        return self._fallback_synthesize(title, raw_text_or_chunk_summaries, source_type, source_origin)

    def _normalize_synthesized_dict(self, data: dict, original_title: str, raw_text: str) -> dict:
        title = data.get("title") or original_title or "Nota senza titolo"
        executive = data.get("executive_summary") or ""
        key_points = data.get("key_points") or []
        quotes = data.get("quotes_and_data") or []
        insights = data.get("actionable_insights") or []
        tags = [str(t).lower().replace("#", "").strip() for t in data.get("tags") or [] if str(t).strip()]

        if not tags:
            tags = ["second-brain", "note"]

        return {
            "title": title.strip(),
            "executive_summary": executive.strip(),
            "key_points": [str(p).strip() for p in key_points if str(p).strip()],
            "quotes_and_data": [str(q).strip() for q in quotes if str(q).strip()],
            "actionable_insights": [str(a).strip() for a in insights if str(a).strip()],
            "tags": tags[:7],
        }

    def _fallback_synthesize(
        self,
        title: str,
        text: str,
        source_type: str,
        source_origin: str,
    ) -> dict:
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if len(s.strip()) > 15]

        # Executive summary
        exec_sentences = sentences[:4] if len(sentences) >= 4 else sentences
        exec_summary = " ".join(exec_sentences) if exec_sentences else f"Sintesi estratta da {title} ({source_origin})."

        # Key points
        key_points = []
        for s in sentences[4:9]:
            if len(s) > 20:
                key_points.append(s)
        if not key_points and sentences:
            key_points = [sentences[0]]

        # Quotes and data (find sentences containing numbers, percentages, or quotes)
        quotes_and_data = []
        for s in sentences:
            if re.search(r"\b\d+([.,]\d+)?%?\b|«|\"|'|pag\.", s, re.IGNORECASE):
                quotes_and_data.append(s)
                if len(quotes_and_data) >= 3:
                    break

        # Actionable insights
        actionable_insights = [
            f"Esplorare e collegare i concetti principali di {title} alle note esistenti.",
            f"Applicare le evidenze individuate nella gestione delle risorse {source_type}.",
        ]

        # Candidate tags
        words = re.findall(r"\b[a-zA-ZÀ-ÿ]{4,}\b", text.lower())
        stopwords = {
            "delle", "della", "dello", "degli", "questo", "questa", "questi", "quelle", "quello",
            "anche", "stato", "stata", "sono", "come", "dopo", "prima", "senza", "sopra", "sotto",
            "hanno", "avere", "essere", "parte", "quale", "quali", "tutti", "tutte", "tutto",
            "that", "with", "this", "from", "have", "were", "which", "there", "their", "about",
        }
        filtered_words = [w for w in words if w not in stopwords]
        freq: dict[str, int] = {}
        for w in filtered_words:
            freq[w] = freq.get(w, 0) + 1
        top_words = sorted(freq.keys(), key=lambda k: freq[k], reverse=True)[:5]

        tags = [re.sub(r"[^\w-]", "", w) for w in top_words if len(w) > 3]
        if source_type:
            tags.append(source_type.lower())
        tags.append("second-brain")

        # Deduplicate tags
        final_tags = []
        for t in tags:
            clean = t.strip().lower()
            if clean and clean not in final_tags:
                final_tags.append(clean)

        clean_title = title if title and title != "Untitled" else "Nota Archiviata"

        return {
            "title": clean_title,
            "executive_summary": exec_summary,
            "key_points": key_points,
            "quotes_and_data": quotes_and_data,
            "actionable_insights": actionable_insights,
            "tags": final_tags[:7],
        }

    def answer_with_rag(
        self,
        question: str,
        retrieved_chunks: list[dict],
        chat_history: Optional[list[dict]] = None,
    ) -> dict:
        """
        Synthesizes RAG response with explicit citation anchors [Fonte: <Titolo>, Pag. <N>].
        """
        citations = []
        chunks_context_blocks = []

        for idx, chunk in enumerate(retrieved_chunks):
            doc_title = chunk.get("doc_title", "Documento")
            page_num = chunk.get("page_num", 1)
            citation_label = f"Fonte: {doc_title}, Pag. {page_num}"
            citations.append(
                {
                    "citation_label": citation_label,
                    "doc_id": chunk.get("doc_id"),
                    "doc_title": doc_title,
                    "slug": chunk.get("slug"),
                    "page_num": page_num,
                    "section_title": chunk.get("section_title"),
                    "content_snippet": chunk.get("content", "")[:250],
                    "score": chunk.get("score", 0.0),
                }
            )
            chunk_text = (chunk.get("content", "") or "").strip()
            if len(chunk_text) > 1400:
                chunk_text = chunk_text[:1400] + "..."
            chunks_context_blocks.append(
                f"--- [{citation_label}] ---\n{chunk_text}"
            )

        context_str = "\n\n".join(chunks_context_blocks)

        if not retrieved_chunks:
            return {
                "answer_md": "Non ho trovato informazioni pertinenti nelle fonti presenti nel Second Brain per rispondere alla tua domanda.",
                "citations": [],
            }

        prompt = f"""Rispondi alla domanda dell'utente elaborando una sintesi discorsiva, fluida e ben organizzata basata ESCLUSIVAMENTE sui frammenti di contesto forniti.
Non limitarti a copiare frammenti sparsi: collega i concetti in modo chiaro e discorsivo in lingua italiana.
Ogni affermazione o concetto chiave deve citare la fonte corrispondente usando la sintassi esatta: [Fonte: <Titolo>, Pag. <N>].
Se i frammenti non contengono informazioni pertinenti per rispondere alla domanda, rispondi chiaramente che non hai trovato nulla di pertinente nelle fonti, senza inventare.

Domanda:
{question}

Frammenti di Contesto:
{context_str}

Risposta (sintesi discorsiva in Markdown con citazioni puntuali):"""

        messages: list[dict] = [
            {
                "role": "system",
                "content": "Sei l'assistente RAG del Second Brain. Fornisci risposte discorsive, chiare e fedeli alle fonti, citando sempre [Fonte: Titolo, Pag. X]. Se le fonti non sono pertinenti, dichiaralo apertamente.",
            }
        ]

        if chat_history:
            messages.extend(chat_history[-4:])
        messages.append({"role": "user", "content": prompt})

        llm_res = self._call_chat_completions(messages, temperature=0.2, max_tokens=900)
        if llm_res:
            return {"answer_md": llm_res, "citations": citations}

        # Fallback RAG response synthesis (discorsivo, basato sulle frasi più pertinenti)
        query_words = {w for w in re.findall(r"\w+", question.lower()) if len(w) >= 3}
        synth_paragraphs = [
            f"Dall'analisi delle fonti disponibili nel Second Brain riguardo a **\"{question}\"**, emergono i seguenti elementi:\n"
        ]
        for idx, chunk in enumerate(retrieved_chunks[:4]):
            c = citations[idx]
            raw_content = (chunk.get("content") or "").strip()
            sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", raw_content) if len(s.strip()) > 20]
            if sentences and query_words:
                scored_sents = sorted(
                    sentences,
                    key=lambda s: sum(1 for w in query_words if w in s.lower()),
                    reverse=True,
                )
                excerpt = " ".join(scored_sents[:2])
            else:
                excerpt = raw_content[:320].replace("\n", " ")
            synth_paragraphs.append(
                f"- Secondo **{c['doc_title']}**: {excerpt} [{c['citation_label']}]"
            )

        synth_paragraphs.append(
            "\n*Nota: sintesi estrattiva generata dal motore locale (server LLM non raggiungibile).*"
        )

        return {
            "answer_md": "\n".join(synth_paragraphs),
            "citations": citations,
        }

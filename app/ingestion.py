import datetime
import hashlib
import os
import re
import shutil
import traceback
import unicodedata
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlparse

import bs4
import httpx
import pypdf

try:
    import docx
except ImportError:
    docx = None

try:
    import olefile
except ImportError:
    olefile = None

from app.config import (
    CHUNK_OVERLAP_CHARS,
    CHUNK_SIZE_CHARS,
    FAILED_DIR,
    INPUT_DIR,
    NOTES_DIR,
    PDF_MAP_REDUCE_THRESHOLD_CHARS,
    RAW_DIR,
)
from app.database import BrainDatabase
from app.llm_engine import LocalLLMEngine, compute_local_embedding


VIDEO_DOMAINS = [
    "youtube.com",
    "youtu.be",
    "vimeo.com",
    "dailymotion.com",
    "tiktok.com",
]

VIDEO_EXTENSIONS = {
    ".mp4",
    ".mkv",
    ".avi",
    ".mov",
    ".webm",
    ".flv",
    ".wmv",
    ".m4v",
}


def slugify(text: str, max_length: int = 50) -> str:
    """Generates an ASCII-only URL-safe slug from a string."""
    clean = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    clean = re.sub(r"[^\w\s-]", "", clean.lower()).strip()
    clean = re.sub(r"[-\s]+", "-", clean)
    clean = clean.strip("-")
    if not clean:
        clean = "nota"
    return clean[:max_length].rstrip("-")


def is_video_source(url_or_filename: str) -> bool:
    """Checks whether a URL or filename represents video media."""
    target = url_or_filename.lower().strip()
    for domain in VIDEO_DOMAINS:
        if domain in target:
            return True
    ext = Path(target).suffix.lower()
    if ext in VIDEO_EXTENSIONS:
        return True
    return False


def chunk_text(
    text: str,
    chunk_size: int = CHUNK_SIZE_CHARS,
    overlap: int = CHUNK_OVERLAP_CHARS,
    page_num: int = 1,
    default_section: str = "Sezione",
) -> list[dict]:
    """
    Splits text into chunks respecting sentence or paragraph boundaries when possible.
    """
    if not text or not text.strip():
        return []

    clean_text = text.strip()
    if len(clean_text) <= chunk_size:
        return [
            {
                "chunk_index": 0,
                "page_num": page_num,
                "section_title": f"{default_section} 1",
                "content": clean_text,
            }
        ]

    chunks = []
    start = 0
    total_len = len(clean_text)
    idx = 0

    while start < total_len:
        end = min(start + chunk_size, total_len)

        # If not the end of text, try to find a natural boundary (paragraph or sentence)
        if end < total_len:
            boundary = -1
            # Check paragraph break
            p_break = clean_text.rfind("\n\n", start + chunk_size // 2, end)
            if p_break != -1:
                boundary = p_break + 2
            else:
                # Check sentence break
                for punct in [". ", "? ", "! ", ".\n", "\n"]:
                    s_break = clean_text.rfind(punct, start + chunk_size // 2, end)
                    if s_break != -1:
                        boundary = s_break + len(punct)
                        break
            if boundary > start:
                end = boundary

        chunk_content = clean_text[start:end].strip()
        if chunk_content:
            chunks.append(
                {
                    "chunk_index": idx,
                    "page_num": page_num,
                    "section_title": f"{default_section} {idx + 1}",
                    "content": chunk_content,
                }
            )
            idx += 1

        if end >= total_len:
            break

        start = max(start + 1, end - overlap)

    return chunks


class IngestionPipeline:
    def __init__(
        self,
        db: BrainDatabase,
        llm: LocalLLMEngine,
        input_dir: Optional[Path] = None,
        notes_dir: Optional[Path] = None,
        raw_dir: Optional[Path] = None,
        failed_dir: Optional[Path] = None,
    ):
        self.db = db
        self.llm = llm
        self.input_dir = Path(input_dir or INPUT_DIR)
        self.notes_dir = Path(notes_dir or NOTES_DIR)
        self.raw_dir = Path(raw_dir or RAW_DIR)
        self.failed_dir = Path(failed_dir or FAILED_DIR)

        for d in (self.input_dir, self.notes_dir, self.raw_dir, self.failed_dir):
            d.mkdir(parents=True, exist_ok=True)

    def check_video_exclusion(self, source_path_or_url: str) -> None:
        """Throws ValueError if source is video media."""
        if is_video_source(source_path_or_url):
            raise ValueError(
                "I contenuti video non sono supportati: inserisci documenti di testo, PDF o pagine web testuali."
            )

    def verify_and_fetch_url(self, url: str, timeout: int = 12) -> dict:
        """
        Validates, fetches, and parses a web page snapshot with BeautifulSoup.
        """
        self.check_video_exclusion(url)

        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError(f"Schema URL non valido: {url}. Usare http:// o https://")

        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.8",
            "Accept-Language": "it-IT,it;q=0.9,en-US;q=0.8,en;q=0.7",
        }

        try:
            with httpx.Client(follow_redirects=True, timeout=timeout, headers=headers) as client:
                res = client.get(url)
        except Exception as e:
            return {
                "accessible": False,
                "url": url,
                "title": "",
                "text": "",
                "status_code": None,
                "reason": f"Errore di rete o connessione: {e}",
                "snapshot_timestamp": now_iso,
            }

        code = res.status_code
        canonical_url = str(res.url)

        if code in (401, 403, 429):
            return {
                "accessible": False,
                "url": canonical_url,
                "title": "",
                "text": "",
                "status_code": code,
                "reason": f"Accesso bloccato o limitato (HTTP {code}). Possibile paywall, captcha o login richiesto.",
                "snapshot_timestamp": now_iso,
            }

        if code >= 400:
            return {
                "accessible": False,
                "url": canonical_url,
                "title": "",
                "text": "",
                "status_code": code,
                "reason": f"Risposta del server con errore HTTP {code}",
                "snapshot_timestamp": now_iso,
            }

        content_type = res.headers.get("content-type", "").lower()
        if not any(t in content_type for t in ("text/html", "text/plain", "application/xhtml+xml")):
            return {
                "accessible": False,
                "url": canonical_url,
                "title": "",
                "text": "",
                "status_code": code,
                "reason": f"Tipo di contenuto non supportato ({content_type}). Sono ammesse solo pagine web testuali/HTML.",
                "snapshot_timestamp": now_iso,
            }

        html_content = res.text
        soup = bs4.BeautifulSoup(html_content, "html.parser")

        # Extract title
        title = ""
        if soup.title and soup.title.string:
            title = soup.title.string.strip()
        elif soup.h1:
            title = soup.h1.get_text().strip()
        if not title:
            title = parsed.netloc

        # Remove clutter
        for tag in soup(["script", "style", "nav", "footer", "header", "aside", "noscript", "form", "svg"]):
            tag.decompose()

        # Try to find main article content
        article = soup.find("article") or soup.find("main") or soup.find(role="main")
        target_container = article if article else soup.body or soup

        raw_text = target_container.get_text(separator="\n")
        lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
        clean_text = "\n\n".join(lines)

        if len(clean_text) < 80:
            return {
                "accessible": False,
                "url": canonical_url,
                "title": title,
                "text": clean_text,
                "status_code": code,
                "reason": "Testo utile troppo breve o pagina bloccata da paywall/cookie wall (< 80 caratteri).",
                "snapshot_timestamp": now_iso,
            }

        return {
            "accessible": True,
            "url": canonical_url,
            "title": title,
            "text": clean_text,
            "status_code": code,
            "reason": "OK",
            "snapshot_timestamp": now_iso,
        }

    def extract_and_chunk_pdf(self, pdf_path: Path) -> dict:
        """
        Reads all pages of a PDF, builds chunked text with page_nums,
        and applies Map-Reduce synthesis if exceeding threshold.
        """
        self.check_video_exclusion(str(pdf_path))
        pdf_path = Path(pdf_path)
        if not pdf_path.is_file():
            raise FileNotFoundError(f"File PDF non trovato: {pdf_path}")

        reader = pypdf.PdfReader(str(pdf_path))
        page_count = len(reader.pages)
        if page_count == 0:
            raise ValueError("Il PDF è vuoto (0 pagine).")

        all_chunks: list[dict] = []
        page_texts: list[str] = []
        global_chunk_idx = 0

        for page_idx, page in enumerate(reader.pages):
            page_num = page_idx + 1
            extracted = page.extract_text() or ""
            clean_page_text = extracted.strip()
            page_texts.append(clean_page_text)

            if not clean_page_text:
                continue

            page_chunks = chunk_text(
                clean_page_text,
                chunk_size=CHUNK_SIZE_CHARS,
                overlap=CHUNK_OVERLAP_CHARS,
                page_num=page_num,
                default_section=f"Pagina {page_num}",
            )
            for ch in page_chunks:
                ch["chunk_index"] = global_chunk_idx
                global_chunk_idx += 1
                all_chunks.append(ch)

        full_text = "\n\n".join(t for t in page_texts if t)
        if not full_text.strip():
            raise ValueError("Impossibile estrarre testo dal PDF (documento scansionato senza OCR o vuoto).")

        is_long_pdf = (len(full_text) > PDF_MAP_REDUCE_THRESHOLD_CHARS) or (page_count > 4 and len(all_chunks) > 3)

        title = pdf_path.stem.replace("_", " ").replace("-", " ").title()

        if is_long_pdf and len(all_chunks) > 1:
            # Map phase: summarize blocks of 3-4 chunks
            block_size = 3
            partial_summaries: list[str] = []
            for i in range(0, len(all_chunks), block_size):
                block = all_chunks[i : i + block_size]
                block_content = "\n\n".join(b["content"] for b in block)
                p_start = block[0]["page_num"]
                p_end = block[-1]["page_num"]
                page_info = f"Pagina {p_start}" if p_start == p_end else f"Pagine {p_start}-{p_end}"
                partial = self.llm.summarize_chunk(block_content, page_info=page_info)
                partial_summaries.append(partial)

            # Reduce phase: synthesize Second Brain note from combined summaries
            combined_summary_text = "\n\n".join(partial_summaries)
            synthesized = self.llm.synthesize_second_brain_note(
                title=title,
                raw_text_or_chunk_summaries=combined_summary_text,
                source_type="pdf",
                source_origin=pdf_path.name,
            )
        else:
            synthesized = self.llm.synthesize_second_brain_note(
                title=title,
                raw_text_or_chunk_summaries=full_text,
                source_type="pdf",
                source_origin=pdf_path.name,
            )

        return {
            "title": title,
            "page_count": page_count,
            "full_text": full_text,
            "chunks": all_chunks,
            "synthesized": synthesized,
        }

    def format_second_brain_markdown(
        self,
        doc_id: int,
        title: str,
        slug: str,
        source_type: str,
        source_origin: str,
        snapshot_date: str,
        page_count: int,
        content_hash: str,
        synthesized: dict,
        backlinks: list[dict],
    ) -> str:
        """
        Renders the complete Second Brain markdown note according to specifications.
        """
        tags = synthesized.get("tags") or []
        tags_yaml = ", ".join(f'"{t}"' for t in tags)
        tag_hashtags = " ".join(f"#{t}" for t in tags) if tags else "#second-brain"

        web_notice = ""
        if source_type == "web":
            web_notice = (
                f"\n> *Snapshot statico acquisito il {snapshot_date} — "
                f"eventuali aggiornamenti futuri della pagina web non modificano questa nota.*"
            )

        exec_summary = synthesized.get("executive_summary", "")

        key_points = synthesized.get("key_points", [])
        kp_lines = "\n".join(f"- {p}" for p in key_points) if key_points else "- Nessun punto chiave registrato."

        quotes = synthesized.get("quotes_and_data", [])
        quote_lines = "\n".join(f"- {q}" for q in quotes) if quotes else "- Nessuna citazione registrata."

        insights = synthesized.get("actionable_insights", [])
        insight_lines = "\n".join(f"- {i}" for i in insights) if insights else "- Nessuno spunto registrato."

        if backlinks:
            link_lines = []
            for bl in backlinks:
                sim_pct = int(round(bl.get("similarity", 0.0) * 100))
                b_slug = bl.get("slug")
                b_title = bl.get("title")
                b_reason = bl.get("reason", "Correlazione semantica")
                link_lines.append(f"- [[{b_slug}|{b_title}]] (Similarità: {sim_pct}% — {b_reason})")
            backlinks_section = "\n".join(link_lines)
        else:
            backlinks_section = "*Nessun collegamento correlato al momento.*"

        content = f"""---
id: {doc_id}
title: "{title}"
slug: "{slug}"
source_type: "{source_type}"
source_origin: "{source_origin}"
snapshot_date: "{snapshot_date}"
page_count: {page_count}
content_hash: "{content_hash}"
tags: [{tags_yaml}]
---

# {title}

> **Fonte:** {source_origin} | **Tipo:** {source_type} | **Data acquisizione:** {snapshot_date}{web_notice}

## Sintesi Esecutiva
{exec_summary}

## Punti Chiave
{kp_lines}

## Citazioni e Dati Rilevanti
{quote_lines}

## Spunti Operativi & Idee (Metodo CODE)
{insight_lines}

## Tag
{tag_hashtags}

## Collegamenti nel Second Brain (Auto-Backlinks)
{backlinks_section}
"""
        return content

    def update_markdown_note_file(self, doc_id: int) -> Optional[Path]:
        """
        Reads document and backlinks from DB and rewrites the Markdown note file.
        """
        doc = self.db.get_document(doc_id)
        if not doc or not doc.get("note_path"):
            return None

        note_path = Path(doc["note_path"])
        backlinks = doc.get("backlinks", [])
        summary_md = doc.get("summary_md") or ""

        synthesized = {
            "title": doc["title"],
            "executive_summary": doc.get("executive_summary") or "",
            "key_points": self._extract_section_items(summary_md, "## Punti Chiave"),
            "quotes_and_data": self._extract_section_items(summary_md, "## Citazioni e Dati Rilevanti"),
            "actionable_insights": self._extract_section_items(summary_md, "## Spunti Operativi & Idee (Metodo CODE)"),
            "tags": doc.get("tags") or [],
        }

        created_date = (doc.get("created_at") or datetime.datetime.now(datetime.timezone.utc).isoformat())[:10]
        md_text = self.format_second_brain_markdown(
            doc_id=doc["id"],
            title=doc["title"],
            slug=doc["slug"],
            source_type=doc["source_type"],
            source_origin=doc["source_origin"],
            snapshot_date=created_date,
            page_count=doc.get("page_count", 1),
            content_hash=doc.get("content_hash", ""),
            synthesized=synthesized,
            backlinks=backlinks,
        )

        note_path.parent.mkdir(parents=True, exist_ok=True)
        note_path.write_text(md_text, encoding="utf-8")
        return note_path

    def _extract_section_items(self, text: str, header: str) -> list[str]:
        pattern = rf"{re.escape(header)}\s*\n(.*?)(?=\n## |\Z)"
        match = re.search(pattern, text, re.DOTALL)
        if not match:
            return []
        lines = match.group(1).splitlines()
        items = []
        for line in lines:
            line = line.strip()
            if line.startswith("- "):
                clean_item = line[2:].strip()
                if clean_item and not clean_item.startswith("Nessun"):
                    items.append(clean_item)
        return items

    def _compute_embedding(self, text: str) -> list[float]:
        if hasattr(self.llm, "compute_embedding"):
            return self.llm.compute_embedding(text)
        if hasattr(self.llm, "get_embedding"):
            return self.llm.get_embedding(text)
        return compute_local_embedding(text)

    def _compute_chunk_embeddings(self, chunks: list[dict]) -> None:
        pending = [ch for ch in chunks if "embedding" not in ch or ch["embedding"] is None]
        if not pending:
            return

        if hasattr(self.llm, "get_embeddings_batch"):
            batch_size = 32
            for start in range(0, len(pending), batch_size):
                slice_chunks = pending[start : start + batch_size]
                vectors = self.llm.get_embeddings_batch([ch["content"] for ch in slice_chunks])
                for ch, vec in zip(slice_chunks, vectors):
                    ch["embedding"] = vec
            return

        for ch in pending:
            ch["embedding"] = self._compute_embedding(ch["content"])

    def ingest_text_file(self, file_path: Path, move_to_processed: bool = True) -> dict:
        """
        Ingests a text file (.txt, .md).
        """
        self.check_video_exclusion(str(file_path))
        file_path = Path(file_path)
        if not file_path.is_file():
            raise FileNotFoundError(f"File di testo non trovato: {file_path}")

        raw_bytes = file_path.read_bytes()
        content_hash = hashlib.sha256(raw_bytes).hexdigest()

        existing = self.db.find_by_hash(content_hash)
        if existing:
            if move_to_processed and file_path.parent == self.input_dir:
                dest_raw = self.raw_dir / file_path.name
                if not dest_raw.exists():
                    shutil.move(str(file_path), str(dest_raw))
                else:
                    file_path.unlink()
            return {
                "status": "duplicate",
                "doc_id": existing["id"],
                "slug": existing["slug"],
                "title": existing["title"],
                "content_hash": content_hash,
            }

        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            text = raw_bytes.decode("latin-1", errors="replace")

        first_line = text.strip().splitlines()[0] if text.strip() else ""
        if first_line.startswith("# "):
            title = first_line.lstrip("#").strip()
        else:
            title = file_path.stem.replace("_", " ").replace("-", " ").title()

        today_str = datetime.date.today().isoformat()
        slug = slugify(title)

        chunks = chunk_text(text, CHUNK_SIZE_CHARS, CHUNK_OVERLAP_CHARS, page_num=1, default_section="Sezione")
        self._compute_chunk_embeddings(chunks)

        synthesized = self.llm.synthesize_second_brain_note(
            title=title,
            raw_text_or_chunk_summaries=text,
            source_type="file",
            source_origin=file_path.name,
        )

        title = synthesized.get("title") or title
        doc_embedding = self._compute_embedding(text[:3000])

        note_file_name = f"{today_str}_{slug}.md"
        note_path = self.notes_dir / note_file_name

        raw_file_name = f"{today_str}_{slug}_raw{file_path.suffix}"
        raw_path = self.raw_dir / raw_file_name

        doc_id = self.db.save_document(
            title=title,
            slug=slug,
            source_type="file",
            source_origin=file_path.name,
            content_hash=content_hash,
            summary_md="",
            executive_summary=synthesized.get("executive_summary", ""),
            note_path=str(note_path),
            raw_path=str(raw_path),
            page_count=1,
            embedding=doc_embedding,
            tags=synthesized.get("tags", []),
            chunks=chunks,
        )

        backlinks = self.db.compute_and_save_links(doc_id)

        md_text = self.format_second_brain_markdown(
            doc_id=doc_id,
            title=title,
            slug=slug,
            source_type="file",
            source_origin=file_path.name,
            snapshot_date=today_str,
            page_count=1,
            content_hash=content_hash,
            synthesized=synthesized,
            backlinks=backlinks,
        )
        note_path.parent.mkdir(parents=True, exist_ok=True)
        note_path.write_text(md_text, encoding="utf-8")

        self.db.update_document(
            doc_id=doc_id,
            title=title,
            summary_md=md_text,
            executive_summary=synthesized.get("executive_summary", ""),
            tags=synthesized.get("tags", []),
        )

        for bl in backlinks:
            self.update_markdown_note_file(bl["id"])

        raw_path.parent.mkdir(parents=True, exist_ok=True)
        if move_to_processed and file_path.parent == self.input_dir:
            shutil.move(str(file_path), str(raw_path))
        else:
            raw_path.write_bytes(raw_bytes)

        return {
            "status": "success",
            "doc_id": doc_id,
            "slug": slug,
            "title": title,
            "note_path": str(note_path),
            "raw_path": str(raw_path),
            "backlinks": backlinks,
        }

    def extract_text_from_docx(self, file_path: Path) -> str:
        """Estrae testo da file Word .docx usando python-docx."""
        if docx is None:
            raise RuntimeError("Libreria 'python-docx' non installata. Installa con 'pip install python-docx'.")
        doc = docx.Document(str(file_path))
        full_text: list[str] = []
        for para in doc.paragraphs:
            text = para.text.strip()
            if text:
                full_text.append(text)
        for table in doc.tables:
            for row in table.rows:
                row_cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if row_cells:
                    full_text.append(" | ".join(row_cells))
        return "\n\n".join(full_text)

    def extract_text_from_doc(self, file_path: Path) -> str:
        """
        Estrae testo da file Word binario legacy .doc (Word 97-2003 OLE2).
        Prova prima soffice/antiword se presenti, con fallback pure-Python resiliente via olefile.
        """
        soffice_bin = shutil.which("soffice") or shutil.which("libreoffice")
        if soffice_bin:
            try:
                import subprocess
                import tempfile
                with tempfile.TemporaryDirectory() as tmp_dir:
                    subprocess.run(
                        [soffice_bin, "--headless", "--convert-to", "txt:Text", str(file_path), "--outdir", tmp_dir],
                        check=True,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        timeout=15,
                    )
                    txt_out = Path(tmp_dir) / f"{file_path.stem}.txt"
                    if txt_out.exists():
                        extracted = txt_out.read_text(encoding="utf-8", errors="replace").strip()
                        if extracted:
                            return extracted
            except Exception:
                pass

        antiword_bin = shutil.which("antiword")
        if antiword_bin:
            try:
                import subprocess
                res = subprocess.run(
                    [antiword_bin, str(file_path)],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=10,
                )
                if res.returncode == 0:
                    out = res.stdout.decode("utf-8", errors="replace").strip()
                    if out:
                        return out
            except Exception:
                pass

        if olefile is not None and olefile.isOleFile(str(file_path)):
            try:
                ole = olefile.OleFileIO(str(file_path))
                raw_stream = b""
                if ole.exists("WordDocument"):
                    raw_stream = ole.openstream("WordDocument").read()
                ole.close()

                if raw_stream:
                    extracted_parts = []
                    utf16_matches = re.findall(rb"(?:[\x20-\x7e\xa0-\xff]\x00){4,}", raw_stream)
                    for m in utf16_matches:
                        try:
                            s = m.decode("utf-16le", errors="ignore").strip()
                            if len(s) > 3:
                                extracted_parts.append(s)
                        except Exception:
                            continue

                    ascii_matches = re.findall(rb"[\x20-\x7e]{5,}", raw_stream)
                    for m in ascii_matches:
                        try:
                            s = m.decode("ascii", errors="ignore").strip()
                            if len(s) > 4:
                                extracted_parts.append(s)
                        except Exception:
                            continue

                    merged = "\n\n".join(extracted_parts)
                    if len(merged) > 20:
                        return merged
            except Exception:
                pass

        try:
            raw = file_path.read_bytes()
            parts = re.findall(rb"[\x20-\x7e]{5,}", raw)
            text_lines = [p.decode("latin-1", errors="ignore").strip() for p in parts if len(p) > 5]
            if text_lines:
                return "\n".join(text_lines)
        except Exception:
            pass

        raise ValueError(f"Impossibile estrarre testo dal documento .doc: {file_path.name}")

    def ingest_office_file(self, file_path: Path, move_to_processed: bool = True) -> dict:
        """
        Ingests an Office Word document (.docx or .doc), extracts text, chunks it,
        synthesizes note via Map-Reduce or single-pass LLM, and archives in processed/.
        """
        self.check_video_exclusion(str(file_path))
        file_path = Path(file_path)
        if not file_path.is_file():
            raise FileNotFoundError(f"Documento Office non trovato: {file_path}")

        raw_bytes = file_path.read_bytes()
        content_hash = hashlib.sha256(raw_bytes).hexdigest()

        existing = self.db.find_by_hash(content_hash)
        if existing:
            if move_to_processed and file_path.parent == self.input_dir:
                dest_raw = self.raw_dir / file_path.name
                if not dest_raw.exists():
                    shutil.move(str(file_path), str(dest_raw))
                else:
                    file_path.unlink()
            return {
                "status": "duplicate",
                "doc_id": existing["id"],
                "slug": existing["slug"],
                "title": existing["title"],
                "content_hash": content_hash,
            }

        ext = file_path.suffix.lower()
        if ext == ".docx":
            text = self.extract_text_from_docx(file_path)
        elif ext == ".doc":
            text = self.extract_text_from_doc(file_path)
        else:
            raise ValueError(f"Estensione Office non supportata: {ext}")

        if not text or not text.strip():
            text = f"Documento Office vuoto o privo di testo estraibile ({file_path.name})"

        first_line = text.strip().splitlines()[0] if text.strip() else ""
        if first_line.startswith("# "):
            title = first_line.lstrip("#").strip()
        elif 3 < len(first_line) < 120 and not first_line.startswith("http"):
            title = first_line
        else:
            title = file_path.stem.replace("_", " ").replace("-", " ").title()

        today_str = datetime.date.today().isoformat()
        slug = slugify(title)

        chunks = chunk_text(text, CHUNK_SIZE_CHARS, CHUNK_OVERLAP_CHARS, page_num=1, default_section="Documento Office")
        self._compute_chunk_embeddings(chunks)

        if len(text) > PDF_MAP_REDUCE_THRESHOLD_CHARS and len(chunks) > 1:
            chunk_summaries = []
            for i, ch in enumerate(chunks, start=1):
                part_summary = self.llm.summarize_chunk(
                    ch["content"],
                    page_info=f"Sezione {i}",
                )
                chunk_summaries.append(part_summary)
            combined_summary_input = "\n\n".join(chunk_summaries)
            synthesized = self.llm.synthesize_second_brain_note(
                title=title,
                raw_text_or_chunk_summaries=combined_summary_input,
                source_type="doc",
                source_origin=file_path.name,
            )
        else:
            synthesized = self.llm.synthesize_second_brain_note(
                title=title,
                raw_text_or_chunk_summaries=text,
                source_type="doc",
                source_origin=file_path.name,
            )

        title = synthesized.get("title") or title
        doc_embedding = self._compute_embedding(text[:3000])

        note_file_name = f"{today_str}_{slug}.md"
        note_path = self.notes_dir / note_file_name

        raw_file_name = f"{today_str}_{slug}_raw{file_path.suffix}"
        raw_path = self.raw_dir / raw_file_name

        doc_id = self.db.save_document(
            title=title,
            slug=slug,
            source_type="doc",
            source_origin=file_path.name,
            content_hash=content_hash,
            summary_md="",
            executive_summary=synthesized.get("executive_summary", ""),
            note_path=str(note_path),
            raw_path=str(raw_path),
            page_count=max(1, len(chunks)),
            embedding=doc_embedding,
            tags=synthesized.get("tags", []),
            chunks=chunks,
        )

        backlinks = self.db.compute_and_save_links(doc_id)

        md_text = self.format_second_brain_markdown(
            doc_id=doc_id,
            title=title,
            slug=slug,
            source_type="doc",
            source_origin=file_path.name,
            snapshot_date=today_str,
            page_count=max(1, len(chunks)),
            content_hash=content_hash,
            synthesized=synthesized,
            backlinks=backlinks,
        )
        note_path.parent.mkdir(parents=True, exist_ok=True)
        note_path.write_text(md_text, encoding="utf-8")

        self.db.update_document(
            doc_id=doc_id,
            title=title,
            summary_md=md_text,
            executive_summary=synthesized.get("executive_summary", ""),
            tags=synthesized.get("tags", []),
        )

        for bl in backlinks:
            self.update_markdown_note_file(bl["id"])

        raw_path.parent.mkdir(parents=True, exist_ok=True)
        if move_to_processed and file_path.parent == self.input_dir:
            shutil.move(str(file_path), str(raw_path))
        else:
            raw_path.write_bytes(raw_bytes)

        return {
            "status": "success",
            "doc_id": doc_id,
            "slug": slug,
            "title": title,
            "note_path": str(note_path),
            "raw_path": str(raw_path),
            "page_count": max(1, len(chunks)),
            "backlinks": backlinks,
        }

    def ingest_pdf_file(self, file_path: Path, move_to_processed: bool = True) -> dict:
        """
        Ingests a PDF file, supporting long-document Map-Reduce chunking.
        """
        self.check_video_exclusion(str(file_path))
        file_path = Path(file_path)
        if not file_path.is_file():
            raise FileNotFoundError(f"File PDF non trovato: {file_path}")

        raw_bytes = file_path.read_bytes()
        content_hash = hashlib.sha256(raw_bytes).hexdigest()

        existing = self.db.find_by_hash(content_hash)
        if existing:
            if move_to_processed and file_path.parent == self.input_dir:
                dest_raw = self.raw_dir / file_path.name
                if not dest_raw.exists():
                    shutil.move(str(file_path), str(dest_raw))
                else:
                    file_path.unlink()
            return {
                "status": "duplicate",
                "doc_id": existing["id"],
                "slug": existing["slug"],
                "title": existing["title"],
                "content_hash": content_hash,
            }

        extracted_data = self.extract_and_chunk_pdf(file_path)
        chunks = extracted_data["chunks"]
        self._compute_chunk_embeddings(chunks)

        synthesized = extracted_data["synthesized"]
        title = synthesized.get("title") or extracted_data["title"]
        page_count = extracted_data["page_count"]

        today_str = datetime.date.today().isoformat()
        slug = slugify(title)

        doc_embedding = self._compute_embedding(extracted_data["full_text"][:3000])

        note_file_name = f"{today_str}_{slug}.md"
        note_path = self.notes_dir / note_file_name

        raw_file_name = f"{today_str}_{slug}{file_path.suffix}"
        raw_path = self.raw_dir / raw_file_name

        doc_id = self.db.save_document(
            title=title,
            slug=slug,
            source_type="pdf",
            source_origin=file_path.name,
            content_hash=content_hash,
            summary_md="",
            executive_summary=synthesized.get("executive_summary", ""),
            note_path=str(note_path),
            raw_path=str(raw_path),
            page_count=page_count,
            embedding=doc_embedding,
            tags=synthesized.get("tags", []),
            chunks=chunks,
        )

        backlinks = self.db.compute_and_save_links(doc_id)

        md_text = self.format_second_brain_markdown(
            doc_id=doc_id,
            title=title,
            slug=slug,
            source_type="pdf",
            source_origin=file_path.name,
            snapshot_date=today_str,
            page_count=page_count,
            content_hash=content_hash,
            synthesized=synthesized,
            backlinks=backlinks,
        )
        note_path.parent.mkdir(parents=True, exist_ok=True)
        note_path.write_text(md_text, encoding="utf-8")

        self.db.update_document(
            doc_id=doc_id,
            title=title,
            summary_md=md_text,
            executive_summary=synthesized.get("executive_summary", ""),
            tags=synthesized.get("tags", []),
        )

        for bl in backlinks:
            self.update_markdown_note_file(bl["id"])

        raw_path.parent.mkdir(parents=True, exist_ok=True)
        if move_to_processed and file_path.parent == self.input_dir:
            shutil.move(str(file_path), str(raw_path))
        else:
            raw_path.write_bytes(raw_bytes)

        return {
            "status": "success",
            "doc_id": doc_id,
            "slug": slug,
            "title": title,
            "note_path": str(note_path),
            "raw_path": str(raw_path),
            "page_count": page_count,
            "backlinks": backlinks,
        }

    def ingest_url(self, url: str, custom_title: Optional[str] = None) -> dict:
        """
        Fetches web page snapshot, chunks it, and ingests as a Second Brain note.
        """
        fetch_res = self.verify_and_fetch_url(url)
        if not fetch_res.get("accessible"):
            raise ValueError(
                f"Impossibile accedere alla pagina web ({url}): {fetch_res.get('reason')}"
            )

        clean_text = fetch_res["text"]
        title = custom_title or fetch_res["title"] or url
        content_hash = hashlib.sha256(clean_text.strip().encode("utf-8")).hexdigest()

        existing = self.db.find_by_hash(content_hash)
        if existing:
            return {
                "status": "duplicate",
                "doc_id": existing["id"],
                "slug": existing["slug"],
                "title": existing["title"],
                "content_hash": content_hash,
            }

        today_str = datetime.date.today().isoformat()
        slug = slugify(title)

        chunks = chunk_text(clean_text, CHUNK_SIZE_CHARS, CHUNK_OVERLAP_CHARS, page_num=1, default_section="Pagina Web")
        self._compute_chunk_embeddings(chunks)

        synthesized = self.llm.synthesize_second_brain_note(
            title=title,
            raw_text_or_chunk_summaries=clean_text,
            source_type="web",
            source_origin=fetch_res["url"],
        )
        title = custom_title or synthesized.get("title") or title

        doc_embedding = self._compute_embedding(clean_text[:3000])

        note_file_name = f"{today_str}_{slug}.md"
        note_path = self.notes_dir / note_file_name

        raw_file_name = f"{today_str}_{slug}_snapshot.txt"
        raw_path = self.raw_dir / raw_file_name

        raw_path.parent.mkdir(parents=True, exist_ok=True)
        raw_path.write_text(
            f"URL: {fetch_res['url']}\nSnapshot Date: {fetch_res['snapshot_timestamp']}\n\n{clean_text}",
            encoding="utf-8",
        )

        doc_id = self.db.save_document(
            title=title,
            slug=slug,
            source_type="web",
            source_origin=fetch_res["url"],
            content_hash=content_hash,
            summary_md="",
            executive_summary=synthesized.get("executive_summary", ""),
            note_path=str(note_path),
            raw_path=str(raw_path),
            page_count=1,
            embedding=doc_embedding,
            tags=synthesized.get("tags", []),
            chunks=chunks,
        )

        backlinks = self.db.compute_and_save_links(doc_id)

        md_text = self.format_second_brain_markdown(
            doc_id=doc_id,
            title=title,
            slug=slug,
            source_type="web",
            source_origin=fetch_res["url"],
            snapshot_date=today_str,
            page_count=1,
            content_hash=content_hash,
            synthesized=synthesized,
            backlinks=backlinks,
        )
        note_path.parent.mkdir(parents=True, exist_ok=True)
        note_path.write_text(md_text, encoding="utf-8")

        self.db.update_document(
            doc_id=doc_id,
            title=title,
            summary_md=md_text,
            executive_summary=synthesized.get("executive_summary", ""),
            tags=synthesized.get("tags", []),
        )

        for bl in backlinks:
            self.update_markdown_note_file(bl["id"])

        return {
            "status": "success",
            "doc_id": doc_id,
            "slug": slug,
            "title": title,
            "note_path": str(note_path),
            "raw_path": str(raw_path),
            "backlinks": backlinks,
        }

    def ingest_raw_text(self, title: str, content: str, source_origin: str = "Inserimento Manuale") -> dict:
        """
        Ingests directly provided raw text content.
        """
        self.check_video_exclusion(source_origin)
        clean_text = content.strip()
        if not clean_text:
            raise ValueError("Il contenuto testuale non può essere vuoto.")

        content_hash = hashlib.sha256(clean_text.encode("utf-8")).hexdigest()
        existing = self.db.find_by_hash(content_hash)
        if existing:
            return {
                "status": "duplicate",
                "doc_id": existing["id"],
                "slug": existing["slug"],
                "title": existing["title"],
                "content_hash": content_hash,
            }

        today_str = datetime.date.today().isoformat()
        slug = slugify(title)

        chunks = chunk_text(clean_text, CHUNK_SIZE_CHARS, CHUNK_OVERLAP_CHARS, page_num=1, default_section="Testo")
        self._compute_chunk_embeddings(chunks)

        synthesized = self.llm.synthesize_second_brain_note(
            title=title,
            raw_text_or_chunk_summaries=clean_text,
            source_type="text",
            source_origin=source_origin,
        )
        title = synthesized.get("title") or title

        doc_embedding = self._compute_embedding(clean_text[:3000])

        note_file_name = f"{today_str}_{slug}.md"
        note_path = self.notes_dir / note_file_name

        raw_file_name = f"{today_str}_{slug}_raw.txt"
        raw_path = self.raw_dir / raw_file_name

        raw_path.parent.mkdir(parents=True, exist_ok=True)
        raw_path.write_text(clean_text, encoding="utf-8")

        doc_id = self.db.save_document(
            title=title,
            slug=slug,
            source_type="text",
            source_origin=source_origin,
            content_hash=content_hash,
            summary_md="",
            executive_summary=synthesized.get("executive_summary", ""),
            note_path=str(note_path),
            raw_path=str(raw_path),
            page_count=1,
            embedding=doc_embedding,
            tags=synthesized.get("tags", []),
            chunks=chunks,
        )

        backlinks = self.db.compute_and_save_links(doc_id)

        md_text = self.format_second_brain_markdown(
            doc_id=doc_id,
            title=title,
            slug=slug,
            source_type="text",
            source_origin=source_origin,
            snapshot_date=today_str,
            page_count=1,
            content_hash=content_hash,
            synthesized=synthesized,
            backlinks=backlinks,
        )
        note_path.parent.mkdir(parents=True, exist_ok=True)
        note_path.write_text(md_text, encoding="utf-8")

        self.db.update_document(
            doc_id=doc_id,
            title=title,
            summary_md=md_text,
            executive_summary=synthesized.get("executive_summary", ""),
            tags=synthesized.get("tags", []),
        )

        for bl in backlinks:
            self.update_markdown_note_file(bl["id"])

        return {
            "status": "success",
            "doc_id": doc_id,
            "slug": slug,
            "title": title,
            "note_path": str(note_path),
            "raw_path": str(raw_path),
            "backlinks": backlinks,
        }

    def regenerate_note_synthesis(self, doc_id: int) -> dict:
        """
        Re-reads the raw file (or chunks from DB) and regenerates LLM synthesis,
        updating DB, backlinks, and markdown file.
        """
        doc = self.db.get_document(doc_id)
        if not doc:
            raise ValueError(f"Documento con ID {doc_id} non trovato.")

        raw_path_str = doc.get("raw_path")
        text_content = ""
        if raw_path_str and Path(raw_path_str).is_file():
            rp = Path(raw_path_str)
            if rp.suffix.lower() == ".pdf":
                try:
                    pdf_data = self.extract_and_chunk_pdf(rp)
                    text_content = pdf_data["full_text"]
                except Exception:
                    pass
            else:
                try:
                    text_content = rp.read_text(encoding="utf-8")
                except Exception:
                    pass

        if not text_content:
            with self.db._get_connection() as conn:
                rows = conn.execute(
                    "SELECT content FROM chunks WHERE doc_id = ? ORDER BY chunk_index", (doc_id,)
                ).fetchall()
                text_content = "\n\n".join(r["content"] for r in rows if r["content"])

        if not text_content:
            text_content = doc.get("executive_summary") or doc.get("title")

        synthesized = self.llm.synthesize_second_brain_note(
            title=doc["title"],
            raw_text_or_chunk_summaries=text_content,
            source_type=doc["source_type"],
            source_origin=doc["source_origin"],
        )

        title = synthesized.get("title") or doc["title"]
        today_str = (doc.get("created_at") or datetime.date.today().isoformat())[:10]

        backlinks = self.db.compute_and_save_links(doc_id)

        md_text = self.format_second_brain_markdown(
            doc_id=doc_id,
            title=title,
            slug=doc["slug"],
            source_type=doc["source_type"],
            source_origin=doc["source_origin"],
            snapshot_date=today_str,
            page_count=doc.get("page_count", 1),
            content_hash=doc.get("content_hash", ""),
            synthesized=synthesized,
            backlinks=backlinks,
        )

        note_path = Path(doc["note_path"])
        note_path.parent.mkdir(parents=True, exist_ok=True)
        note_path.write_text(md_text, encoding="utf-8")

        self.db.update_document(
            doc_id=doc_id,
            title=title,
            summary_md=md_text,
            executive_summary=synthesized.get("executive_summary", ""),
            tags=synthesized.get("tags", []),
        )

        return {
            "status": "success",
            "doc_id": doc_id,
            "title": title,
            "slug": doc["slug"],
            "note_path": str(note_path),
            "backlinks": backlinks,
        }

    def scan_and_process_input_dir(
        self,
        progress_callback: Optional[Callable[[dict[str, Any]], None]] = None,
    ) -> dict:
        """
        Scans input_dir for .txt, .md, .pdf, .docx, .doc, .url, .links files.
        Processes each, moves successes/duplicates to raw_dir,
        and moves failed items to failed_dir with an error reason file.
        """
        self.input_dir.mkdir(parents=True, exist_ok=True)
        self.failed_dir.mkdir(parents=True, exist_ok=True)
        self.raw_dir.mkdir(parents=True, exist_ok=True)

        processed_items: list[dict] = []
        duplicate_items: list[dict] = []
        failed_items: list[dict] = []

        candidate_files = [
            p for p in sorted(self.input_dir.iterdir())
            if p.is_file() and not p.name.startswith(".")
        ]
        total_files = len(candidate_files)

        if progress_callback:
            progress_callback({
                "total": total_files,
                "current": 0,
                "current_file": None,
                "processed": 0,
                "duplicates": 0,
                "failed": 0,
            })

        for idx, item in enumerate(candidate_files, start=1):
            if progress_callback:
                progress_callback({
                    "total": total_files,
                    "current": idx,
                    "current_file": item.name,
                    "processed": len(processed_items),
                    "duplicates": len(duplicate_items),
                    "failed": len(failed_items),
                })

            try:
                self.check_video_exclusion(item.name)

                ext = item.suffix.lower()
                if ext not in (".txt", ".md", ".pdf", ".docx", ".doc", ".url", ".links"):
                    raise ValueError(
                        f"Formato file non supportato ({ext}): inserisci documenti Office (.docx, .doc), di testo (.txt, .md), PDF (.pdf) o collegamenti (.url, .links)."
                    )

                if ext in (".txt", ".md"):
                    res = self.ingest_text_file(item, move_to_processed=True)
                    if res.get("status") == "duplicate":
                        duplicate_items.append(res)
                    else:
                        processed_items.append(res)

                elif ext == ".pdf":
                    res = self.ingest_pdf_file(item, move_to_processed=True)
                    if res.get("status") == "duplicate":
                        duplicate_items.append(res)
                    else:
                        processed_items.append(res)

                elif ext in (".docx", ".doc"):
                    res = self.ingest_office_file(item, move_to_processed=True)
                    if res.get("status") == "duplicate":
                        duplicate_items.append(res)
                    else:
                        processed_items.append(res)

                elif ext in (".url", ".links"):
                    content = item.read_text(encoding="utf-8")
                    lines = [line.strip() for line in content.splitlines() if line.strip() and not line.startswith("#")]
                    if not lines:
                        raise ValueError(f"Nessun URL trovato nel file {item.name}")

                    url_results = []
                    for line_url in lines:
                        u_res = self.ingest_url(line_url)
                        if u_res.get("status") == "duplicate":
                            duplicate_items.append(u_res)
                        else:
                            processed_items.append(u_res)
                        url_results.append(u_res)

                    dest_file = self.raw_dir / f"{datetime.date.today().isoformat()}_{item.name}"
                    shutil.move(str(item), str(dest_file))

            except Exception as e:
                err_msg = str(e)
                stack = traceback.format_exc()
                dest_failed_file = self.failed_dir / item.name
                error_log_file = self.failed_dir / f"{item.name}.error.txt"

                try:
                    if item.exists():
                        shutil.move(str(item), str(dest_failed_file))
                    error_log_file.write_text(
                        f"Data Errore: {datetime.datetime.now(datetime.timezone.utc).isoformat()}\n"
                        f"File: {item.name}\n"
                        f"Messaggio: {err_msg}\n\n"
                        f"Traceback:\n{stack}",
                        encoding="utf-8",
                    )
                except Exception:
                    pass

                failed_items.append(
                    {
                        "file": item.name,
                        "error": err_msg,
                    }
                )

        if progress_callback:
            progress_callback({
                "total": total_files,
                "current": total_files,
                "current_file": None,
                "processed": len(processed_items),
                "duplicates": len(duplicate_items),
                "failed": len(failed_items),
            })

        return {
            "processed": processed_items,
            "duplicates": duplicate_items,
            "failed": failed_items,
        }

"""
Esportatore di report di ricerca e sintesi Second Brain in formato PDF (usando fpdf2).
"""
from __future__ import annotations

import datetime
from pathlib import Path
import re
from typing import Optional

from fpdf import FPDF

from app.config import EXPORTS_DIR


def _sanitize_pdf_text(text: str) -> str:
    """
    Sanitizza il testo per garantire compatibilità al 100% con i font standard Latin-1 di FPDF,
    evitando FPDFUnicodeEncodingException.
    """
    if not text:
        return ""
    replacements = {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2014": " - ",
        "\u2013": " - ",
        "\u2026": "...",
        "\u2022": "-",
        "\u2192": "->",
        "\u2190": "<-",
        "\u2713": "[OK]",
        "\u00a0": " ",
        "\t": "    ",
    }
    for orig, rep in replacements.items():
        text = text.replace(orig, rep)

    # Rimozione caratteri di controllo non stampabili eccetto newline
    text = "".join(ch for ch in text if ch == "\n" or ch == "\r" or ord(ch) >= 32)

    # Fallback sicuro encoding latin-1
    return text.encode("latin-1", "replace").decode("latin-1")


class _SecondBrainPDF(FPDF):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.set_auto_page_break(auto=True, margin=18)

    def header(self):
        self.set_font("helvetica", "B", 10)
        self.set_text_color(90, 100, 120)
        self.cell(
            0,
            8,
            _sanitize_pdf_text("MINI SECOND BRAIN — Report di Ricerca & Sintesi Conoscenza"),
            border="B",
            align="L",
        )
        self.ln(6)

    def footer(self):
        self.set_y(-14)
        self.set_font("helvetica", "I", 8)
        self.set_text_color(130, 135, 145)
        pag_str = _sanitize_pdf_text(f"Pagina {self.page_no()} di {{nb}}")
        self.cell(0, 10, pag_str, align="R")


class SearchPDFExporter:
    def __init__(self, exports_dir: Path = EXPORTS_DIR):
        self.exports_dir = exports_dir
        self.exports_dir.mkdir(parents=True, exist_ok=True)

    def export_search_to_pdf(
        self,
        search_data: dict,
        output_filename: Optional[str] = None,
    ) -> Path:
        """
        Genera un documento PDF strutturato e professionale con:
        - Header e timestamp
        - Box della query ricercata e filtri
        - Risposta RAG formattata
        - Citazioni e fonti verificate con numero di pagina ed estratto
        """
        pdf = _SecondBrainPDF(orientation="P", unit="mm", format="A4")
        pdf.alias_nb_pages()
        pdf.add_page()
        pdf.set_margins(18, 18, 18)

        now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        question = search_data.get("question") or search_data.get("query") or "N/D"
        tags_filter = search_data.get("tags_filter", [])
        answer_md = search_data.get("answer_md", "")
        citations = search_data.get("citations", [])

        # Intestazione principale
        pdf.set_y(22)
        pdf.set_font("helvetica", "B", 18)
        pdf.set_text_color(24, 39, 72)
        pdf.cell(0, 10, _sanitize_pdf_text("Report di Ricerca & Sintesi RAG"), new_x="LMARGIN", new_y="NEXT")

        pdf.set_font("helvetica", "", 9)
        pdf.set_text_color(110, 115, 125)
        pdf.cell(0, 5, _sanitize_pdf_text(f"Data generazione: {now_str}"), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(4)

        # Box Domanda / Query
        pdf.set_fill_color(242, 245, 250)
        pdf.set_draw_color(200, 210, 225)
        pdf.set_line_width(0.3)
        pdf.rect(pdf.get_x(), pdf.get_y(), 174, 22, style="DF")

        orig_x = pdf.get_x()
        orig_y = pdf.get_y()

        pdf.set_xy(orig_x + 4, orig_y + 3)
        pdf.set_font("helvetica", "B", 10)
        pdf.set_text_color(30, 50, 90)
        pdf.cell(0, 5, _sanitize_pdf_text("DOMANDA / QUERY RICERCATA:"), new_x="LMARGIN", new_y="NEXT")

        pdf.set_x(orig_x + 4)
        pdf.set_font("helvetica", "", 10)
        pdf.set_text_color(20, 25, 35)
        pdf.multi_cell(166, 5, _sanitize_pdf_text(question))

        if tags_filter:
            pdf.set_x(orig_x + 4)
            pdf.set_font("helvetica", "I", 8)
            pdf.set_text_color(80, 90, 110)
            tag_str = ", ".join(tags_filter)
            pdf.cell(0, 4, _sanitize_pdf_text(f"Filtri applicati: {tag_str}"), new_x="LMARGIN", new_y="NEXT")

        pdf.set_y(orig_y + 26)

        # Sezione Risposta Sintetizzata
        pdf.set_font("helvetica", "B", 13)
        pdf.set_text_color(24, 39, 72)
        pdf.cell(0, 8, _sanitize_pdf_text("Risposta Sintetizzata dal Second Brain"), new_x="LMARGIN", new_y="NEXT")
        pdf.line(pdf.get_x(), pdf.get_y(), pdf.get_x() + 174, pdf.get_y())
        pdf.ln(4)

        # Renderizza il markdown in paragrafi ed elenchi
        pdf.set_font("helvetica", "", 10)
        pdf.set_text_color(35, 40, 50)
        self._render_markdown_body(pdf, answer_md)

        pdf.ln(6)

        # Sezione Fonti Citate e Riferimenti Verificati
        pdf.set_font("helvetica", "B", 13)
        pdf.set_text_color(24, 39, 72)
        pdf.cell(0, 8, _sanitize_pdf_text("Fonti Citate e Riferimenti Verificati (Grounded Citations)"), new_x="LMARGIN", new_y="NEXT")
        pdf.line(pdf.get_x(), pdf.get_y(), pdf.get_x() + 174, pdf.get_y())
        pdf.ln(4)

        if not citations:
            pdf.set_font("helvetica", "I", 9)
            pdf.set_text_color(120, 125, 135)
            pdf.cell(0, 6, _sanitize_pdf_text("Nessuna fonte specifica associata."), new_x="LMARGIN", new_y="NEXT")
        else:
            for i, cit in enumerate(citations, 1):
                title = cit.get("title") or cit.get("doc_title", f"Fonte #{i}")
                stype = cit.get("source_type", "doc").upper()
                origin = cit.get("source_origin", "")
                page = cit.get("page_num", 1)
                score = cit.get("score", 0.0)
                excerpt = cit.get("excerpt") or cit.get("content_snippet", "")

                pdf.set_fill_color(248, 249, 251)
                pdf.set_draw_color(215, 220, 230)
                box_y = pdf.get_y()

                pdf.set_font("helvetica", "B", 9)
                pdf.set_text_color(20, 45, 95)
                heading_line = f"[{i}] {title} | {stype} | Pag. {page} | Score: {score:.2f}"
                pdf.cell(0, 6, _sanitize_pdf_text(heading_line), new_x="LMARGIN", new_y="NEXT", fill=True)

                if origin:
                    pdf.set_font("helvetica", "I", 8)
                    pdf.set_text_color(100, 110, 125)
                    pdf.cell(0, 4, _sanitize_pdf_text(f"Origine: {origin}"), new_x="LMARGIN", new_y="NEXT")

                if excerpt:
                    pdf.set_font("helvetica", "", 8.5)
                    pdf.set_text_color(50, 55, 65)
                    clean_excerpt = re.sub(r"\s+", " ", excerpt).strip()
                    if len(clean_excerpt) > 300:
                        clean_excerpt = clean_excerpt[:300] + "..."
                    pdf.set_x(pdf.l_margin)
                    pdf.multi_cell(0, 4.5, _sanitize_pdf_text(f'"{clean_excerpt}"'), new_x="LMARGIN", new_y="NEXT")

                pdf.ln(3)

        # Nome file di output
        if not output_filename:
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            safe_q = re.sub(r"[^a-zA-Z0-9_\-]+", "_", question)[:30].strip("_")
            output_filename = f"ricerca_{safe_q}_{timestamp}.pdf"

        out_path = self.exports_dir / output_filename
        pdf.output(str(out_path))
        return out_path

    def _render_markdown_body(self, pdf: FPDF, md_text: str) -> None:
        """
        Formatta blocchi markdown semplici (titoli #, elenchi -, paragrafi, corsivo/grassetto semplificato).
        """
        lines = md_text.split("\n")
        for line in lines:
            stripped = line.strip()
            if not stripped:
                pdf.ln(2)
                continue

            # Titoli Markdown
            if stripped.startswith("### "):
                pdf.ln(2)
                pdf.set_font("helvetica", "B", 10.5)
                pdf.set_text_color(30, 50, 80)
                pdf.cell(0, 6, _sanitize_pdf_text(stripped[4:]), new_x="LMARGIN", new_y="NEXT")
                pdf.set_font("helvetica", "", 10)
                pdf.set_text_color(35, 40, 50)
                continue
            elif stripped.startswith("## "):
                pdf.ln(3)
                pdf.set_font("helvetica", "B", 11.5)
                pdf.set_text_color(24, 39, 72)
                pdf.cell(0, 7, _sanitize_pdf_text(stripped[3:]), new_x="LMARGIN", new_y="NEXT")
                pdf.set_font("helvetica", "", 10)
                pdf.set_text_color(35, 40, 50)
                continue
            elif stripped.startswith("# "):
                pdf.ln(4)
                pdf.set_font("helvetica", "B", 12.5)
                pdf.set_text_color(20, 35, 65)
                pdf.cell(0, 8, _sanitize_pdf_text(stripped[2:]), new_x="LMARGIN", new_y="NEXT")
                pdf.set_font("helvetica", "", 10)
                pdf.set_text_color(35, 40, 50)
                continue

            # Elenchi puntati
            if stripped.startswith("- ") or stripped.startswith("* "):
                bullet_content = stripped[2:].strip()
                clean_bullet = re.sub(r"\*\*([^*]+)\*\*", r"\1", bullet_content)
                clean_bullet = re.sub(r"\*([^*]+)\*", r"\1", clean_bullet)
                clean_bullet = re.sub(r"`([^`]+)`", r"\1", clean_bullet)
                pdf.set_x(pdf.l_margin + 4)
                pdf.multi_cell(0, 5, _sanitize_pdf_text(f"- {clean_bullet}"), new_x="LMARGIN", new_y="NEXT")
                continue

            # Paragrafo normale
            # Rimozione semplificata di markdown bold/italic tags
            clean_text = re.sub(r"\*\*([^*]+)\*\*", r"\1", stripped)
            clean_text = re.sub(r"\*([^*]+)\*", r"\1", clean_text)
            clean_text = re.sub(r"`([^`]+)`", r"\1", clean_text)
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(0, 5, _sanitize_pdf_text(clean_text), new_x="LMARGIN", new_y="NEXT")

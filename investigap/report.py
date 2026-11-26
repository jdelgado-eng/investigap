"""Construcción del artículo de Estado del Arte y exportación PDF / Word.

Una sola fuente de verdad: `build_blocks()` produce una lista de bloques tipados y de ahí
salen el Markdown, el PDF y el Word. La vista previa de Resultados se renderiza DESDE ese
mismo PDF, de modo que lo que ves es exactamente lo que descargas.

Estructura (guía PUCP 2021, sin la línea de investigación del Departamento ni límites de páginas):
Título (ES/EN) · Resumen · Palabras clave · Abstract · Keywords · Índice ·
1 Introducción · 2–6 Cuerpo del trabajo · 7 Reflexiones finales · Referencias.
La bibliografía y las citas se generan por código (citations.py), no por el modelo.
"""
from __future__ import annotations
from datetime import datetime
from io import BytesIO
from pathlib import Path
import re
from investigap import citations
from investigap.pipeline import BODY_SECTIONS, ALL_KEYS

LABELS = {
    False: {"title_prefix": "Título", "researcher": "Investigador", "date": "Fecha de elaboración",
            "corpus": "Corpus documental", "docs": "documento(s)", "abstract": "Resumen", "abstract_en": "Abstract",
            "keywords": "Palabras clave", "keywords_en": "Keywords", "index": "Índice", "refs": "Referencias",
            "intro": "Introducción", "reflexiones": "Reflexiones finales", "unknown": "No consignado",
            "note": "Síntesis documental asistida por IA. El análisis se limita a los PDF aportados por el investigador; "
                    "los metadatos, las citas y las interpretaciones requieren verificación humana.",
            "refs_note": "Referencias elaboradas a partir de los metadatos de los PDF; contrástalas con la publicación original."},
    True: {"title_prefix": "Title", "researcher": "Researcher", "date": "Preparation date",
           "corpus": "Documentary corpus", "docs": "document(s)", "abstract": "Abstract", "abstract_en": "Abstract",
           "keywords": "Keywords", "keywords_en": "Keywords", "index": "Index", "refs": "References",
           "intro": "Introduction", "reflexiones": "Final reflections", "unknown": "Not specified",
           "note": "AI-assisted documentary synthesis. The analysis is limited to the PDFs supplied by the researcher; "
                   "metadata, citations and interpretations require human verification.",
           "refs_note": "References compiled from PDF metadata; verify them against the original publication."},
}


def _format_date(value: str | None) -> str:
    if not value:
        return "—"
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return str(value)[:10]


# ── Estado del caso ──────────────────────────────────────────────────────────
def is_new_style(case: dict) -> bool:
    return bool(case.get("sections"))


def report_ready(case: dict) -> bool:
    if is_new_style(case):
        return all((case.get("sections") or {}).get(k) for k in ALL_KEYS) and bool(case.get("front"))
    return bool(case.get("estado_arte") and case.get("brechas"))


def translation_ready(case: dict) -> bool:
    tr = case.get("translation_en") or {}
    if is_new_style(case):
        return all((tr.get("sections") or {}).get(k) for k in ALL_KEYS)
    return bool(tr.get("estado_arte") and tr.get("brechas"))


def section_titles(english: bool) -> dict[str, str]:
    labels = LABELS[english]
    titles = {"intro": labels["intro"], "reflexiones": labels["reflexiones"]}
    titles.update({k: (en if english else es) for k, es, en, _ in BODY_SECTIONS})
    return titles


# ── Markdown del modelo → bloques ────────────────────────────────────────────
def _table_cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _is_table_separator(line: str) -> bool:
    cells = _table_cells(line)
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell.replace(" ", "")) for cell in cells)


def _strip_md(text: str) -> str:
    return text.replace("**", "").replace("`", "")


def parse_markdown(text: str, *, number: str | None = None) -> tuple[list[dict], list[dict]]:
    """Convierte Markdown en bloques. Si `number` se da (p. ej. «3»), numera ### → 3.1 y #### → 3.1.1.

    Devuelve (bloques, entradas_de_índice_del_nivel_2_y_3).
    """
    lines = (text or "").splitlines()
    blocks, toc, i = [], [], 0
    sub = subsub = 0
    while i < len(lines):
        raw, line = lines[i], lines[i].strip()
        if not line:
            i += 1
            continue
        if line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                if not _is_table_separator(lines[i].strip()):
                    rows.append(_table_cells(lines[i]))
                i += 1
            if rows:
                blocks.append({"kind": "table", "rows": rows})
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            level, title = len(m.group(1)), _strip_md(m.group(2)).strip()
            if number is not None and level >= 3:
                if level == 3:
                    sub, subsub = sub + 1, 0
                    label = f"{number}.{sub} {title}"
                    toc.append({"level": 2, "text": label})
                    blocks.append({"kind": "h2", "text": label})
                else:
                    subsub += 1
                    label = f"{number}.{max(sub, 1)}.{subsub} {title}"
                    toc.append({"level": 3, "text": label})
                    blocks.append({"kind": "h3", "text": label})
            else:
                blocks.append({"kind": {1: "h1", 2: "h1", 3: "h2"}.get(level, "h3"), "text": title})
        elif re.match(r"^[-*•]\s+", line):
            blocks.append({"kind": "bullet", "text": re.sub(r"^[-*•]\s+", "", line)})
        elif re.match(r"^\d+[.)]\s+", line):
            m2 = re.match(r"^(\d+)[.)]\s+(.*)$", line)
            blocks.append({"kind": "numbered", "n": m2.group(1), "text": m2.group(2)})
        else:
            blocks.append({"kind": "p", "text": line})
        i += 1
    return blocks, toc


# ── Bloques del documento ────────────────────────────────────────────────────
def build_blocks(case: dict, papers: list[dict], *, english: bool = False) -> list[dict]:
    if not is_new_style(case):
        from investigap.report_legacy import build_report_markdown as legacy
        return parse_markdown(legacy(case, papers, english=english))[0]

    L = LABELS[english]
    ctx = case.get("ctx", {})
    front = case.get("front") or {}
    sections = ((case.get("translation_en") or {}).get("sections") or {}) if english else (case.get("sections") or {})
    titles = section_titles(english)
    es_title = ctx.get("titulo") or "Investigación sin título"
    main_title = (front.get("title_en") or es_title) if english else es_title
    other_title = es_title if english else front.get("title_en", "")
    keywords_es = ctx.get("keywords") or ", ".join(ctx.get("keywords_list", []))
    investigator = ctx.get("investigador") or L["unknown"]

    blocks: list[dict] = [{"kind": "title", "text": main_title}]
    if other_title:
        blocks.append({"kind": "subtitle", "text": other_title})
    blocks += [
        {"kind": "meta", "text": f"**{L['researcher']}:** {investigator}  ·  **{L['date']}:** {_format_date(case.get('created_at'))}"
                                 f"  ·  **{L['corpus']}:** {len(papers)} {L['docs']}"},
        {"kind": "note", "text": L["note"]},
    ]
    if english:
        blocks += [{"kind": "h1", "text": L["abstract"]}, {"kind": "p", "text": front.get("abstract", "")},
                   {"kind": "p", "text": f"**{L['keywords']}:** {front.get('keywords_en', '')}"}]
    else:
        blocks += [{"kind": "h1", "text": L["abstract"]}, {"kind": "p", "text": front.get("resumen", "")},
                   {"kind": "p", "text": f"**{L['keywords']}:** {keywords_es}"},
                   {"kind": "h1", "text": L["abstract_en"]}, {"kind": "p", "text": front.get("abstract", "")},
                   {"kind": "p", "text": f"**{L['keywords_en']}:** {front.get('keywords_en', '')}"}]

    body: list[dict] = []
    toc: list[dict] = []
    for n, key in enumerate(ALL_KEYS, 1):
        heading = f"{n}. {titles[key]}"
        toc.append({"level": 1, "text": heading})
        parsed, sub_toc = parse_markdown(sections.get(key, ""), number=str(n))
        toc.extend(sub_toc)
        body += [{"kind": "h1", "text": heading}] + parsed
    ref_title = L["refs"]
    toc.append({"level": 1, "text": ref_title})

    blocks.append({"kind": "h1", "text": L["index"]})
    blocks += [{"kind": f"toc{min(t['level'], 3)}", "text": t["text"]} for t in toc]
    blocks.append({"kind": "pagebreak"})
    blocks += body
    blocks += [{"kind": "h1", "text": ref_title}, {"kind": "note", "text": L["refs_note"]}]
    blocks += [{"kind": "ref", "text": r} for r in citations.sorted_references(papers)]
    return blocks


def body_text(case: dict, papers: list[dict]) -> str:
    """Texto del cuerpo (introducción a reflexiones) en español, sin resumen ni bibliografía."""
    titles = section_titles(False)
    return "\n\n".join(f"## {titles[k]}\n{(case.get('sections') or {}).get(k, '')}" for k in ALL_KEYS
                       if (case.get("sections") or {}).get(k))


# ── Salidas ──────────────────────────────────────────────────────────────────
def blocks_to_markdown(blocks: list[dict]) -> str:
    out = []
    for b in blocks:
        k = b["kind"]
        if k == "title":
            out.append(f"# {b['text']}")
        elif k == "subtitle":
            out.append(f"*{b['text']}*")
        elif k == "h1":
            out.append(f"## {b['text']}")
        elif k == "h2":
            out.append(f"### {b['text']}")
        elif k == "h3":
            out.append(f"#### {b['text']}")
        elif k.startswith("toc"):
            out.append("  " * (int(k[3]) - 1) + f"- {b['text']}")
        elif k == "bullet":
            out.append(f"- {b['text']}")
        elif k == "numbered":
            out.append(f"{b['n']}. {b['text']}")
        elif k == "ref":
            out.append(f"- {b['text']}")
        elif k == "note":
            out.append(f"*{b['text']}*")
        elif k == "table":
            rows = b["rows"]
            out.append("| " + " | ".join(rows[0]) + " |")
            out.append("|" + "---|" * len(rows[0]))
            out += ["| " + " | ".join(r) + " |" for r in rows[1:]]
        elif k != "pagebreak":
            out.append(b["text"])
        if not k.startswith("toc"):
            out.append("")
    return "\n".join(out).strip()


def build_report_markdown(case: dict, papers: list[dict], *, english: bool = False) -> str:
    if not is_new_style(case) and not (case.get("estado_arte") or case.get("brechas")):
        return ""
    if is_new_style(case) and not any((case.get("sections") or {}).values()):
        return ""
    return blocks_to_markdown(build_blocks(case, papers, english=english))


def _inline_markup(value: str) -> str:
    from xml.sax.saxutils import escape
    text = escape(str(value or ""))
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<i>\1</i>", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    return text


def _require_ready(case: dict, english: bool):
    if not report_ready(case):
        raise ValueError("El documento requiere todas sus secciones antes de exportarse")
    if english and not translation_ready(case):
        raise ValueError("La traducción inglesa del documento aún no está disponible")


def generate_docx(case: dict, papers: list[dict], *, english: bool = False) -> bytes:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
    from docx.shared import Cm, Pt
    _require_ready(case, english)
    doc = Document()
    for section in doc.sections:
        section.top_margin = section.bottom_margin = Cm(2.3)
        section.left_margin = section.right_margin = Cm(2.5)
    normal = doc.styles["Normal"]
    normal.font.name = "Arial"
    normal.font.size = Pt(10.5)
    normal.paragraph_format.space_after = Pt(6)

    def runs(paragraph, text):
        for part in re.split(r"(\*\*[^*]+\*\*|(?<!\*)\*[^*]+\*(?!\*))", text):
            if part.startswith("**") and part.endswith("**") and len(part) > 4:
                paragraph.add_run(part[2:-2]).bold = True
            elif part.startswith("*") and part.endswith("*") and len(part) > 2:
                paragraph.add_run(part[1:-1]).italic = True
            elif part:
                paragraph.add_run(part)

    for b in build_blocks(case, papers, english=english):
        k = b["kind"]
        if k == "title":
            doc.add_heading(b["text"], level=0)
        elif k == "h1":
            doc.add_heading(b["text"], level=1)
        elif k == "h2":
            doc.add_heading(b["text"], level=2)
        elif k == "h3":
            doc.add_heading(b["text"], level=3)
        elif k == "pagebreak":
            doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        elif k == "table":
            rows = b["rows"]
            table = doc.add_table(rows=0, cols=max(len(r) for r in rows))
            table.style = "Table Grid"
            for row in rows:
                cells = table.add_row().cells
                for c, cell in enumerate(cells):
                    cell.text = row[c] if c < len(row) else ""
        elif k == "bullet":
            runs(doc.add_paragraph(style="List Bullet"), b["text"])
        elif k == "numbered":
            runs(doc.add_paragraph(style="List Number"), b["text"])
        elif k.startswith("toc"):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.6 * (int(k[3]) - 1))
            p.paragraph_format.space_after = Pt(2)
            runs(p, b["text"])
        elif k == "ref":
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(1.0)
            p.paragraph_format.first_line_indent = Cm(-1.0)
            runs(p, b["text"])
        else:
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER if k in ("subtitle", "meta") else WD_ALIGN_PARAGRAPH.JUSTIFY
            runs(p, f"*{b['text']}*" if k in ("subtitle", "note") else b["text"])
    buffer = BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


_FONT_CANDIDATES = [  # (regular, bold, italic, bold-italic)
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/ariali.ttf", "C:/Windows/Fonts/arialbi.ttf"),
    ("/Library/Fonts/Arial.ttf", "/Library/Fonts/Arial Bold.ttf", "/Library/Fonts/Arial Italic.ttf", "/Library/Fonts/Arial Bold Italic.ttf"),
    ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
     "/usr/share/fonts/truetype/liberation/LiberationSans-Italic.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-BoldItalic.ttf"),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
     "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-BoldOblique.ttf"),
]


def _register_fonts() -> str:
    """Registra una familia Unicode con negrita y cursiva. Si no hay TTF, usa Helvetica (incluye <b>/<i>)."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.fonts import addMapping
    for regular, bold, italic, bold_italic in _FONT_CANDIDATES:
        if not Path(regular).is_file():
            continue
        try:
            pdfmetrics.registerFont(TTFont("IG", regular))
            files = {"IG-B": bold, "IG-I": italic, "IG-BI": bold_italic}
            for name, path in files.items():
                pdfmetrics.registerFont(TTFont(name, path if Path(path).is_file() else regular))
            addMapping("IG", 0, 0, "IG"); addMapping("IG", 1, 0, "IG-B")
            addMapping("IG", 0, 1, "IG-I"); addMapping("IG", 1, 1, "IG-BI")
            return "IG"
        except Exception:
            continue
    return "Helvetica"


def generate_pdf(case: dict, papers: list[dict], *, english: bool = False) -> bytes:
    """PDF con el mismo contenido que el Markdown y el Word."""
    _require_ready(case, english)
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak

    font = _register_fonts()
    bold = "Helvetica-Bold" if font == "Helvetica" else "IG-B"
    buffer = BytesIO()
    page_width, _ = A4
    ctx = case.get("ctx", {})
    document = SimpleDocTemplate(
        buffer, pagesize=A4, rightMargin=2.3 * cm, leftMargin=2.3 * cm, topMargin=2.3 * cm, bottomMargin=2.2 * cm,
        title=f"InvestiGAP - {ctx.get('titulo', 'Estado del Arte')}", author=ctx.get("investigador", "InvestiGAP"))
    base = getSampleStyleSheet()["Normal"]
    ink, accent = colors.HexColor("#1f2430"), colors.HexColor("#29255e")
    normal = ParagraphStyle("N", parent=base, fontName=font, fontSize=10, leading=15, alignment=TA_JUSTIFY,
                            spaceAfter=7, textColor=ink)
    styles = {
        "title": ParagraphStyle("T", parent=normal, fontName=bold, fontSize=19, leading=24, alignment=TA_CENTER,
                                textColor=accent, spaceAfter=6),
        "subtitle": ParagraphStyle("ST", parent=normal, fontSize=11.5, leading=15, alignment=TA_CENTER,
                                   textColor=colors.HexColor("#4a4f63"), spaceAfter=10),
        "meta": ParagraphStyle("M", parent=normal, fontSize=8.8, leading=12, alignment=TA_CENTER,
                               textColor=colors.HexColor("#555866"), spaceAfter=4),
        "note": ParagraphStyle("NO", parent=normal, fontSize=8.3, leading=11.5, textColor=colors.HexColor("#6a6e7d"),
                               alignment=TA_LEFT, spaceAfter=8),
        "h1": ParagraphStyle("H1", parent=normal, fontName=bold, fontSize=14, leading=18, alignment=TA_LEFT,
                             textColor=accent, spaceBefore=14, spaceAfter=7, keepWithNext=True),
        "h2": ParagraphStyle("H2", parent=normal, fontName=bold, fontSize=11.5, leading=15, alignment=TA_LEFT,
                             textColor=colors.HexColor("#332c9c"), spaceBefore=10, spaceAfter=5, keepWithNext=True),
        "h3": ParagraphStyle("H3", parent=normal, fontName=bold, fontSize=10.3, leading=14, alignment=TA_LEFT,
                             textColor=colors.HexColor("#242c42"), spaceBefore=7, spaceAfter=4, keepWithNext=True),
        "bullet": ParagraphStyle("B", parent=normal, alignment=TA_LEFT, leftIndent=12, spaceAfter=4),
        "ref": ParagraphStyle("R", parent=normal, alignment=TA_LEFT, leftIndent=22, firstLineIndent=-22, spaceAfter=6),
    }
    for level in (1, 2, 3):
        styles[f"toc{level}"] = ParagraphStyle(f"TOC{level}", parent=normal, alignment=TA_LEFT, spaceAfter=2,
                                               leftIndent=14 * (level - 1), fontName=bold if level == 1 else font)
    cell = ParagraphStyle("C", parent=normal, fontSize=7.8, leading=10, alignment=TA_LEFT, spaceAfter=0)

    story = []
    for b in build_blocks(case, papers, english=english):
        k = b["kind"]
        if k == "pagebreak":
            story.append(PageBreak())
        elif k == "table":
            rows = [[Paragraph(_inline_markup(c), cell) for c in row] for row in b["rows"]]
            cols = max(len(r) for r in rows)
            for r in rows:
                r.extend([Paragraph("", cell)] * (cols - len(r)))
            table = Table(rows, colWidths=[(page_width - 4.6 * cm) / cols] * cols, repeatRows=1, hAlign="LEFT")
            table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e9e8f5")),
                                       ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#c8c8d2")),
                                       ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                       ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
            story += [table, Spacer(1, 7)]
        elif k == "bullet":
            story.append(Paragraph("•&nbsp;&nbsp;" + _inline_markup(b["text"]), styles["bullet"]))
        elif k == "numbered":
            story.append(Paragraph(f"{b['n']}.&nbsp;&nbsp;" + _inline_markup(b["text"]), styles["bullet"]))
        else:
            text = _inline_markup(b["text"])
            if k == "subtitle":
                text = f"<i>{text}</i>"
            story.append(Paragraph(text, styles.get(k, normal)))

    footer = "InvestiGAP · " + ("Scientific State of the Art" if english else "Estado del Arte Científico")

    def page_footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor("#dadce1"))
        canvas.line(2.3 * cm, 1.7 * cm, page_width - 2.3 * cm, 1.7 * cm)
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#66666f"))
        canvas.drawString(2.3 * cm, 1.35 * cm, footer)
        canvas.drawRightString(page_width - 2.3 * cm, 1.35 * cm, str(doc.page))
        canvas.restoreState()

    document.build(story, onFirstPage=page_footer, onLaterPages=page_footer)
    return buffer.getvalue()


def render_pdf_pages(pdf: bytes, dpi: int = 110) -> list[bytes]:
    """Páginas del PDF como PNG para la vista previa (PyMuPDF). Lo que se ve es lo que se descarga."""
    import fitz
    pages = []
    with fitz.open(stream=pdf, filetype="pdf") as doc:
        for page in doc:
            pages.append(page.get_pixmap(dpi=dpi).tobytes("png"))
    return pages

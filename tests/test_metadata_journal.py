"""Regresiones de la v3: el nombre de la revista/editorial no debe tomarse como lista de autores."""
from io import BytesIO
from reportlab.pdfgen import canvas
from investigap.pdf_metadata import (extract_pdf_metadata, looks_like_journal, metadata_warnings,
                                     first_page_text, _split_authors)


def _pdf(lines, author_meta=""):
    out = BytesIO()
    page = canvas.Canvas(out)
    if author_meta:
        page.setAuthor(author_meta)
    for text, size, y in lines:
        page.setFont("Helvetica-Bold" if size > 13 else "Helvetica", size)
        page.drawString(52, y, text)
    page.showPage()
    page.save()
    return out.getvalue()


def test_journal_name_between_title_and_authors_is_not_an_author():
    data = _pdf([("IEEE Access", 9, 800), ("Generative retrieval for scientific literature reviews", 16, 700),
                 ("Applied Sciences", 11, 672), ("Ana Torres, Daniel Paz", 12, 650),
                 ("DOI: 10.1234/ai.2025.001", 9, 600), ("Abstract", 9, 580)])
    paper = extract_pdf_metadata(data, "p.pdf")
    assert paper["authors"] == "Ana Torres; Daniel Paz"
    assert paper["journal"] == "IEEE Access"


def test_publisher_in_pdf_author_field_is_discarded():
    data = _pdf([("Generative retrieval for scientific literature reviews", 16, 700),
                 ("Ana Torres, Daniel Paz", 12, 672), ("Abstract", 9, 640)], author_meta="MDPI")
    assert extract_pdf_metadata(data, "p.pdf")["authors"] == "Ana Torres; Daniel Paz"


def test_cover_text_and_auto_snapshot_are_stored_for_auditing():
    data = _pdf([("Generative retrieval for scientific literature reviews", 16, 700),
                 ("Ana Torres, Daniel Paz", 12, 672), ("DOI: 10.1234/ai.2025.001", 9, 640)])
    paper = extract_pdf_metadata(data, "p.pdf")
    assert "Generative retrieval" in first_page_text(paper)
    assert paper["auto_extracted"]["authors"] == paper["authors"]
    assert paper["auto_extracted"]["doi"] == "10.1234/ai.2025.001"


def test_helpers_and_warnings():
    assert looks_like_journal("Journal of Applied Research") and looks_like_journal("MDPI")
    assert not looks_like_journal("Ana Torres; Daniel Paz") and not looks_like_journal("Taylor Swift")
    assert _split_authors("Applied Sciences, Ana Torres, Daniel Paz") == "Ana Torres; Daniel Paz"
    assert any("revista" in w for w in metadata_warnings({"authors": "Applied Sciences", "year": "2025", "title": "x", "doi": "10.1/a"}))
    assert metadata_warnings({"authors": "Ana Torres; Daniel Paz", "year": "2025", "title": "Un título", "doi": "10.1/a"}) == []


# ── Regresiones de la revisión 4.1: el TÍTULO no debe terminar en otro campo ─────────────────────
def _pdf_meta(lines, title_meta="", author_meta=""):
    out = BytesIO()
    page = canvas.Canvas(out)
    if title_meta:
        page.setTitle(title_meta)
    if author_meta:
        page.setAuthor(author_meta)
    for text, size, y in lines:
        page.setFont("Helvetica-Bold" if size > 13 else "Helvetica", size)
        page.drawString(52, y, text)
    page.showPage()
    page.save()
    return out.getvalue()


TITLE = "Large Language Models for Systematic Reviews and Information Systems Research"


def test_title_near_top_of_page_is_not_taken_as_the_journal():
    """Estilo arXiv: el título (fuente grande) queda en la franja superior y contiene palabras como Reviews/Systems."""
    data = _pdf_meta([(TITLE, 17, 800), ("Ana Torres, Daniel Paz", 12, 760), ("Abstract", 9, 720)])
    paper = extract_pdf_metadata(data, "p.pdf")
    assert paper["title"] == TITLE
    assert paper["journal"] == ""
    assert paper["authors"] == "Ana Torres; Daniel Paz"


def test_wrong_embedded_pdf_title_loses_against_the_visible_title():
    """El campo Title incrustado suele ser basura (nombre de archivo, «Elsevier Editorial System»...)."""
    data = _pdf_meta([("Journal of Applied Research", 9, 810), (TITLE, 17, 700),
                      ("Ana Torres, Daniel Paz", 12, 672), ("Abstract", 9, 640)],
                     title_meta="Elsevier Editorial System(tm) for Information Processing Manuscript Draft")
    paper = extract_pdf_metadata(data, "p.pdf")
    assert paper["title"] == TITLE
    assert paper["title_origin"].startswith("Portada")
    assert paper["journal"] == "Journal of Applied Research"


def test_matching_embedded_title_is_still_trusted():
    data = _pdf_meta([(TITLE, 17, 700), ("Ana Torres, Daniel Paz", 12, 672)], title_meta=TITLE)
    paper = extract_pdf_metadata(data, "p.pdf")
    assert paper["title"] == TITLE and paper["title_origin"] == "Metadato PDF"


def test_no_field_may_duplicate_the_title():
    from investigap.pdf_metadata import resolve_fields
    out = resolve_fields({"title": TITLE, "authors": TITLE, "journal": TITLE, "year": "2025"})
    assert out["title"] == TITLE and out["journal"] == "" and out["authors"] == ""
    # una revista legítima con palabras parecidas no se toca
    ok = resolve_fields({"title": TITLE, "authors": "Ana Torres", "journal": "Journal of Information Systems", "year": "2025"})
    assert ok["journal"] == "Journal of Information Systems"

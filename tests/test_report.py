from io import BytesIO
from docx import Document
from investigap.report import generate_docx


def test_export_has_auditable_sections():
    case = {"id": "EA-TEST", "ctx": {"titulo": "State of art", "pregunta": "¿Cuál es el problema?"},
            "estado_arte": "## Tema comparado\nSe evidenció un patrón.",
            "brechas": "## Brecha metodológica\nEvidencia documentada.",
            "sources": [{"fuente": "PDF", "fragmento": "Fragmento"}], "model": "demo"}
    content = generate_docx(case, [{"title": "Artículo", "filename": "paper.pdf", "doi": ""}])
    assert content[:2] == b"PK"
    doc = Document(BytesIO(content))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "Fragmento" in text
    assert "limitada" in text
    assert "brecha" in text.lower()


def test_report_integrates_gaps_inside_one_londono_style_document():
    from investigap.report import build_report_markdown
    case = {
        'id': 'EA-TEST', 'created_at': '2026-11-05T12:00:00+00:00',
        'ctx': {'titulo': 'Investigación de prueba', 'investigador': 'Investigador'},
        'estado_arte': '## Resumen\nResumen documental.\n\n## Discusión\nSíntesis crítica.\n\n## Fichas bibliográficas del corpus\nFicha 1.',
        'brechas': '## Vacíos de conocimiento y oportunidades de investigación\nVacío documentado.\n\n## Conclusiones y recomendaciones\nRecomendación documentada.',
        'sources': [{'fuente': 'paper.pdf', 'fragmento': 'Fragmento trazable.'}],
    }
    report = build_report_markdown(case, [{'title': 'Paper', 'authors': 'A. Author', 'year': '2025'}])
    assert report.count('# Estado del Arte Científico') == 1
    assert report.index('## Discusión') < report.index('## Vacíos de conocimiento')
    assert report.index('## Vacíos de conocimiento') < report.index('## Fichas bibliográficas')
    assert report.index('## Fichas bibliográficas') < report.index('## Evidencias y trazabilidad')
    assert report.index('## Evidencias y trazabilidad') < report.index('## Referencias bibliográficas')


# ── Casos creados con la revisión 4 (secciones + front) ──────────────────────
def _new_case():
    from investigap.pipeline import ALL_KEYS
    sections = {k: f"Párrafo integrado de {k} (Torres & Paz, 2025) y (Solis, 2024).\n\n### Subtema\nTexto.\n\n#### Detalle\nMás." for k in ALL_KEYS}
    return {"id": "EA-N", "created_at": "2026-11-20T10:00:00+00:00", "status": "completo",
            "ctx": {"titulo": "IA para brechas", "keywords": "IA, brechas", "investigador": "Joaquín"},
            "sections": sections,
            "front": {"title_en": "AI for gaps", "resumen": "Resumen.", "abstract": "Abstract.", "keywords_en": "AI, gaps"},
            "translation_en": {"sections": {k: v.replace("Párrafo integrado", "Integrated paragraph") for k, v in sections.items()}}}


PAPERS2 = [{"title": "Gap finding", "authors": "Maria Solis", "year": "2024", "filename": "b.pdf"},
           {"title": "Retrieval", "authors": "Ana Torres; Daniel Paz", "year": "2025", "journal": "Journal of AI", "doi": "10.1/a", "filename": "a.pdf"}]


def test_new_report_follows_puc_structure_with_numbering_and_generated_references():
    from investigap.report import build_report_markdown
    md = build_report_markdown(_new_case(), PAPERS2)
    order = ["# IA para brechas", "## Resumen", "## Abstract", "## Índice", "## 1. Introducción", "### 1.1 Subtema",
             "#### 1.1.1 Detalle", "## 2. Panorama temático del corpus", "## 6. Vacíos de investigación y oportunidades",
             "## 7. Reflexiones finales", "## Referencias"]
    positions = [md.index(x) for x in order]
    assert positions == sorted(positions)
    # bibliografía por código, alfabética por apellido (Solis antes que Torres), con DOI y cursiva
    refs = md[md.index("## Referencias"):]
    assert refs.index("Solis, M.") < refs.index("Torres, A.")
    assert "https://doi.org/10.1/a" in refs
    # no se filtran artefactos de Departamento ni fichas heurístico/hermenéuticas
    assert "Departamento" not in md and "heurístico" not in md.lower()


def test_english_version_uses_translated_sections_and_english_front():
    from investigap.report import build_report_markdown
    md = build_report_markdown(_new_case(), PAPERS2, english=True)
    assert "# AI for gaps" in md and "## Abstract" in md and "## References" in md
    assert "Integrated paragraph" in md and "Párrafo integrado" not in md
    assert "## 1. Introduction" in md


def test_body_text_excludes_front_matter_and_references():
    from investigap.report import body_text
    body = body_text(_new_case(), PAPERS2)
    assert "Resumen." not in body and "Referencias" not in body and body.startswith("## Introducción")

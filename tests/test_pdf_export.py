from io import BytesIO
import pytest
from pypdf import PdfReader
from investigap.report import generate_pdf


CASE = {'id': 'EA-20261105-TEST', 'ctx': {'titulo': 'Tema de ejemplo'},
        'estado_arte': '## Síntesis\n**Evidencia** comparada.\n- Método de estudio.',
        'brechas': '## Brecha identificada\nOportunidad con respaldo documental.',
        'sources': [{'fuente': 'paper.pdf', 'fragmento': 'La investigación compara resultados.'}]}


def test_pdf_spanish_is_structured_readable():
    pdf = generate_pdf(CASE, [{'title': 'Paper A', 'authors': 'Ana', 'year': '2025'}])
    assert pdf[:5] == b'%PDF-'
    reader = PdfReader(BytesIO(pdf))
    body = '\n'.join((p.extract_text() or '') for p in reader.pages)
    for fragment in ('Estado del Arte', 'Síntesis', 'Vacíos de conocimiento', 'paper.pdf'):
        assert fragment in body


def test_english_pdf_requires_finished_translation():
    with pytest.raises(ValueError):
        generate_pdf(CASE, [], english=True)
    translated = {**CASE, 'translation_en': {'estado_arte': '## Review\nFindings',
                                             'brechas': '## Gap\nEvidence is limited.'}}
    pdf = generate_pdf(translated, [], english=True)
    body = PdfReader(BytesIO(pdf)).pages[0].extract_text()
    assert 'Review' in body and 'Gap' in body


def test_new_pdf_has_index_numbered_sections_and_references_in_both_languages():
    from test_report import _new_case, PAPERS2
    case = _new_case()
    es = '\n'.join((p.extract_text() or '') for p in PdfReader(BytesIO(generate_pdf(case, PAPERS2))).pages)
    for fragment in ('Índice', '1. Introducción', '1.1 Subtema', 'Referencias', 'Solis, M.'):
        assert fragment in es
    en = '\n'.join((p.extract_text() or '') for p in PdfReader(BytesIO(generate_pdf(case, PAPERS2, english=True))).pages)
    assert 'Index' in en and 'References' in en and 'Integrated paragraph' in en


def test_new_pdf_refuses_incomplete_report():
    from test_report import _new_case, PAPERS2
    incomplete = _new_case()
    incomplete['sections'].pop('vacios')
    with pytest.raises(ValueError):
        generate_pdf(incomplete, PAPERS2)

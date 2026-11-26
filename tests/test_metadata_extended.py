"""Comprobar detección local sin Google ni consultas bibliográficas externas."""
from io import BytesIO
from reportlab.pdfgen import canvas
from pypdf import PdfReader
from investigap.pdf_metadata import extract_pdf_metadata
from investigap.crossref import merge_verified


def _sample_page() -> bytes:
    output = BytesIO()
    page = canvas.Canvas(output)
    page.setFont('Helvetica', 9)
    page.drawString(52, 775, 'Journal of Applied Research')
    page.drawString(52, 756, 'ISSN: 1234-5678     eISSN: 8765-432X')
    page.setFont('Helvetica-Bold', 16)
    page.drawString(52, 705, 'Generative AI for Scientific Literature Reviews')
    page.setFont('Helvetica', 12)
    page.drawString(52, 675, 'Ana Torres, Daniel Paz, Maria Solis')
    page.setFont('Helvetica', 9)
    page.drawString(52, 655, 'Universidad de Lima')
    page.drawString(52, 636, 'Published online 10 September 2025')
    page.drawString(52, 618, 'DOI: 10.1234/ai.2025.001')
    page.drawString(52, 592, 'Abstract')
    page.showPage()
    page.save()
    return output.getvalue()


def test_extract_authors_year_journal_issn_eissn_from_cover():
    paper = extract_pdf_metadata(_sample_page(), 'paper.pdf')
    assert paper['title'] == 'Generative AI for Scientific Literature Reviews'
    assert paper['authors'] == 'Ana Torres; Daniel Paz; Maria Solis'
    assert paper['year'] == '2025'
    assert paper['journal'] == 'Journal of Applied Research'
    assert paper['issn'] == '1234-5678'
    assert paper['eissn'] == '8765-432X'
    assert paper['doi'] == '10.1234/ai.2025.001'
    assert paper['doi_verified'] is False


def test_crossref_supplies_empty_fields_but_respects_manual_corrections():
    original = {'title': 'PDF provisional', 'title_origin': 'Nombre de archivo (provisional)',
                'authors': 'Local', 'journal': '', 'doi': '10.1000/abc'}
    verified = {'title': 'Official Article Title', 'authors': 'Crossref Author',
                'journal': 'Official Journal', 'doi': '10.1000/abc', 'year': '2025'}
    merged = merge_verified(original, verified)
    assert merged['title'] == 'Official Article Title'
    assert merged['authors'] == 'Crossref Author'
    assert merged['journal'] == 'Official Journal'
    assert merged['doi_verified'] is True
    human = {**original, 'title_origin': 'Revisión manual', 'authors': 'Corrected Human'}
    merged_human = merge_verified(human, verified)
    assert merged_human['authors'] == 'Corrected Human'
    assert merged_human['journal'] == 'Official Journal'


def _multiline_title_page_with_split_authors() -> bytes:
    output = BytesIO()
    page = canvas.Canvas(output)
    page.setFont('Helvetica-Bold', 16)
    page.drawString(52, 730, 'Automated synthesis of scientific')
    page.drawString(52, 708, 'literature using generative language')
    page.drawString(52, 686, 'models and retrieval augmentation')
    page.setFont('Helvetica', 11)
    page.drawString(52, 650, 'Alice Smith 1')
    page.drawString(165, 650, ', Bob Jones 2')
    page.drawString(280, 650, 'and Carol Lee 3')
    page.setFont('Helvetica', 9)
    page.drawString(52, 630, 'Department of Computer Science, Example University')
    page.drawString(52, 610, 'Abstract')
    page.showPage()
    page.save()
    writer = PdfReader(BytesIO(output.getvalue()))
    from pypdf import PdfWriter
    final = PdfWriter()
    final.append_pages_from_reader(writer)
    final.add_metadata({'/Title': 'Automated synthesis of scientific literature using generative language models and retrieval augmentation',
                        '/Author': 'Alice Smith'})
    result = BytesIO()
    final.write(result)
    return result.getvalue()


def test_multiline_title_does_not_get_misread_as_authors_and_metadata_truncation_is_replaced():
    paper = extract_pdf_metadata(_multiline_title_page_with_split_authors(), 'multiline.pdf')
    assert paper['title'] == 'Automated synthesis of scientific literature using generative language models and retrieval augmentation'
    assert paper['authors'] == 'Alice Smith; Bob Jones; Carol Lee'

from io import BytesIO
import pytest
from pypdf import PdfWriter
from investigap.pdf_metadata import extract_pdf_metadata


def test_pdf_extracts_only_available_metadata():
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.add_metadata({"/Title": "Real PDF title", "/Author": "Academic author"})
    buf = BytesIO()
    writer.write(buf)
    pdf = extract_pdf_metadata(buf.getvalue(), "sample.pdf")
    assert pdf["title"] == "Real PDF title"
    assert pdf["authors"] == "Academic author"
    assert pdf["doi"] == ""
    assert "Revista" not in pdf and "cuartil" not in pdf
    assert pdf["pages"] == 1


def test_reject_invalid_pdf():
    with pytest.raises(ValueError, match="cabecera"):
        extract_pdf_metadata(b"no es PDF", "bad.pdf")

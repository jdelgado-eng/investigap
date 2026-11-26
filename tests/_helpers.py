"""Utilidades compartidas por las pruebas (aislan la base de datos en un directorio temporal)."""
from investigap import storage


def isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path)
    monkeypatch.setattr(storage, "PDF_DIR", tmp_path / "pdfs")
    monkeypatch.setattr(storage, "DB_PATH", tmp_path / "test.sqlite3")
    storage.PDF_DIR.mkdir(exist_ok=True)


PAPERS = [
    {"id": "p1", "sha256": "s1", "filename": "a.pdf", "title": "Retrieval for science", "authors": "Ana Torres; Daniel Paz",
     "year": "2025", "journal": "Journal of AI", "doi": "10.1/a"},
    {"id": "p2", "sha256": "s2", "filename": "b.pdf", "title": "Gap finding with LLMs", "authors": "Maria Solis",
     "year": "2024", "journal": "", "doi": ""},
]


def make_case(owner=None, paper_ids=("p1", "p2")):
    for p in PAPERS:
        storage.save_paper(p, b"%PDF-1.7\nmock")
    return storage.create_case({"titulo": "Revisión documental", "keywords": "IA, brechas", "area": "IA"}, list(paper_ids), owner=owner)

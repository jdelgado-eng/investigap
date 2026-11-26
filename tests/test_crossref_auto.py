from investigap.crossref import auto_enrich, title_similarity

PDF = {"doi": "10.1/x", "title": "Generative AI for Scientific Reviews", "authors": "Applied Sciences",
       "title_origin": "Portada PDF (provisional)", "year": ""}
REMOTE = lambda doi, timeout: {"title": "Generative AI for scientific reviews", "authors": "Ana Torres; Daniel Paz",
                               "year": "2025", "journal": "Applied Sciences", "issn": "1234-5678", "eissn": "", "doi": doi}


def test_crossref_fixes_authors_and_updates_auto_snapshot():
    out = auto_enrich(PDF, fetch=REMOTE)
    assert out["authors"] == "Ana Torres; Daniel Paz" and out["year"] == "2025" and out["doi_verified"]
    assert out["auto_extracted"]["authors"] == "Ana Torres; Daniel Paz"


def test_doi_of_a_cited_work_is_rejected_by_title_mismatch():
    wrong = lambda doi, timeout: {"title": "Soil carbon dynamics in tropical forests", "authors": "X Y", "year": "1999",
                                  "journal": "Soil", "issn": "", "eissn": "", "doi": doi}
    out = auto_enrich(PDF, fetch=wrong)
    assert out["doi_mismatch"] is True and out["authors"] == "Applied Sciences" and not out.get("doi_verified")


def test_offline_or_manual_review_keeps_local_data():
    def offline(doi, timeout): raise RuntimeError("sin red")
    assert auto_enrich(PDF, fetch=offline)["authors"] == "Applied Sciences"
    manual = {**PDF, "title_origin": "Revisión manual"}
    assert auto_enrich(manual, fetch=REMOTE)["authors"] == "Applied Sciences"
    assert title_similarity("a b c d e", "x y z") == 0

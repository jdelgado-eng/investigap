from investigap import citations as c

P = {"authors": "Ana María Torres; Daniel de la Paz; Maria Solis", "year": "2025", "title": "Generative AI", "journal": "Journal X", "doi": "10.1/ab"}


def test_in_text_and_reference_apa7():
    assert c.in_text(P) == "(Torres et al., 2025)"
    assert c.in_text({**P, "authors": "Ana Torres; Daniel Paz"}) == "(Torres & Paz, 2025)"
    assert c.in_text({**P, "authors": "Ana Torres"}) == "(Torres, 2025)"
    ref = c.reference(P)
    assert ref.startswith("Torres, A. M., de la Paz, D., & Solis, M. (2025). Generative AI.")
    assert "*Journal X*" in ref and ref.endswith("https://doi.org/10.1/ab")


def test_is_cited_uses_first_author_and_year():
    assert c.is_cited(P, "como señalan Torres et al. (2025)")
    assert not c.is_cited(P, "Torres (2019) indica")
    assert not c.is_cited(P, "no hay citas")


def test_references_are_alphabetical():
    refs = c.sorted_references([{"authors": "Zoe Zapata", "year": "2020", "title": "Z"},
                                {"authors": "Ana Abad", "year": "2021", "title": "A"}])
    assert refs[0].startswith("Abad") and refs[1].startswith("Zapata")

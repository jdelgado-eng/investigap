import pytest
from investigap import storage
from investigap.pipeline import run_case, ALL_KEYS, BODY_SECTIONS, clean_section, parse_front, is_complete
from _helpers import isolate, make_case

FRONT = "TITULO_EN: AI for gaps\nRESUMEN: Resumen en español.\nABSTRACT: English abstract.\nKEYWORDS_EN: AI, gaps"


class DummyGateway:
    model = "gemini-stub"
    model_used = "gemini-stub"

    def __init__(self, fail_section=None):
        self.docs, self.search_prompts, self.text_prompts = [], [], []
        self.fail_section = fail_section

    def create_store(self, name):
        return "fileSearchStores/teststore"

    def list_documents(self, store):
        return list(self.docs)

    def import_pdf(self, store, paper):
        self.docs.append({"name": "remote-" + paper["id"], "filename": paper["filename"], "state": "STATE_ACTIVE",
                          "metadata": {"paper_id": paper["id"]}})

    def wait_documents(self, store, paper_ids, timeout=180, progress=None):
        assert {d["metadata"]["paper_id"] for d in self.docs} == set(paper_ids)
        return list(self.docs)

    def generate(self, store, prompt, progress=None, model=None, timeout_s=None, thinking=True):
        self.search_prompts.append(prompt)
        if self.fail_section and f"«{self.fail_section}»" in prompt:
            raise RuntimeError("Fallo simulado en una sección")
        return "## Título que sobra\nTexto con (Torres & Paz, 2025).\n\n### Subtema\nMás texto.", [{"fuente": "a.pdf", "fragmento": "x"}]

    def generate_text(self, prompt, progress=None, model=None, temperature=0.2, timeout_s=None, thinking=True):
        self.text_prompts.append(prompt)
        return FRONT if "TITULO_EN" in prompt else "Texto de redacción final (Solis, 2024)."


@pytest.fixture
def case(tmp_path, monkeypatch):
    isolate(tmp_path, monkeypatch)
    return make_case()


def test_full_run_builds_every_section_with_small_calls(case):
    gateway = DummyGateway()
    done = run_case(case["id"], gateway)
    assert done["status"] == "completo" and is_complete(done)
    assert set(ALL_KEYS) <= set(done["sections"])
    assert done["front"]["title_en"] == "AI for gaps"
    # 1 matriz + 5 secciones con File Search; introducción, reflexiones y resumen sin File Search.
    assert len(gateway.search_prompts) == 1 + len(BODY_SECTIONS)
    assert len(gateway.text_prompts) == 3
    # las citas que se piden al modelo salen del inventario construido por código
    assert "Cita en texto: (Torres & Paz, 2025)" in gateway.search_prompts[0]
    # el modelo no controla los encabezados de primer nivel
    assert not any(line.startswith("## ") for line in done["sections"]["tematica"].splitlines())


def test_resume_repeats_only_the_failed_section(case):
    gateway = DummyGateway(fail_section="Vacíos de investigación y oportunidades")
    with pytest.raises(RuntimeError, match="Fallo simulado"):
        run_case(case["id"], gateway)
    partial = storage.get_case(case["id"])
    assert partial["status"] == "error recuperable"
    assert partial["matriz"] and partial["sections"].get("tematica") and not partial["sections"].get("vacios")
    assert not partial["front"] if "front" in partial else True
    calls_before = len(gateway.search_prompts)
    gateway.fail_section = None
    finished = run_case(case["id"], gateway)
    assert finished["status"] == "completo"
    assert len(gateway.search_prompts) - calls_before == 1       # solo la sección pendiente
    assert len(gateway.docs) == 2                                 # no se reindexa


def test_clean_section_demotes_headings_and_strips_preamble():
    out = clean_section("Claro, aquí tienes:\n# Título\n## Otro\ntexto\n#### Detalle")
    assert "# Título" not in out.replace("### Título", "")
    assert "### Título" in out and "### Otro" in out and "#### Detalle" in out
    assert not out.lower().startswith("claro")


def test_parse_front_requires_all_fields():
    assert parse_front(FRONT)["keywords_en"] == "AI, gaps"
    with pytest.raises(ValueError):
        parse_front("TITULO_EN: x\nRESUMEN: y")

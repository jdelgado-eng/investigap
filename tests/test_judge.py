import json
import pytest
from investigap import storage
from investigap.judge import extract_json, count_items, count_metadata, count_sources, audit_case
from investigap.metrics import model_metrics
from _helpers import isolate, make_case, PAPERS


def test_extract_json_tolerates_fences_and_noise():
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Aquí está: {"a": 2} fin') == {"a": 2}
    with pytest.raises(ValueError):
        extract_json("sin json")
    with pytest.raises(ValueError):
        extract_json("{roto")


def test_count_items_matches_formulas_and_overrides_wrong_attribution():
    data = {
        "afirmaciones": [{"texto": "a", "veredicto": "respaldada"}, {"texto": "b", "veredicto": "no_respaldada"},
                         {"texto": "c", "veredicto": "raro"}],           # veredicto inválido: se descarta
        "citas": [{"cita": "(Torres et al., 2025)", "indice_articulo": 1, "atribucion": "correcta"},
                  {"cita": "(Solis, 2024)", "indice_articulo": 2, "atribucion": "incorrecta"},
                  {"cita": "(Nadie, 2020)", "indice_articulo": None, "atribucion": "correcta"},   # inexistente
                  {"cita": "(Gómez, 2025)", "indice_articulo": 1, "atribucion": "correcta"}],      # apellido no coincide
        "inferencias": [{"texto": "x", "tipo": "brecha", "veredicto": "no_sustentada"},
                        {"texto": "y", "tipo": "conclusion", "veredicto": "sustentada"}],
    }
    counts, details = count_items(data, PAPERS)
    assert counts["afirmaciones_factuales_evaluadas"] == 2 and counts["alucinaciones_factuales"] == 1
    assert counts["citas_bibliograficas_evaluadas"] == 4 and counts["citas_incorrectas"] == 3
    assert counts["inferencias_evaluadas"] == 2 and counts["inferencias_no_sustentadas"] == 1
    assert details["brechas_evaluadas"] == 1 and details["brechas_no_sustentadas"] == 1
    m = model_metrics(counts)
    assert m["alucinacion_factual"] == 50.0 and m["grounding"] == 50.0
    assert m["alucinacion_bibliografica"] == 75.0 and m["alucinacion_razonamiento"] == 50.0


def test_count_metadata_excludes_absent_fields():
    data = {"articulos": [{"n": 1, "titulo": "correcto", "autores": "incorrecto", "año": "correcto",
                           "revista": "ausente", "DOI": "correcto", "ISSN/eISSN": "ausente"}]}
    counts, rows = count_metadata(data, PAPERS)
    assert counts == {"metadatos_correctos": 3, "metadatos_totales": 4}
    assert rows[0]["autores"] == "incorrecto"


def _complete_case(tmp_path, monkeypatch):
    isolate(tmp_path, monkeypatch)
    case = make_case(owner="a@b.com")
    sections = {k: "Texto (Torres & Paz, 2025)." for k in ("intro", "tematica", "enfoques", "comparacion",
                                                              "limitaciones", "vacios", "reflexiones")}
    sections["tematica"] += " Más (Solis, 2024)."
    return storage.patch_case(case["id"], sections=sections, front={"resumen": "r"}, status="completo", store="fileSearchStores/x")


def test_count_sources_is_deterministic(tmp_path, monkeypatch):
    case = _complete_case(tmp_path, monkeypatch)
    assert count_sources(case, PAPERS) == {"articulos_citados": 2, "articulos_subidos": 2}
    only_one = {**case, "sections": {k: "Solo (Torres & Paz, 2025)." for k in case["sections"]}}
    assert count_sources(only_one, PAPERS)["articulos_citados"] == 1


class JudgeGateway:
    def __init__(self, bad_first=False):
        self.calls, self.bad_first, self.models = [], bad_first, []

    def generate(self, store, prompt, progress=None, model=None, timeout_s=None, thinking=True):
        self.calls.append("search"); self.models.append(model)
        payload = {"afirmaciones": [{"texto": "a", "veredicto": "respaldada"}, {"texto": "b", "veredicto": "respaldada"}],
                   "citas": [{"cita": "(Torres et al., 2025)", "indice_articulo": 1, "atribucion": "correcta"}],
                   "inferencias": [{"texto": "g", "tipo": "brecha", "veredicto": "sustentada"}]}
        if self.bad_first and self.calls.count("search") == 1:
            return "no es json", []
        return json.dumps(payload), []

    def generate_text(self, prompt, progress=None, model=None, temperature=0.2, timeout_s=None, thinking=True):
        self.calls.append("text"); self.models.append(model)
        if "METADATOS EXTRAÍDOS" in prompt:
            return json.dumps({"articulos": [{"n": 1, "titulo": "correcto", "autores": "correcto"},
                                              {"n": 2, "titulo": "correcto", "autores": "incorrecto"}]})
        return "{}"


def test_audit_case_saves_review_with_counts_and_details(tmp_path, monkeypatch):
    case = _complete_case(tmp_path, monkeypatch)
    result = audit_case(case["id"], JudgeGateway())
    assert result["counts"]["afirmaciones_factuales_evaluadas"] == 2
    assert result["metrics"]["alucinacion_factual"] == 0.0 and result["metrics"]["grounding"] == 100.0
    assert result["metrics"]["precision_metadatos"] == 75.0           # 3 de 4 campos presentes
    assert result["metrics"]["cobertura_fuentes"] == 100.0
    saved = storage.list_reviews(case["id"], "llm_judge")
    assert len(saved) == 1 and saved[0]["details"]["modelo_juez"]


def test_audit_repairs_invalid_json_once_and_uses_judge_model(tmp_path, monkeypatch):
    from investigap.config import JUDGE_MODEL
    case = _complete_case(tmp_path, monkeypatch)
    gateway = JudgeGateway(bad_first=True)
    audit_case(case["id"], gateway)
    assert JUDGE_MODEL in gateway.models and set(gateway.models) == {JUDGE_MODEL}


def test_audit_requires_complete_report(tmp_path, monkeypatch):
    isolate(tmp_path, monkeypatch)
    case = make_case()
    with pytest.raises(ValueError, match="completo"):
        audit_case(case["id"], JudgeGateway())

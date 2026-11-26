import pytest
from investigap.metrics import percentage, model_metrics


def test_no_data_not_zero():
    assert percentage(0, 0) is None
    assert all(v is None for v in model_metrics({}).values())


def test_technical_formulas_match_informe():
    result = model_metrics({
        "metadatos_correctos": 27, "metadatos_totales": 30,
        "articulos_citados": 4, "articulos_subidos": 5,
        "alucinaciones_factuales": 1, "afirmaciones_factuales_evaluadas": 20,
        "citas_incorrectas": 2, "citas_bibliograficas_evaluadas": 10,
        "inferencias_no_sustentadas": 3, "inferencias_evaluadas": 20,
    })
    assert result["precision_metadatos"] == 90.0          # PEM
    assert result["cobertura_fuentes"] == 80.0            # TCF
    assert result["alucinacion_factual"] == 5.0           # TAF
    assert result["grounding"] == 95.0                    # FC = 100 − TAF
    assert result["alucinacion_bibliografica"] == 20.0    # TAB
    assert result["alucinacion_razonamiento"] == 15.0     # TAR
    assert result["alucinacion_global"] == 13.33          # (5+20+15)/3
    assert "precision_citas" not in result and "f1_citas" not in result


def test_grounding_is_inverse_of_taf_and_pending_without_data():
    assert model_metrics({"alucinaciones_factuales": 0, "afirmaciones_factuales_evaluadas": 10})["grounding"] == 100.0
    assert model_metrics({"metadatos_totales": 0})["grounding"] is None


def test_invalid_counts_rejected():
    with pytest.raises(ValueError):
        percentage(3, 2)
    with pytest.raises(ValueError):
        percentage(-1, 5)

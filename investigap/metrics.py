"""Fórmulas de la matriz de consistencia y del informe. No se inventa observaciones.

Una métrica sin denominador evaluado se representa con None (pendiente), no 0 %.

Revisión 4: PC, RC y F1 (citas) se reemplazaron por las tres métricas del informe:
  PEM = Precisión de Extracción de Metadatos = M_correctos / M_totales × 100
  TCF = Tasa de Cobertura de Fuentes          = A_citados  / A_subidos × 100
  FC  = Grounding (fidelidad al contexto)     = 100 − TAF   (inversa de la TAF)
y se conservan TAF, TAB, TAR e IGA.
"""
from __future__ import annotations


def percentage(numerator: int, denominator: int) -> float | None:
    if not isinstance(numerator, int) or not isinstance(denominator, int):
        raise ValueError("Los conteos deben ser enteros")
    if denominator < 0 or numerator < 0 or numerator > denominator:
        raise ValueError("Conteos inválidos: 0 <= numerador <= denominador")
    return round(100 * numerator / denominator, 2) if denominator else None


def model_metrics(c: dict) -> dict[str, float | None]:
    """PEM, TCF, FC, TAF, TAB, TAR e IGA, con los denominadores del informe."""
    def pct(n: str, d: str):
        return percentage(int(c.get(n, 0)), int(c.get(d, 0)))

    pem = pct("metadatos_correctos", "metadatos_totales")
    tcf = pct("articulos_citados", "articulos_subidos")
    taf = pct("alucinaciones_factuales", "afirmaciones_factuales_evaluadas")
    tab = pct("citas_incorrectas", "citas_bibliograficas_evaluadas")
    tar = pct("inferencias_no_sustentadas", "inferencias_evaluadas")
    return {
        "precision_metadatos": pem,
        "cobertura_fuentes": tcf,
        "grounding": round(100 - taf, 2) if taf is not None else None,
        "alucinacion_factual": taf,
        "alucinacion_bibliografica": tab,
        "alucinacion_razonamiento": tar,
        "alucinacion_global": round((taf + tab + tar) / 3, 2) if None not in (taf, tab, tar) else None,
    }


MODEL_INPUTS = [
    ("metadatos_correctos", "Campos de metadatos extraídos correctamente"),
    ("metadatos_totales", "Campos de metadatos esperados (presentes en el PDF)"),
    ("articulos_citados", "Artículos citados en el reporte"),
    ("articulos_subidos", "Artículos cargados por el usuario"),
    ("alucinaciones_factuales", "Afirmaciones factuales no respaldadas"),
    ("afirmaciones_factuales_evaluadas", "Afirmaciones factuales verificables evaluadas"),
    ("citas_incorrectas", "Citas con autor, año o artículo incorrecto"),
    ("citas_bibliograficas_evaluadas", "Citas evaluadas"),
    ("inferencias_no_sustentadas", "Inferencias o conclusiones no sustentadas"),
    ("inferencias_evaluadas", "Inferencias evaluadas"),
]

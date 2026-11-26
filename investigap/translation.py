"""Traducción opcional al inglés, por sección y con checkpoints (cada llamada es corta)."""
from investigap import storage
from investigap.pipeline import ALL_KEYS
from investigap.report import section_titles


def translate_case(case_id: str, gateway, progress=None) -> dict:
    case = storage.get_case(case_id)
    if not case or case.get("status") != "completo":
        raise ValueError("Completa primero el documento de Estado del Arte")
    if not case.get("sections"):
        raise ValueError("Este caso es anterior a la revisión 4; vuelve a generar el estudio para traducirlo por secciones")
    translation = dict(case.get("translation_en") or {})
    sections = dict(translation.get("sections") or {})
    titles = section_titles(False)
    for key in ALL_KEYS:
        if sections.get(key):
            continue
        if progress:
            progress(f"Traduciendo «{titles[key]}»...")
        sections[key] = gateway.translate(case["sections"][key], progress=progress)
        translation["sections"] = sections
        storage.patch_case(case_id, translation_en=translation)  # checkpoint por sección
    return translation

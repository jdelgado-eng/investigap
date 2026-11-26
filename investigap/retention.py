"""Retención temporal: los PDF y su índice remoto viven un tiempo limitado.

Se borran: el PDF local, el registro del artículo y el File Search Store del caso.
Se conservan: el reporte generado, sus métricas y la auditoría (no contienen los PDF).
"""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from pathlib import Path
from investigap import storage
from investigap.config import RETENTION_HOURS


def _parse(value: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if value else None
    except ValueError:
        return None


def _age_hours(paper_or_case: dict, fallback_path: str | None = None) -> float | None:
    stamp = _parse(paper_or_case.get("uploaded_at") or paper_or_case.get("created_at"))
    if stamp is None and fallback_path and Path(fallback_path).is_file():
        stamp = datetime.fromtimestamp(Path(fallback_path).stat().st_mtime, tz=timezone.utc)
    if stamp is None:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - stamp) / timedelta(hours=1)


def purge_case_store(case: dict, gateway) -> bool:
    """Borra el índice remoto de un caso. Devuelve True si quedó sin store."""
    store = case.get("store")
    if not store:
        return True
    if gateway is None:
        return False
    try:
        gateway.delete_store(store)
    except Exception as exc:
        # Si el store ya no existe, no hay nada que conservar; otros errores se reintentan luego.
        if "not found" not in str(exc).lower() and "404" not in str(exc):
            return False
    storage.patch_case(case["id"], store=None, documents=[], indexed_ids=[], purged=True)
    return True


def purge_expired(gateway=None, hours: float = RETENTION_HOURS) -> dict:
    """Elimina material vencido. Idempotente; seguro de llamar al iniciar la app."""
    removed = {"pdfs": 0, "stores": 0}
    from investigap.jobs import is_running
    for case in storage.list_cases():
        age = _age_hours(case)
        # Los datos anteriores a la revisión 4 (sin propietario) no se borran automáticamente.
        if not case.get("owner") or age is None or age < hours or case.get("status") == "en curso" or is_running(case["id"]):
            continue
        if case.get("store") and purge_case_store(case, gateway):
            removed["stores"] += 1
    in_use = {pid for c in storage.list_cases() if c.get("status") == "en curso" for pid in c.get("paper_ids", [])}
    for paper in storage.list_papers():
        age = _age_hours(paper, paper.get("path"))
        if paper.get("owner") and age is not None and age >= hours and paper["id"] not in in_use:
            storage.delete_paper(paper["id"])
            removed["pdfs"] += 1
    return removed


def delete_user_data(owner: str, gateway=None) -> dict:
    """«Borrar mis documentos ahora»: PDF locales y stores remotos del usuario."""
    removed = {"pdfs": 0, "stores": 0}
    from investigap.jobs import is_running
    for case in storage.list_cases(owner):
        if case.get("owner") != owner or is_running(case["id"]):
            continue
        if case.get("store") and purge_case_store(case, gateway):
            removed["stores"] += 1
    for paper in storage.list_papers(owner):
        if paper.get("owner") == owner:
            storage.delete_paper(paper["id"])
            removed["pdfs"] += 1
    return removed

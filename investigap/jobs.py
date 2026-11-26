"""Ejecución en segundo plano del análisis y de la auditoría.

Por qué existe: en Streamlit, cualquier clic del usuario (cambiar de módulo, abrir un
desplegable) re-ejecuta el script y CORTA lo que estuviera corriendo dentro del manejador
del botón. Con procesos de varios minutos eso parecía «cuelgues» y dejaba llamadas a
medias. Aquí el trabajo corre en un hilo del servidor, escribe su avance en la base de
datos y la interfaz solo lo consulta.

Los hilos no usan `st.*`: solo SQLite (`storage`) y el cliente de Gemini.
"""
from __future__ import annotations
import threading
from investigap import storage
from investigap.pipeline import run_case
from investigap.judge import audit_case

_lock = threading.Lock()
_running: dict[str, threading.Thread] = {}


def is_running(case_id: str) -> bool:
    with _lock:
        thread = _running.get(case_id)
        return bool(thread and thread.is_alive())


def is_interrupted(case: dict) -> bool:
    """Estado «en curso» sin hilo vivo: el servidor se reinició o el hilo murió."""
    return case.get("status") == "en curso" and not is_running(case["id"])


def start(case_id: str, gateway, *, audit: bool = True) -> bool:
    """Lanza (o reanuda) el caso. Devuelve False si ya había un trabajo activo."""
    with _lock:
        existing = _running.get(case_id)
        if existing and existing.is_alive():
            return False

        def target():
            try:
                case = storage.get_case(case_id)
                if case and case.get("status") != "completo":
                    storage.patch_case(case_id, status="en curso", error="")
                    run_case(case_id, gateway)
                if audit:
                    try:
                        audit_case(case_id, gateway)
                        storage.patch_case(case_id, audit_error="")
                    except Exception as exc:  # la auditoría nunca invalida el reporte
                        storage.patch_case(case_id, audit_error=f"{type(exc).__name__}: {str(exc)[:220]}")
                        storage.append_log(case_id, "La auditoría automática falló; se puede reintentar en el Dashboard")
            except Exception as exc:
                # run_case ya guardó el error recuperable; esto cubre fallos fuera de él.
                try:
                    storage.patch_case(case_id, status="error recuperable",
                                       error=f"{type(exc).__name__}: {str(exc)[:250]}")
                except Exception:
                    pass
            finally:
                with _lock:
                    _running.pop(case_id, None)

        thread = threading.Thread(target=target, name=f"investigap-{case_id}", daemon=True)
        _running[case_id] = thread
        thread.start()
        return True


def start_audit(case_id: str, gateway) -> bool:
    """Solo la auditoría (botón del Dashboard)."""
    with _lock:
        existing = _running.get(case_id)
        if existing and existing.is_alive():
            return False

        def target():
            try:
                audit_case(case_id, gateway)
                storage.patch_case(case_id, audit_error="")
            except Exception as exc:
                storage.patch_case(case_id, audit_error=f"{type(exc).__name__}: {str(exc)[:220]}")
            finally:
                with _lock:
                    _running.pop(case_id, None)

        thread = threading.Thread(target=target, name=f"investigap-audit-{case_id}", daemon=True)
        _running[case_id] = thread
        thread.start()
        return True

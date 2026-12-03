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
import time
from investigap import storage
from investigap.config import JOB_BUDGET_S, PARALLEL_SECTIONS, ATTEMPT_TIMEOUT_S
from investigap.file_search import GatewayError, is_retryable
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


# (concurrencia, modo compacto, límite por intento en s): cada ronda es más conservadora y más paciente.
ROUNDS = [(PARALLEL_SECTIONS, False, ATTEMPT_TIMEOUT_S), (2, True, ATTEMPT_TIMEOUT_S * 1.7), (1, True, ATTEMPT_TIMEOUT_S * 2.7)]


def _recoverable(exc: Exception) -> bool:
    """Fallos de red/saturación que merecen otra ronda; los errores de datos no."""
    return isinstance(exc, (GatewayError, TimeoutError)) or is_retryable(exc)


def execute(case_id: str, gateway, *, audit: bool = True, sleep=time.sleep, budget_s: float = JOB_BUDGET_S,
            rounds=None) -> None:
    """Análisis con reanudación automática y auditoría con un reintento.

    Si una ronda termina con tiempo agotado o saturación, el trabajo espera y vuelve a ejecutar
    `run_case`, que ya conserva lo hecho y solo repite las secciones pendientes, con menos
    concurrencia y textos más cortos. El usuario no tiene que pulsar «Reanudar».
    """
    rounds = rounds or ROUNDS
    started = time.monotonic()
    case = storage.get_case(case_id)
    if case and case.get("status") != "completo":
        for number, (workers, compact, timeout) in enumerate(rounds, 1):
            storage.patch_case(case_id, status="en curso", error="")
            try:
                if number > 1:
                    storage.append_log(case_id, f"Ronda {number}/{len(rounds)}: concurrencia {workers}"
                                                f"{', textos más compactos' if compact else ''}, límite {timeout:.0f}s por intento")
                if hasattr(gateway, "attempt_timeout_s"):
                    gateway.attempt_timeout_s = timeout
                run_case(case_id, gateway, workers=workers, compact=compact)
                break
            except Exception as exc:
                last = number == len(rounds)
                out_of_time = time.monotonic() - started > budget_s
                if not _recoverable(exc) or last or out_of_time:
                    raise
                wait = 15 * number
                storage.append_log(case_id, f"Ronda {number} incompleta ({type(exc).__name__}); se conserva lo avanzado y "
                                            f"se reintenta solo lo pendiente en {wait}s")
                sleep(wait)
    if audit:
        for attempt in (1, 2):
            try:
                audit_case(case_id, gateway)
                storage.patch_case(case_id, audit_error="")
                break
            except Exception as exc:  # la auditoría nunca invalida el reporte
                storage.patch_case(case_id, audit_error=f"{type(exc).__name__}: {str(exc)[:220]}")
                if attempt == 1 and _recoverable(exc):
                    storage.append_log(case_id, "La auditoría no respondió; reintentando una vez")
                    sleep(20)
                    continue
                storage.append_log(case_id, "La auditoría automática falló; se puede reintentar en el Dashboard")
                break


def start(case_id: str, gateway, *, audit: bool = True) -> bool:
    """Lanza (o reanuda) el caso. Devuelve False si ya había un trabajo activo."""
    with _lock:
        existing = _running.get(case_id)
        if existing and existing.is_alive():
            return False

        def target():
            try:
                execute(case_id, gateway, audit=audit)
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

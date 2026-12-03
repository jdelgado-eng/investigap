"""Configuración y rutas. La lógica de negocio no importa Streamlit.

Todo valor puede sobrescribirse con una variable de entorno (o desde
.streamlit/secrets.toml para las credenciales), sin tocar el código.
"""
from pathlib import Path
import os


def _setting(name: str, default: str | None = None) -> str | None:
    """Variable de entorno o, si no existe, clave de .streamlit/secrets.toml (así basta ese archivo)."""
    value = os.environ.get(name)
    if value is None:
        try:
            import streamlit as st
            value = st.secrets.get(name)
        except Exception:
            value = None
    return default if value is None else str(value)


def _env_list(name: str, default: list[str]) -> list[str]:
    raw = _setting(name)
    if raw is None:
        return list(default)
    return [item.strip() for item in raw.split(",") if item.strip()]


ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("INVESTIGAP_DATA_DIR", str(ROOT / "data")))
PDF_DIR = DATA_DIR / "pdfs"
DB_PATH = DATA_DIR / "investigap.sqlite3"

# ── Modelos ──────────────────────────────────────────────────────────────────
# MODEL_DEFAULT redacta el Estado del Arte. JUDGE_MODEL audita el resultado: usar un
# modelo distinto reduce el sesgo de autoevaluación del patrón LLM-as-a-Judge.
# Google retira modelos con el tiempo («no longer available to new users»): los nombres de
# abajo pueden quedar obsoletos. Todos se pueden cambiar sin tocar el código, en
# .streamlit/secrets.toml (por ejemplo, INVESTIGAP_JUDGE_MODEL = "gemini-3.8-flash") o como variable
# de entorno. `python diagnostico_gemini.py` muestra qué modelos responden con TU clave.
# Si un modelo no existe o no está disponible, la pasarela pasa sola al siguiente.
MODEL_DEFAULT = _setting("INVESTIGAP_MODEL", "gemini-3.5-flash")
MODEL_FALLBACKS = _env_list("INVESTIGAP_MODEL_FALLBACKS", ["gemini-3.8-flash"])
JUDGE_MODEL = _setting("INVESTIGAP_JUDGE_MODEL", "gemini-3.8-flash")

# ── Resiliencia ante 429/500/503/504 ─────────────────────────────────────────
GEMINI_MAX_RETRIES = int(_setting("INVESTIGAP_MAX_RETRIES", "2"))   # por modelo
GEMINI_BACKOFF_BASE = 3.0        # segundos; espera = base * 2**intento (+ jitter)
GEMINI_TIMEOUT_MS = int(_setting("INVESTIGAP_TIMEOUT_MS", "180000"))  # por llamada
# Tope de tiempo total por operación (reintentos + respaldos). Evita esperas de 5+ minutos.
GEMINI_CALL_DEADLINE_S = float(_setting("INVESTIGAP_CALL_DEADLINE_S", "420"))
# Límite PROPIO de tiempo por intento (el timeout del SDK no es fiable: en una prueba real una sola
# llamada tardó 6 min 18 s con un timeout configurado de 3 min). Cada ronda de reintento sube el límite.
ATTEMPT_TIMEOUT_S = float(_setting("INVESTIGAP_ATTEMPT_TIMEOUT_S", "90"))
JUDGE_TIMEOUT_S = float(_setting("INVESTIGAP_JUDGE_TIMEOUT_S", "240"))
# Nivel de «razonamiento» de los modelos Gemini 3 al REDACTAR (low = respuestas bastante más rápidas).
# Vacío = no se envía. Si el modelo no lo admite, la pasarela lo desactiva sola y reintenta sin él.
THINKING_LEVEL = (_setting("INVESTIGAP_THINKING_LEVEL", "low") or "").strip() or None
# Sesión que sobrevive a recargar la página (horas sin actividad).
SESSION_TTL_HOURS = float(_setting("INVESTIGAP_SESSION_HOURS", "12"))
# Rondas automáticas: si una sección agota el tiempo, el propio trabajo repite SOLO lo pendiente con
# menos concurrencia y textos más cortos (ver jobs.py). Tope total de tiempo por caso:
JOB_BUDGET_S = float(_setting("INVESTIGAP_JOB_BUDGET_S", "1200"))
PARALLEL_SECTIONS = int(_setting("INVESTIGAP_PARALLEL_SECTIONS", "3"))

# ── Corpus ───────────────────────────────────────────────────────────────────
# 5 es la unidad experimental de la matriz de consistencia. Para el ensayo de robustez con
# 10 artículos (informe, sección 3.6) basta con definir INVESTIGAP_MAX_PAPERS=10.
MAX_PAPERS_CASE = int(_setting("INVESTIGAP_MAX_PAPERS", "5"))
MAX_PDF_BYTES = 40 * 1024 * 1024

# ── Almacenamiento temporal por usuario ──────────────────────────────────────
# Pasado este plazo se borran los PDF locales y el File Search Store remoto del caso.
# Se conservan el informe generado, sus métricas y la auditoría.
RETENTION_HOURS = float(_setting("INVESTIGAP_RETENTION_HOURS", "72"))

# ── Verificación de correo ───────────────────────────────────────────────────
SIGNUP_CODE_TTL_MIN = 10
SIGNUP_CODE_MAX_ATTEMPTS = 5
SIGNUP_RESEND_COOLDOWN_S = 60
SIGNUP_MAX_CODES_PER_HOUR = 5
# Solo para desarrollo local SIN servidor SMTP: muestra el código en pantalla.
# Nunca activar en un despliegue público (cualquiera podría registrar correos ajenos).
DEV_SHOW_CODE = (_setting("INVESTIGAP_DEV_SHOW_CODE", "") or "").strip() == "1"

GITHUB_REPOSITORY_URL = os.environ.get("GITHUB_REPOSITORY_URL", "https://github.com/jdelgado-eng/investigap")

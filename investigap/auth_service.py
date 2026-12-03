"""Autenticación para el prototipo académico, sin roles ni credenciales por defecto.

PBKDF2-HMAC-SHA256 con sal aleatoria. El alta exige verificar el correo: se envía un
código de 6 dígitos (válido 10 min, 5 intentos, reenvío limitado) y la cuenta solo se
crea cuando el código vuelto a digitar coincide. Así no se pueden registrar direcciones
inexistentes ni ajenas. La recuperación de contraseña usa el mismo mecanismo de código.
"""
from __future__ import annotations
import hashlib
import hmac
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from investigap.config import (ROOT, SESSION_TTL_HOURS, SIGNUP_CODE_TTL_MIN, SIGNUP_CODE_MAX_ATTEMPTS,
                               SIGNUP_RESEND_COOLDOWN_S, SIGNUP_MAX_CODES_PER_HOUR, DEV_SHOW_CODE)
from investigap import mailer
from investigap.storage import db

ITERATIONS = 310_000


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${key.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        _, count, salt, key = encoded.split("$")
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(count))
        return hmac.compare_digest(actual, bytes.fromhex(key))
    except (ValueError, TypeError, AttributeError):
        return False


def _legacy_user(email: str):
    """Migración al iniciar sesión desde users_db.json de la versión original."""
    legacy_path = ROOT / "users_db.json"
    if not legacy_path.exists():
        return None
    try:
        user = json.loads(legacy_path.read_text(encoding="utf-8")).get(email)
        return user if isinstance(user, dict) else None
    except (ValueError, OSError):
        return None


def login(email: str, password: str) -> str | None:
    email = email.strip().lower()
    with db() as conn:
        account = conn.execute("SELECT name,password_hash FROM users WHERE email=?", (email,)).fetchone()
        if account:
            return account["name"] if verify_password(password, account["password_hash"]) else None
    legacy = _legacy_user(email)
    if legacy and hmac.compare_digest(hashlib.sha256(password.encode()).hexdigest(), legacy.get("password_hash", "")):
        # Actualizar al algoritmo con sal en el primer inicio de sesión exitoso.
        encoded = hash_password(password)
        with db() as conn:
            conn.execute("INSERT OR IGNORE INTO users VALUES (?,?,?)",
                         (email, str(legacy.get("name", "Investigador")), encoded))
        return str(legacy.get("name", "Investigador"))
    return None


EMAIL_RE = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]{2,}")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _code_hash(email: str, code: str) -> str:
    # El código es corto: se almacena con HMAC ligado al correo (no se guarda en claro).
    return hmac.new(email.encode(), code.encode(), hashlib.sha256).hexdigest()


def _validate_new_account(name: str, email: str, password: str) -> str:
    email = email.strip().lower()
    if len(name.strip()) < 3:
        raise ValueError("Introduce un nombre de al menos 3 caracteres")
    if not EMAIL_RE.fullmatch(email):
        raise ValueError("El correo electrónico no es válido")
    if len(password) < 10:
        raise ValueError("Utiliza una contraseña de al menos 10 caracteres")
    if _legacy_user(email):
        raise ValueError("El correo ya existe en la base anterior. Inicia sesión para migrarlo")
    with db() as conn:
        if conn.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            raise ValueError("El correo electrónico ya está registrado")
    return email


def start_registration(name: str, email: str, password: str, *, send=None) -> str | None:
    """Paso 1: valida los datos y envía el código. No crea la cuenta todavía.

    Devuelve el código SOLO si INVESTIGAP_DEV_SHOW_CODE=1 y no hay SMTP (desarrollo local);
    en cualquier otro caso devuelve None. `send` permite inyectar un envío falso en pruebas.
    """
    email = _validate_new_account(name, email, password)
    sender = send or mailer.send_mail
    if send is None and not mailer.smtp_configured() and not DEV_SHOW_CODE:
        raise ValueError("El registro está deshabilitado: el servidor aún no tiene correo configurado "
                         "(SMTP). Contacta al administrador de InvestiGAP.")
    now = _now()
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT last_sent, sent_log FROM signups WHERE email=?", (email,)).fetchone()
        sent_log = json.loads(row["sent_log"]) if row else []
        recent = [t for t in sent_log if now - datetime.fromisoformat(t) < timedelta(hours=1)]
        if row and (now - datetime.fromisoformat(row["last_sent"])).total_seconds() < SIGNUP_RESEND_COOLDOWN_S:
            wait = int(SIGNUP_RESEND_COOLDOWN_S - (now - datetime.fromisoformat(row["last_sent"])).total_seconds()) + 1
            raise ValueError(f"Espera {wait} s antes de pedir otro código")
        if len(recent) >= SIGNUP_MAX_CODES_PER_HOUR:
            raise ValueError("Se alcanzó el límite de códigos por hora para este correo. Inténtalo más tarde")
        code = f"{secrets.randbelow(10**6):06d}"
        conn.execute(
            "INSERT OR REPLACE INTO signups (email,name,password_hash,code_hash,expires_at,attempts,last_sent,sent_log) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (email, name.strip(), hash_password(password), _code_hash(email, code),
             (now + timedelta(minutes=SIGNUP_CODE_TTL_MIN)).isoformat(), 0, now.isoformat(),
             json.dumps(recent + [now.isoformat()])))
    if send is None and not mailer.smtp_configured():
        return code  # modo desarrollo explícito
    try:
        sender(email, "Tu código de verificación de InvestiGAP",
               f"Hola {name.strip()},\n\nTu código de verificación es: {code}\n\n"
               f"Vence en {SIGNUP_CODE_TTL_MIN} minutos. Si no creaste una cuenta en InvestiGAP, ignora este mensaje.\n")
    except Exception:
        with db() as conn:  # no dejar un alta pendiente que el usuario nunca recibió
            conn.execute("DELETE FROM signups WHERE email=?", (email,))
        raise
    return None


def confirm_registration(email: str, code: str) -> str:
    """Paso 2: crea la cuenta si el código es correcto, vigente y no agotó los intentos."""
    email = email.strip().lower()
    code = re.sub(r"\D", "", code or "")
    error, name = None, ""
    # Los errores se lanzan DESPUÉS de cerrar la transacción: si se lanzaran dentro, el
    # rollback desharía el conteo de intentos y el borrado de códigos vencidos.
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM signups WHERE email=?", (email,)).fetchone()
        if not row:
            error = "No hay un registro pendiente para este correo. Solicita un código nuevo"
        elif _now() > datetime.fromisoformat(row["expires_at"]):
            conn.execute("DELETE FROM signups WHERE email=?", (email,))
            error = "El código venció. Solicita uno nuevo"
        elif row["attempts"] >= SIGNUP_CODE_MAX_ATTEMPTS:
            conn.execute("DELETE FROM signups WHERE email=?", (email,))
            error = "Demasiados intentos. Solicita un código nuevo"
        elif len(code) != 6 or not hmac.compare_digest(_code_hash(email, code), row["code_hash"]):
            conn.execute("UPDATE signups SET attempts=attempts+1 WHERE email=?", (email,))
            left = SIGNUP_CODE_MAX_ATTEMPTS - row["attempts"] - 1
            error = f"Código incorrecto. Intentos restantes: {max(left, 0)}"
        else:
            conn.execute("INSERT OR IGNORE INTO users VALUES (?,?,?)", (email, row["name"], row["password_hash"]))
            conn.execute("DELETE FROM signups WHERE email=?", (email,))
            name = row["name"]
    if error:
        raise ValueError(error)
    return name


# ── Recuperación de contraseña ───────────────────────────────────────────────
GENERIC_RESET_MESSAGE = "Si el correo está registrado, enviamos un código de recuperación. Revisa también el spam."


def _account_exists(email: str) -> bool:
    with db() as conn:
        if conn.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            return True
    return _legacy_user(email) is not None


def start_password_reset(email: str, *, send=None) -> str | None:
    """Envía un código si la cuenta existe. La respuesta es la misma exista o no (no revela qué correos
    están registrados). Devuelve el código solo en modo desarrollo sin SMTP."""
    email = email.strip().lower()
    if not EMAIL_RE.fullmatch(email):
        raise ValueError("El correo electrónico no es válido")
    sender = send or mailer.send_mail
    if send is None and not mailer.smtp_configured() and not DEV_SHOW_CODE:
        raise ValueError("La recuperación de contraseña no está disponible: el servidor aún no tiene correo configurado.")
    now = _now()
    exists = _account_exists(email)
    code = f"{secrets.randbelow(10**6):06d}"
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT last_sent, sent_log FROM password_resets WHERE email=?", (email,)).fetchone()
        sent_log = json.loads(row["sent_log"]) if row else []
        recent = [t for t in sent_log if now - datetime.fromisoformat(t) < timedelta(hours=1)]
        if row and (now - datetime.fromisoformat(row["last_sent"])).total_seconds() < SIGNUP_RESEND_COOLDOWN_S:
            wait = int(SIGNUP_RESEND_COOLDOWN_S - (now - datetime.fromisoformat(row["last_sent"])).total_seconds()) + 1
            raise ValueError(f"Espera {wait} s antes de pedir otro código")
        if len(recent) >= SIGNUP_MAX_CODES_PER_HOUR:
            raise ValueError("Se alcanzó el límite de códigos por hora. Inténtalo más tarde")
        if exists:
            conn.execute(
                "INSERT OR REPLACE INTO password_resets (email,code_hash,expires_at,attempts,last_sent,sent_log) VALUES (?,?,?,?,?,?)",
                (email, _code_hash(email, code), (now + timedelta(minutes=SIGNUP_CODE_TTL_MIN)).isoformat(), 0,
                 now.isoformat(), json.dumps(recent + [now.isoformat()])))
    if not exists:
        return None
    if send is None and not mailer.smtp_configured():
        return code  # modo desarrollo explícito
    try:
        sender(email, "Recupera tu contraseña de InvestiGAP",
               f"Hola,\n\nTu código para restablecer la contraseña es: {code}\n\n"
               f"Vence en {SIGNUP_CODE_TTL_MIN} minutos. Si no lo solicitaste, ignora este mensaje: tu contraseña sigue igual.\n")
    except Exception:
        with db() as conn:
            conn.execute("DELETE FROM password_resets WHERE email=?", (email,))
        raise
    return None


def confirm_password_reset(email: str, code: str, new_password: str) -> None:
    """Cambia la contraseña si el código es correcto, vigente y no agotó los intentos."""
    email = email.strip().lower()
    code = re.sub(r"\D", "", code or "")
    if len(new_password) < 10:
        raise ValueError("Utiliza una contraseña de al menos 10 caracteres")
    error = None
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM password_resets WHERE email=?", (email,)).fetchone()
        if not row:
            error = "No hay una solicitud pendiente para este correo. Pide un código nuevo"
        elif _now() > datetime.fromisoformat(row["expires_at"]):
            conn.execute("DELETE FROM password_resets WHERE email=?", (email,))
            error = "El código venció. Pide uno nuevo"
        elif row["attempts"] >= SIGNUP_CODE_MAX_ATTEMPTS:
            conn.execute("DELETE FROM password_resets WHERE email=?", (email,))
            error = "Demasiados intentos. Pide un código nuevo"
        elif len(code) != 6 or not hmac.compare_digest(_code_hash(email, code), row["code_hash"]):
            conn.execute("UPDATE password_resets SET attempts=attempts+1 WHERE email=?", (email,))
            error = f"Código incorrecto. Intentos restantes: {max(SIGNUP_CODE_MAX_ATTEMPTS - row['attempts'] - 1, 0)}"
        else:
            encoded = hash_password(new_password)
            existing = conn.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone()
            if existing:
                conn.execute("UPDATE users SET password_hash=? WHERE email=?", (encoded, email))
            else:  # cuenta de la base anterior (users_db.json): se migra con la nueva contraseña
                legacy = _legacy_user(email) or {}
                conn.execute("INSERT INTO users VALUES (?,?,?)", (email, str(legacy.get("name", "Investigador")), encoded))
            conn.execute("DELETE FROM password_resets WHERE email=?", (email,))
            conn.execute("DELETE FROM sessions WHERE email=?", (email,))   # sesiones previas dejan de valer
    if error:
        raise ValueError(error)


# ── Sesión persistente (sobrevive a recargar la página) ──────────────────────
# Streamlit crea una sesión NUEVA en cada recarga y pierde st.session_state. Tras iniciar sesión se emite un
# token aleatorio (guardado solo como hash) que viaja en el parámetro ?s= de la URL y permite restaurarla.
# Caduca tras SESSION_TTL_HOURS sin actividad y como máximo a los 7 días; «Cerrar sesión» lo revoca.
SESSION_MAX_DAYS = 7


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(email: str, name: str) -> str:
    token = secrets.token_urlsafe(32)
    now = _now()
    with db() as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now.isoformat(),))   # limpieza oportunista
        conn.execute("INSERT INTO sessions VALUES (?,?,?,?,?)",
                     (_token_hash(token), email.strip().lower(), name, now.isoformat(),
                      (now + timedelta(hours=SESSION_TTL_HOURS)).isoformat()))
    return token


def resume_session(token: str | None) -> tuple[str, str] | None:
    """Devuelve (nombre, correo) si el token es válido y vigente; renueva la ventana de inactividad."""
    if not token or not isinstance(token, str) or len(token) > 200:
        return None
    now = _now()
    with db() as conn:
        row = conn.execute("SELECT * FROM sessions WHERE token_hash=?", (_token_hash(token),)).fetchone()
        if not row:
            return None
        too_old = now - datetime.fromisoformat(row["created_at"]) > timedelta(days=SESSION_MAX_DAYS)
        if now > datetime.fromisoformat(row["expires_at"]) or too_old:
            conn.execute("DELETE FROM sessions WHERE token_hash=?", (row["token_hash"],))
            return None
        exists = conn.execute("SELECT 1 FROM users WHERE email=?", (row["email"],)).fetchone()
        if not exists:   # la cuenta fue eliminada
            conn.execute("DELETE FROM sessions WHERE token_hash=?", (row["token_hash"],))
            return None
        conn.execute("UPDATE sessions SET expires_at=? WHERE token_hash=?",
                     ((now + timedelta(hours=SESSION_TTL_HOURS)).isoformat(), row["token_hash"]))
        return row["name"], row["email"]


def end_session(token: str | None) -> None:
    if token:
        with db() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash=?", (_token_hash(token),))


def end_all_sessions(email: str) -> None:
    """Se usa al restablecer la contraseña: cualquier sesión anterior deja de ser válida."""
    with db() as conn:
        conn.execute("DELETE FROM sessions WHERE email=?", (email.strip().lower(),))

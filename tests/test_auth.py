import pytest
from investigap import auth_service as auth, storage
from investigap.auth_service import hash_password, verify_password
from _helpers import isolate


def test_passwords_are_salted():
    first = hash_password("contraseña suficientemente larga")
    second = hash_password("contraseña suficientemente larga")
    assert first != second
    assert verify_password("contraseña suficientemente larga", first)
    assert not verify_password("incorrecto", first)
    assert not verify_password("incorrecto", "abc123")


@pytest.fixture
def mails(tmp_path, monkeypatch):
    isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(auth, "ROOT", tmp_path)   # sin users_db.json heredado
    sent = []
    return sent, (lambda to, subject, body: sent.append((to, body)))


def _code(sent):
    return sent[-1][1].split("es: ")[1][:6]


def test_account_is_created_only_after_valid_code(mails):
    sent, send = mails
    auth.start_registration("Ana Torres", "ana@uni.pe", "una-clave-larga-1", send=send)
    assert sent and sent[0][0] == "ana@uni.pe"
    assert auth.login("ana@uni.pe", "una-clave-larga-1") is None          # aún no existe la cuenta
    assert auth.confirm_registration("ana@uni.pe", _code(sent)) == "Ana Torres"
    assert auth.login("ana@uni.pe", "una-clave-larga-1") == "Ana Torres"


def test_wrong_code_counts_attempts_and_locks(mails):
    sent, send = mails
    auth.start_registration("Ana Torres", "ana@uni.pe", "una-clave-larga-1", send=send)
    for left in (4, 3, 2, 1, 0):
        with pytest.raises(ValueError, match=f"restantes: {left}"):
            auth.confirm_registration("ana@uni.pe", "000000" if _code(sent) != "000000" else "111111")
    with pytest.raises(ValueError, match="Demasiados intentos"):
        auth.confirm_registration("ana@uni.pe", _code(sent))
    with pytest.raises(ValueError, match="registro pendiente"):
        auth.confirm_registration("ana@uni.pe", _code(sent))


def test_expired_code_is_rejected(mails, monkeypatch):
    from datetime import datetime, timedelta, timezone
    sent, send = mails
    auth.start_registration("Ana Torres", "ana@uni.pe", "una-clave-larga-1", send=send)
    monkeypatch.setattr(auth, "_now", lambda: datetime.now(timezone.utc) + timedelta(minutes=11))
    with pytest.raises(ValueError, match="venció"):
        auth.confirm_registration("ana@uni.pe", _code(sent))


def test_resend_is_rate_limited_and_validation_runs_first(mails):
    sent, send = mails
    auth.start_registration("Ana Torres", "ana@uni.pe", "una-clave-larga-1", send=send)
    with pytest.raises(ValueError, match="Espera"):
        auth.start_registration("Ana Torres", "ana@uni.pe", "una-clave-larga-1", send=send)
    with pytest.raises(ValueError, match="correo"):
        auth.start_registration("Ana Torres", "no-es-correo", "una-clave-larga-1", send=send)
    with pytest.raises(ValueError, match="10 caracteres"):
        auth.start_registration("Ana Torres", "otra@uni.pe", "corta", send=send)


def test_failed_delivery_leaves_no_pending_signup(mails):
    def broken(to, subject, body):
        raise RuntimeError("SMTP caído")
    with pytest.raises(RuntimeError):
        auth.start_registration("Ana Torres", "ana@uni.pe", "una-clave-larga-1", send=broken)
    with storage.db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM signups").fetchone()[0] == 0


def test_registration_disabled_without_smtp_or_dev_flag(mails, monkeypatch):
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.setattr(auth.mailer, "smtp_configured", lambda: False)
    monkeypatch.setattr(auth, "DEV_SHOW_CODE", False)
    with pytest.raises(ValueError, match="deshabilitado"):
        auth.start_registration("Ana Torres", "ana@uni.pe", "una-clave-larga-1")

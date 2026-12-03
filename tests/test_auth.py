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


# ── Recuperación de contraseña ───────────────────────────────────────────────
def _make_account(sent, send, email="ana@uni.pe", password="una-clave-larga-1"):
    auth.start_registration("Ana Torres", email, password, send=send)
    auth.confirm_registration(email, _code(sent))
    sent.clear()


def test_password_reset_changes_password_with_valid_code(mails):
    sent, send = mails
    _make_account(sent, send)
    assert auth.start_password_reset("ana@uni.pe", send=send) is None and len(sent) == 1
    with pytest.raises(ValueError, match="10 caracteres"):
        auth.confirm_password_reset("ana@uni.pe", _code(sent), "corta")
    auth.confirm_password_reset("ana@uni.pe", _code(sent), "nueva-clave-larga-2")
    assert auth.login("ana@uni.pe", "una-clave-larga-1") is None
    assert auth.login("ana@uni.pe", "nueva-clave-larga-2") == "Ana Torres"
    with pytest.raises(ValueError, match="solicitud pendiente"):       # el código es de un solo uso
        auth.confirm_password_reset("ana@uni.pe", _code(sent), "otra-clave-larga-3")


def test_reset_does_not_reveal_whether_the_email_exists(mails):
    sent, send = mails
    assert auth.start_password_reset("nadie@uni.pe", send=send) is None
    assert sent == []                                                  # no se envía nada, pero no hay error visible
    with pytest.raises(ValueError, match="solicitud pendiente"):
        auth.confirm_password_reset("nadie@uni.pe", "123456", "nueva-clave-larga-2")


def test_reset_wrong_code_locks_after_five_attempts_and_expired_code_fails(mails, monkeypatch):
    from datetime import datetime, timedelta, timezone
    sent, send = mails
    _make_account(sent, send)
    auth.start_password_reset("ana@uni.pe", send=send)
    good = _code(sent)
    bad = "000000" if good != "000000" else "111111"
    for left in (4, 3, 2, 1, 0):
        with pytest.raises(ValueError, match=f"restantes: {left}"):
            auth.confirm_password_reset("ana@uni.pe", bad, "nueva-clave-larga-2")
    with pytest.raises(ValueError, match="Demasiados intentos"):
        auth.confirm_password_reset("ana@uni.pe", good, "nueva-clave-larga-2")
    assert auth.login("ana@uni.pe", "una-clave-larga-1") == "Ana Torres"   # la contraseña no cambió
    sent.clear()
    monkeypatch.setattr(auth, "SIGNUP_RESEND_COOLDOWN_S", 0)
    auth.start_password_reset("ana@uni.pe", send=send)
    monkeypatch.setattr(auth, "_now", lambda: datetime.now(timezone.utc) + timedelta(minutes=11))
    with pytest.raises(ValueError, match="venció"):
        auth.confirm_password_reset("ana@uni.pe", _code(sent), "nueva-clave-larga-2")


def test_reset_requests_are_rate_limited(mails):
    sent, send = mails
    _make_account(sent, send)
    auth.start_password_reset("ana@uni.pe", send=send)
    with pytest.raises(ValueError, match="Espera"):
        auth.start_password_reset("ana@uni.pe", send=send)


def test_reset_for_legacy_json_account_migrates_it(mails, tmp_path, monkeypatch):
    import json, hashlib
    sent, send = mails
    (tmp_path / "users_db.json").write_text(json.dumps({"viejo@uni.pe": {"name": "Usuario Viejo",
        "password_hash": hashlib.sha256(b"vieja-clave").hexdigest()}}))
    assert auth.start_password_reset("viejo@uni.pe", send=send) is None and len(sent) == 1
    auth.confirm_password_reset("viejo@uni.pe", _code(sent), "nueva-clave-larga-2")
    assert auth.login("viejo@uni.pe", "nueva-clave-larga-2") == "Usuario Viejo"


def test_reset_disabled_without_smtp(mails, monkeypatch):
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.setattr(auth.mailer, "smtp_configured", lambda: False)
    monkeypatch.setattr(auth, "DEV_SHOW_CODE", False)
    with pytest.raises(ValueError, match="no está disponible"):
        auth.start_password_reset("ana@uni.pe")


# ── Sesión que sobrevive a recargar la página ────────────────────────────────
def test_session_token_restores_user_and_is_stored_hashed(mails):
    sent, send = mails
    _make_account(sent, send)
    token = auth.create_session("ana@uni.pe", "Ana Torres")
    assert auth.resume_session(token) == ("Ana Torres", "ana@uni.pe")
    with storage.db() as conn:
        stored = conn.execute("SELECT token_hash FROM sessions").fetchone()[0]
    assert token not in stored and len(stored) == 64          # solo se guarda el hash


def test_invalid_expired_or_revoked_tokens_are_rejected(mails, monkeypatch):
    from datetime import datetime, timedelta, timezone
    sent, send = mails
    _make_account(sent, send)
    assert auth.resume_session(None) is None and auth.resume_session("inventado") is None
    assert auth.resume_session("x" * 500) is None
    token = auth.create_session("ana@uni.pe", "Ana Torres")
    auth.end_session(token)
    assert auth.resume_session(token) is None                  # «Cerrar sesión» lo revoca
    token = auth.create_session("ana@uni.pe", "Ana Torres")
    monkeypatch.setattr(auth, "_now", lambda: datetime.now(timezone.utc) + timedelta(hours=13))
    assert auth.resume_session(token) is None                  # inactividad > 12 h


def test_activity_extends_the_window_but_not_past_the_absolute_cap(mails, monkeypatch):
    from datetime import datetime, timedelta, timezone
    sent, send = mails
    _make_account(sent, send)
    token = auth.create_session("ana@uni.pe", "Ana Torres")
    base = datetime.now(timezone.utc)
    for hours in (10, 20, 30):                                  # cada visita renueva las 12 h
        monkeypatch.setattr(auth, "_now", lambda h=hours: base + timedelta(hours=h))
        assert auth.resume_session(token) is not None
    monkeypatch.setattr(auth, "_now", lambda: base + timedelta(days=7, hours=1))
    assert auth.resume_session(token) is None                  # tope absoluto de 7 días


def test_password_reset_revokes_existing_sessions(mails):
    sent, send = mails
    _make_account(sent, send)
    token = auth.create_session("ana@uni.pe", "Ana Torres")
    auth.start_password_reset("ana@uni.pe", send=send)
    auth.confirm_password_reset("ana@uni.pe", _code(sent), "nueva-clave-larga-2")
    assert auth.resume_session(token) is None

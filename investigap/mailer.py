"""Envío de correo por SMTP (biblioteca estándar). Sin dependencias nuevas.

Configurar en .streamlit/secrets.toml o como variables de entorno:
  SMTP_HOST, SMTP_PORT (587 STARTTLS o 465 SSL), SMTP_USER, SMTP_PASSWORD, SMTP_FROM
Con Gmail: activa la verificación en dos pasos y crea una «contraseña de aplicación»;
úsala como SMTP_PASSWORD (smtp.gmail.com, puerto 587).
"""
from __future__ import annotations
import os
import smtplib
import ssl
from email.message import EmailMessage


class MailError(RuntimeError):
    pass


def _setting(name: str) -> str:
    value = None
    try:
        import streamlit as st
        value = st.secrets.get(name)
    except Exception:
        pass
    return str(value or os.getenv(name) or "").strip()


def smtp_configured() -> bool:
    return bool(_setting("SMTP_HOST") and _setting("SMTP_USER") and _setting("SMTP_PASSWORD"))


def send_mail(to: str, subject: str, body: str) -> None:
    host, user, password = _setting("SMTP_HOST"), _setting("SMTP_USER"), _setting("SMTP_PASSWORD")
    if not (host and user and password):
        raise MailError("El envío de correo no está configurado en el servidor (SMTP_HOST, SMTP_USER, SMTP_PASSWORD).")
    port = int(_setting("SMTP_PORT") or 587)
    message = EmailMessage()
    message["From"] = _setting("SMTP_FROM") or user
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    context = ssl.create_default_context()
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, context=context, timeout=20) as server:
                server.login(user, password)
                server.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=20) as server:
                server.starttls(context=context)
                server.login(user, password)
                server.send_message(message)
    except smtplib.SMTPRecipientsRefused as exc:
        raise MailError("El servidor de correo rechazó esa dirección. Verifica que exista.") from exc
    except (smtplib.SMTPException, OSError) as exc:
        raise MailError("No se pudo enviar el correo de verificación. Inténtalo de nuevo en unos minutos.") from exc

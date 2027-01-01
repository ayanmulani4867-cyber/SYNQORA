"""SMTP email delivery service with test-only capture hook (never logs OTPs)."""

from __future__ import annotations

import smtplib
from email.message import EmailMessage
from typing import Callable

from flask import current_app


class MailDeliveryError(RuntimeError):
    """Raised when SMTP is unconfigured or fails to deliver an email."""


def send_email(to_address: str, subject: str, body: str) -> None:
    """Send an email via configured SMTP server or test-only transport hook.

    Never prints or logs the message body or OTP codes.
    """
    hook: Callable[[str, str, str], None] | None = current_app.extensions.get("mail_transport")
    if hook is not None:
        hook(to_address, subject, body)
        return

    host = str(current_app.config.get("SMTP_HOST") or "").strip()
    if not host:
        raise MailDeliveryError(
            "Email delivery is not configured (SMTP_HOST missing). Configure SMTP in .env."
        )

    port = int(current_app.config.get("SMTP_PORT", 587))
    username = str(current_app.config.get("SMTP_USERNAME") or "").strip()
    password = str(current_app.config.get("SMTP_PASSWORD") or "")
    use_ssl = bool(current_app.config.get("SMTP_USE_SSL", False)) or port == 465
    use_tls = bool(current_app.config.get("SMTP_USE_TLS", True)) and not use_ssl
    sender = str(current_app.config.get("SMTP_FROM") or username).strip()
    if not sender:
        raise MailDeliveryError(
            "Email delivery sender is missing (configure SMTP_FROM or SMTP_USERNAME)."
        )

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to_address
    msg["Subject"] = subject
    msg.set_content(body)

    try:
        if use_ssl:
            with smtplib.SMTP_SSL(host, port, timeout=10) as client:
                if username:
                    client.login(username, password)
                client.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=10) as client:
                if use_tls:
                    client.starttls()
                if username:
                    client.login(username, password)
                client.send_message(msg)
    except Exception as exc:
        raise MailDeliveryError(f"SMTP delivery failed ({exc.__class__.__name__}).") from exc

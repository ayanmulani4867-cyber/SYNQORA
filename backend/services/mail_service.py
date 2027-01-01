"""Transactional email delivery service (Brevo HTTP API or SMTP STARTTLS/SSL).

Supports test-only capture hook via app.extensions['mail_transport'].
Never prints or logs API keys, SMTP passwords, message bodies, or OTP codes.
"""

from __future__ import annotations

import smtplib
from email.message import EmailMessage
from typing import Callable

import requests
from flask import current_app


class MailDeliveryError(RuntimeError):
    """Raised when email delivery is unconfigured or fails."""


def _send_via_brevo_api(to_address: str, subject: str, body: str) -> None:
    api_key = str(current_app.config.get("BREVO_API_KEY") or "").strip()
    api_url = str(current_app.config.get("BREVO_API_URL") or "https://api.brevo.com/v3/smtp/email").strip()
    sender_name = str(current_app.config.get("BREVO_SENDER_NAME") or "SYNQORA").strip()
    sender_email = str(
        current_app.config.get("SMTP_FROM") or current_app.config.get("SMTP_USERNAME") or ""
    ).strip()
    if not sender_email:
        raise MailDeliveryError(
            "Brevo sender email is missing (configure SMTP_FROM with a verified Brevo sender address)."
        )

    try:
        resp = requests.post(
            api_url,
            headers={
                "api-key": api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            json={
                "sender": {"name": sender_name, "email": sender_email},
                "to": [{"email": to_address}],
                "subject": subject,
                "textContent": body,
            },
            timeout=12,
        )
    except Exception as exc:
        raise MailDeliveryError(f"Brevo API request failed ({exc.__class__.__name__}).") from exc

    if resp.status_code not in {200, 201, 202}:
        hint = ""
        if resp.status_code == 401:
            try:
                msg = str(resp.json().get("message") or "")
                if "ip" in msg.lower():
                    hint = " — authorize this server IP (or disable IP restriction) in Brevo Security."
            except Exception:
                pass
        raise MailDeliveryError(f"Brevo API delivery failed (HTTP {resp.status_code}){hint}")


def send_email(to_address: str, subject: str, body: str) -> None:
    """Send an email via Brevo HTTP API (preferred if BREVO_API_KEY set), SMTP, or test hook.

    Never prints or logs the message body or OTP codes.
    """
    hook: Callable[[str, str, str], None] | None = current_app.extensions.get("mail_transport")
    if hook is not None:
        hook(to_address, subject, body)
        return

    if str(current_app.config.get("BREVO_API_KEY") or "").strip():
        _send_via_brevo_api(to_address, subject, body)
        return

    host = str(current_app.config.get("SMTP_HOST") or "").strip()
    if not host:
        raise MailDeliveryError(
            "Email delivery is not configured (BREVO_API_KEY or SMTP_HOST missing)."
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

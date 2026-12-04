"""Notification service: email + SMS with pluggable providers.

Provider selection (per send):
  - SMTP fully configured   -> real email via smtplib
  - Twilio fully configured -> real SMS via Twilio REST API
  - otherwise               -> dev outbox (data/app_state/outbox.jsonl)

Every send — real or dev — is appended to the outbox log, which doubles as
the notification audit trail.

Security rules (enforced here, not in prompts):
  - Recipients are always resolved by the CALLER from the workbook (member's
    own registered email/phone) or the member list — never from free-form
    chat text.
  - Content is built from templates/deterministic summaries, not LLM output.
"""
from __future__ import annotations

import json
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage

import httpx

from app.config.settings import get_settings


def _outbox_path():
    settings = get_settings()
    settings.app_state_path.mkdir(parents=True, exist_ok=True)
    return settings.app_state_path / "outbox.jsonl"


def _record(channel: str, to: str, body: str, subject: str | None, sent_via: str) -> None:
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "channel": channel,
        "to": to,
        "subject": subject,
        "body": body,
        "sent_via": sent_via,
    }
    with _outbox_path().open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def send_email(to: str, subject: str, body: str) -> str:
    """Send an email. Returns the channel used: 'smtp', 'smtp_failed', or 'outbox'.

    Provider failures never propagate — a notification must not crash the
    request that triggered it. On SMTP error the message still lands in the
    outbox with channel 'smtp_failed' so it is visible and retryable.
    """
    s = get_settings()
    via = "outbox"
    if s.smtp_host and s.smtp_user and s.smtp_password:
        try:
            msg = EmailMessage()
            msg["From"] = s.smtp_from or s.smtp_user
            msg["To"] = to
            msg["Subject"] = subject
            msg.set_content(body)
            with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=30) as server:
                server.starttls()
                server.login(s.smtp_user, s.smtp_password)
                server.send_message(msg)
            via = "smtp"
        except Exception:
            via = "smtp_failed"
    _record("email", to, body, subject, via)
    return via


def send_sms(to: str, body: str) -> str:
    """Send an SMS. Returns the channel used: 'twilio', 'twilio_failed', or 'outbox'.

    Provider failures never propagate — the message still lands in the outbox.
    """
    s = get_settings()
    via = "outbox"
    if s.twilio_sid and s.twilio_token and s.twilio_from:
        try:
            resp = httpx.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{s.twilio_sid}/Messages.json",
                auth=(s.twilio_sid, s.twilio_token),
                data={"From": s.twilio_from, "To": to, "Body": body},
                timeout=30.0,
            )
            resp.raise_for_status()
            via = "twilio"
        except Exception:
            via = "twilio_failed"
    _record("sms", to, body, None, via)
    return via

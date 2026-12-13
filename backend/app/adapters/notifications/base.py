from __future__ import annotations

import logging
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage as StdEmailMessage
from typing import Protocol
from urllib import request as url_request
import json

from app.core.config import settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class EmailMessage:
    to: str
    subject: str
    body_text: str
    body_html: str | None = None


@dataclass(frozen=True)
class SmsMessage:
    to: str
    body: str


class EmailAdapter(Protocol):
    def send(self, message: EmailMessage) -> None: ...


class SmsAdapter(Protocol):
    def send(self, message: SmsMessage) -> None: ...


class ConsoleEmailAdapter:
    """Dev/test adapter that logs emails and records them in memory."""

    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []

    def send(self, message: EmailMessage) -> None:
        self.sent.append(message)
        logger.info("EMAIL to=%s subject=%s", message.to, message.subject)


class SmtpEmailAdapter:
    """Standard SMTP email adapter configured via environment variables."""

    def send(self, message: EmailMessage) -> None:
        mime = StdEmailMessage()
        mime["From"] = settings.SMTP_FROM
        mime["To"] = message.to
        mime["Subject"] = message.subject
        mime.set_content(message.body_text)
        if message.body_html:
            mime.add_alternative(message.body_html, subtype="html")

        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as client:
            if settings.SMTP_USERNAME:
                client.starttls()
                client.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
            client.send_message(mime)


class ConsoleSmsAdapter:
    """Dev/test adapter that logs SMS messages and records them in memory."""

    def __init__(self) -> None:
        self.sent: list[SmsMessage] = []

    def send(self, message: SmsMessage) -> None:
        self.sent.append(message)
        logger.info("SMS to=%s body=%s", message.to, message.body)


class WebhookSmsAdapter:
    """Generic HTTP JSON webhook SMS adapter (for Twilio/MSG91/etc. proxies)."""

    def send(self, message: SmsMessage) -> None:
        if not settings.SMS_WEBHOOK_URL:
            raise RuntimeError("SMS_WEBHOOK_URL is not configured")
        payload = json.dumps({"to": message.to, "body": message.body}).encode("utf-8")
        req = url_request.Request(
            settings.SMS_WEBHOOK_URL,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with url_request.urlopen(req, timeout=10):
            pass


_console_email = ConsoleEmailAdapter()
_smtp_email = SmtpEmailAdapter()
_console_sms = ConsoleSmsAdapter()
_webhook_sms = WebhookSmsAdapter()
_custom_email: EmailAdapter | None = None
_custom_sms: SmsAdapter | None = None


def set_email_adapter(adapter: EmailAdapter | None) -> None:
    global _custom_email
    _custom_email = adapter


def set_sms_adapter(adapter: SmsAdapter | None) -> None:
    global _custom_sms
    _custom_sms = adapter


def get_email_adapter() -> EmailAdapter:
    if _custom_email is not None:
        return _custom_email
    return _smtp_email if settings.EMAIL_BACKEND == "smtp" else _console_email


def get_sms_adapter() -> SmsAdapter:
    if _custom_sms is not None:
        return _custom_sms
    return _webhook_sms if settings.SMS_BACKEND == "webhook" else _console_sms

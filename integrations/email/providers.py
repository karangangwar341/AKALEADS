from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from uuid import uuid4

import httpx


@dataclass
class SendEmailResult:
    provider: str
    provider_message_id: str
    accepted: bool
    detail: str = ""


class EmailProvider(Protocol):
    name: str

    def send(
        self,
        sender: str,
        recipient: str,
        subject: str,
        body: str,
        idempotency_key: str | None = None,
    ) -> SendEmailResult:
        ...


class ConsoleEmailProvider:
    """Safe default provider for local development; never sends real external emails."""

    name = "console"

    def send(
        self,
        sender: str,
        recipient: str,
        subject: str,
        body: str,
        idempotency_key: str | None = None,
    ) -> SendEmailResult:
        suffix = idempotency_key[:12] if idempotency_key else uuid4().hex[:12]
        msg_id = f"console-{suffix}"
        return SendEmailResult(
            provider=self.name,
            provider_message_id=msg_id,
            accepted=True,
            detail=f"Recorded safely via console adapter (from={sender}, to={recipient})",
        )


class ResendEmailProvider:
    """Production email adapter for Resend API with Idempotency-Key support."""

    name = "resend"

    def __init__(self, api_key: str, timeout_seconds: float = 15.0):
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds

    def send(
        self,
        sender: str,
        recipient: str,
        subject: str,
        body: str,
        idempotency_key: str | None = None,
    ) -> SendEmailResult:
        if not self.api_key:
            raise RuntimeError("RESEND_API_KEY is not configured")
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        payload = {
            "from": sender,
            "to": [recipient],
            "subject": subject,
            "text": body,
        }
        with httpx.Client(timeout=self.timeout_seconds) as client:
            resp = client.post("https://api.resend.com/emails", headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
        return SendEmailResult(
            provider=self.name,
            provider_message_id=str(data.get("id", "")),
            accepted=True,
            detail=f"Accepted by Resend API (to={recipient})",
        )


def get_email_provider(provider_name: str, resend_api_key: str = "") -> EmailProvider:
    name = (provider_name or "console").lower().strip()
    if name == "resend":
        if not resend_api_key:
            raise RuntimeError("Email provider 'resend' selected but RESEND_API_KEY is missing")
        return ResendEmailProvider(api_key=resend_api_key)
    return ConsoleEmailProvider()

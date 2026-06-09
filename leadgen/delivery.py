"""Lead delivery — push a purchased lead's contact details to the contractor.

Speed-to-lead is the product: the instant a contractor buys, they should get
the homeowner's contact so they can call first. This module formats that
message and sends it over a configurable channel.

Backends (set DELIVERY_CHANNEL):
- "console" (default) — logs the message. Works with no external accounts, so
  the whole purchase→deliver flow runs locally during development.
- "email"   — SMTP (SMTP_HOST/PORT/USER/PASS, FROM_EMAIL).
- "sms"     — Twilio (TWILIO_SID, TWILIO_TOKEN, TWILIO_FROM), via REST (no extra
  dependency).

The factory picks the backend from the environment, so the call site
(`deliver_lead`) never changes.
"""

from __future__ import annotations

import base64
import logging
import os
import smtplib
import urllib.parse
import urllib.request
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any, Dict, Optional

log = logging.getLogger(__name__)


@dataclass
class DeliveryResult:
    channel: str
    destination: Optional[str]
    ok: bool
    error: Optional[str] = None


def format_message(contractor: Dict[str, Any], lead: Dict[str, Any], sale: Dict[str, Any]) -> tuple[str, str]:
    """Build (subject, body) for a delivered lead."""
    kind = sale["kind"]
    subject = f"New {lead['trade']} lead — ZIP {lead.get('zip') or '—'} ({kind})"
    shared_note = (
        "\nThis is a SHARED lead — up to 3 other contractors also received it. "
        "Call now; the first to reach them usually wins."
        if kind == "shared"
        else "\nThis is an EXCLUSIVE lead — it's yours alone."
    )
    body = (
        f"Hi {contractor.get('company') or 'there'},\n\n"
        f"You purchased a {kind} {lead['trade']} lead for ${sale['price']:.0f}.\n\n"
        f"Homeowner: {lead.get('full_name') or '—'}\n"
        f"Phone:     {lead.get('phone') or '—'}\n"
        f"Email:     {lead.get('email') or '—'}\n"
        f"ZIP:       {lead.get('zip') or '—'}\n"
        f"Project:   {lead.get('details') or '—'}\n"
        f"{shared_note}\n"
    )
    return subject, body


# --- backends ----------------------------------------------------------------

def _send_console(dest: Optional[str], subject: str, body: str) -> DeliveryResult:
    log.info("DELIVERY (console) to %s | %s\n%s", dest, subject, body)
    print(f"\n===== LEAD DELIVERY → {dest} =====\n{subject}\n{body}\n========================\n")
    return DeliveryResult("console", dest, True)


def _send_email(dest: Optional[str], subject: str, body: str) -> DeliveryResult:
    if not dest:
        return DeliveryResult("email", dest, False, "contractor has no email on file")
    host = os.environ.get("SMTP_HOST")
    if not host:
        return DeliveryResult("email", dest, False, "SMTP_HOST not configured")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.environ.get("FROM_EMAIL", "leads@example.com")
    msg["To"] = dest
    msg.set_content(body)
    try:
        with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", "587"))) as s:
            s.starttls()
            user, pw = os.environ.get("SMTP_USER"), os.environ.get("SMTP_PASS")
            if user and pw:
                s.login(user, pw)
            s.send_message(msg)
        return DeliveryResult("email", dest, True)
    except Exception as e:  # noqa: BLE001 — surface any send failure to caller
        return DeliveryResult("email", dest, False, str(e))


def _send_sms(dest: Optional[str], subject: str, body: str) -> DeliveryResult:
    if not dest:
        return DeliveryResult("sms", dest, False, "contractor has no phone on file")
    sid = os.environ.get("TWILIO_SID")
    token = os.environ.get("TWILIO_TOKEN")
    from_ = os.environ.get("TWILIO_FROM")
    if not (sid and token and from_):
        return DeliveryResult("sms", dest, False, "Twilio not configured")
    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
    data = urllib.parse.urlencode(
        {"To": dest, "From": from_, "Body": f"{subject}\n{body}"}
    ).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    auth = base64.b64encode(f"{sid}:{token}".encode()).decode()
    req.add_header("Authorization", f"Basic {auth}")
    try:
        urllib.request.urlopen(req, timeout=15)
        return DeliveryResult("sms", dest, True)
    except Exception as e:  # noqa: BLE001
        return DeliveryResult("sms", dest, False, str(e))


_BACKENDS = {"console": _send_console, "email": _send_email, "sms": _send_sms}


def deliver_lead(
    contractor: Dict[str, Any], lead: Dict[str, Any], sale: Dict[str, Any]
) -> DeliveryResult:
    """Deliver a purchased lead to the buying contractor over the active channel."""
    channel = os.environ.get("DELIVERY_CHANNEL", "console").lower()
    backend = _BACKENDS.get(channel, _send_console)
    dest = contractor.get("phone") if channel == "sms" else contractor.get("email")
    subject, body = format_message(contractor, lead, sale)
    result = backend(dest, subject, body)
    if not result.ok:
        log.warning("delivery failed (%s -> %s): %s", channel, dest, result.error)
    return result

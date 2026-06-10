"""Bot protection for the lead form — Cloudflare Turnstile + a honeypot.

Turnstile is a low-friction CAPTCHA: usually a single auto-passing checkmark or
fully invisible, privacy-friendly, and free. The browser widget produces a token
that we verify server-side here before accepting a lead.

Defaults to Cloudflare's public TEST keys so the whole flow works locally with no
account (the test keys always pass — they prove the integration, not real
protection). Set TURNSTILE_SITE_KEY / TURNSTILE_SECRET to your real keys for
production protection.

The honeypot is a second, zero-friction layer: a hidden form field real users
never see or fill. Anything that fills it is a bot.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.parse
import urllib.request

log = logging.getLogger(__name__)

# Cloudflare's documented test keys (always pass). Real keys override via env.
_TEST_SITE_KEY = "1x00000000000000000000AA"
_TEST_SECRET = "1x0000000000000000000000000000000AA"

_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


def site_key() -> str:
    """Public site key for the frontend widget."""
    return os.environ.get("TURNSTILE_SITE_KEY", _TEST_SITE_KEY)


def using_test_keys() -> bool:
    return not os.environ.get("TURNSTILE_SECRET")


def verify_token(token: str | None) -> bool:
    """Verify a Turnstile token with Cloudflare. Returns True if human-passed.

    We deliberately omit the optional `remoteip` param: behind a reverse proxy
    (Render) the server-seen IP is the load balancer, not the visitor, which
    triggers a remoteip-mismatch and fails every verification.
    """
    if not token:
        return False
    secret = os.environ.get("TURNSTILE_SECRET", _TEST_SECRET)
    data = {"secret": secret, "response": token}
    try:
        req = urllib.request.Request(
            _VERIFY_URL, data=urllib.parse.urlencode(data).encode(), method="POST"
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            result = json.loads(resp.read())
        if not result.get("success"):
            # e.g. invalid-input-secret, timeout-or-duplicate, remoteip-mismatch
            log.warning("Turnstile verify failed: %s", result.get("error-codes"))
        return bool(result.get("success"))
    except Exception as e:  # noqa: BLE001 — network/Cloudflare failure
        log.warning("Turnstile verification error: %s", e)
        return False

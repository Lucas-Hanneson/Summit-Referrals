"""Lead contact validation — format/plausibility checks for phone and email.

A lead's whole value is a *reachable* homeowner, so we reject obviously bad
contacts at capture time rather than selling a contractor a dead number.

Scope: this validates **format and plausibility** (NANP phone rules, email
shape). It does NOT verify the number/inbox is real and active — that needs a
paid lookup (e.g. Twilio Lookup ~$0.005/number, email-verification APIs), which
is a worthwhile add later for premium lead quality. Format validation alone
catches the bulk of typos and lazy fakes.
"""

from __future__ import annotations

import re
from typing import Optional

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def normalize_phone(raw: Optional[str]) -> Optional[str]:
    """Return a North American number as E.164 (+1XXXXXXXXXX), or None if the
    digits don't form a plausible NANP number."""
    if not raw:
        return None
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) != 10:
        return None

    area, exch, sub = digits[:3], digits[3:6], digits[6:]
    # NANP rules: area & exchange codes start 2-9.
    if area[0] in "01" or exch[0] in "01":
        return None
    # Reject repdigit junk like 0000000000 / 1111111111.
    if len(set(digits)) == 1:
        return None
    # 555-01xx is the reserved fictional range — reject it as fake.
    if exch == "555" and sub.startswith("01"):
        return None
    return "+1" + digits


def is_valid_phone(raw: Optional[str]) -> bool:
    return normalize_phone(raw) is not None


def is_valid_email(email: Optional[str]) -> bool:
    """True if the address has a plausible shape. Empty is treated as invalid;
    callers decide whether email is required."""
    if not email:
        return False
    email = email.strip()
    if len(email) > 254 or ".." in email:
        return False
    return bool(_EMAIL_RE.match(email))

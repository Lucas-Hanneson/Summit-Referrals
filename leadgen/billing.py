"""Stripe billing — buy lead credits via Stripe Checkout.

Flow: backend creates a Checkout Session -> contractor pays on Stripe's hosted
page -> Stripe fires a `checkout.session.completed` webhook -> we verify its
signature and credit the contractor's balance. The webhook is the source of
truth; the browser redirect is not trusted for fulfillment.

All Stripe access is gated on STRIPE_SECRET_KEY being set, so the app runs fine
without billing configured (the demo top-up stays available in that case).

Env:
  STRIPE_SECRET_KEY      sk_test_... (or live)
  STRIPE_WEBHOOK_SECRET  whsec_...   (from `stripe listen` or the dashboard)
"""

from __future__ import annotations

import logging
import os

import stripe

log = logging.getLogger(__name__)

# Preset credit amounts (USD) offered in the UI, plus hard bounds the backend
# enforces regardless of what the client sends.
CREDIT_PACKAGES = [100, 250, 500]
MIN_USD = 20
MAX_USD = 2000


def is_configured() -> bool:
    return bool(os.environ.get("STRIPE_SECRET_KEY"))


def create_checkout_session(
    *, contractor_id: int, amount_usd: float, success_url: str, cancel_url: str
):
    """Create a Stripe Checkout Session for a credit purchase."""
    stripe.api_key = os.environ["STRIPE_SECRET_KEY"]
    amount_cents = int(round(amount_usd * 100))
    return stripe.checkout.Session.create(
        mode="payment",
        line_items=[
            {
                "price_data": {
                    "currency": "usd",
                    "unit_amount": amount_cents,
                    "product_data": {"name": f"${amount_usd:.0f} lead credit"},
                },
                "quantity": 1,
            }
        ],
        success_url=success_url,
        cancel_url=cancel_url,
        client_reference_id=str(contractor_id),
        # Read back in the webhook to know who/how-much to credit.
        metadata={"contractor_id": str(contractor_id), "credit_usd": str(amount_usd)},
    )


def construct_event(payload: bytes, sig_header: str):
    """Verify a webhook payload's signature and return the parsed event.

    Raises if STRIPE_WEBHOOK_SECRET is unset or the signature is invalid.
    """
    secret = os.environ.get("STRIPE_WEBHOOK_SECRET")
    if not secret:
        raise RuntimeError("STRIPE_WEBHOOK_SECRET not set")
    return stripe.Webhook.construct_event(payload, sig_header, secret)

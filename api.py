"""FastAPI backend for the LeadGen marketplace.

Thin HTTP layer over leadgen/models.py:
- Homeowners POST a lead from the public landing page.
- Contractors GET a masked preview of available leads and POST to buy one;
  full contact details are returned only on purchase.

Run:  .venv/bin/uvicorn api:app --reload --port 8000
"""

from __future__ import annotations

import hmac
import os
from typing import Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

load_dotenv()  # read LeadGen/.env (Stripe keys, delivery config)

from leadgen import billing, captcha
from leadgen.delivery import deliver_lead
from leadgen.models import DB, LeadError, pricing_for
from leadgen.validators import is_valid_email, normalize_phone

# Where Stripe sends the contractor back after checkout. In production set
# FRONTEND_URL=https://summitreferrals.com (the frontend is served same-origin).
FRONTEND_URL = os.environ.get("FRONTEND_URL", "http://localhost:5173")

app = FastAPI(title="LeadGen API")

# Demo credit granted on signup so the flow is testable before Stripe exists.
STARTER_CREDIT = 100.0

# Allow the React dev server (Vite) to call us during development — localhost
# plus private-LAN IPs (so a phone on the same WiFi can reach the API).
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.\d+\.\d+\.\d+):5173",
    allow_methods=["*"],
    allow_headers=["*"],
)


def db() -> DB:
    return DB()


def _safe_contractor(c: dict) -> dict:
    """Public contractor fields — never expose password_hash/salt."""
    return {k: c.get(k) for k in
            ("id", "company", "email", "phone", "trades", "service_zips", "balance")}


def current_admin(authorization: str = Header(None)) -> bool:
    """Auth dependency for the owner-only admin area."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "admin login required")
    token = authorization.split(" ", 1)[1]
    with db() as d:
        if not d.admin_session_valid(token):
            raise HTTPException(401, "invalid or expired admin session")
    return True


def current_contractor(authorization: str = Header(None)) -> dict:
    """Auth dependency — resolves the logged-in contractor from a Bearer token."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "login required")
    token = authorization.split(" ", 1)[1]
    with db() as d:
        c = d.contractor_by_token(token)
    if not c:
        raise HTTPException(401, "invalid or expired session — please log in again")
    return c


# --- request/response models -------------------------------------------------

class LeadIn(BaseModel):
    trade: str
    full_name: str
    phone: str
    email: Optional[str] = None
    zip: Optional[str] = None
    details: Optional[str] = None
    source: Optional[str] = None
    consent: bool = False
    consent_text: Optional[str] = None
    captcha_token: Optional[str] = None
    company_url: Optional[str] = None  # honeypot — real users leave this empty


class BuyIn(BaseModel):
    kind: str  # 'shared' | 'exclusive'


class SignupIn(BaseModel):
    company: str
    email: str
    password: str
    phone: Optional[str] = None
    trades: Optional[str] = None
    service_zips: Optional[str] = None


class LoginIn(BaseModel):
    email: str
    password: str


class TopupIn(BaseModel):
    amount: float


# --- auth & account ----------------------------------------------------------

@app.post("/api/auth/signup")
def signup(body: SignupIn):
    with db() as d:
        try:
            cid = d.signup(
                company=body.company, email=body.email, password=body.password,
                phone=body.phone, trades=body.trades, service_zips=body.service_zips,
                starter_credit=STARTER_CREDIT,
            )
        except LeadError as e:
            raise HTTPException(400, str(e))
        token = d.create_session(cid)
        contractor = d.get_contractor(cid)
    return {"token": token, "contractor": _safe_contractor(contractor)}


@app.post("/api/auth/login")
def login(body: LoginIn):
    with db() as d:
        c = d.authenticate(body.email, body.password)
        if not c:
            raise HTTPException(401, "invalid email or password")
        token = d.create_session(c["id"])
    return {"token": token, "contractor": _safe_contractor(c)}


@app.post("/api/auth/logout")
def logout(authorization: str = Header(None)):
    if authorization and authorization.startswith("Bearer "):
        with db() as d:
            d.delete_session(authorization.split(" ", 1)[1])
    return {"ok": True}


@app.get("/api/auth/me")
def me(c: dict = Depends(current_contractor)):
    return _safe_contractor(c)


@app.get("/api/me/purchases")
def my_purchases(c: dict = Depends(current_contractor)):
    with db() as d:
        return d.purchases_for(c["id"])


@app.post("/api/me/topup")
def topup(body: TopupIn, c: dict = Depends(current_contractor)):
    """DEMO credit top-up — only available when Stripe is NOT configured."""
    if billing.is_configured():
        raise HTTPException(400, "billing is live — use checkout to add credit")
    amount = max(0.0, min(float(body.amount), 1000.0))
    with db() as d:
        balance = d.adjust_balance(c["id"], amount)
    return {"balance": balance}


# --- Stripe billing ----------------------------------------------------------

@app.get("/api/billing/config")
def billing_config():
    """Tells the frontend whether real checkout is available + the packages."""
    return {
        "configured": billing.is_configured(),
        "packages": billing.CREDIT_PACKAGES,
        "min": billing.MIN_USD,
        "max": billing.MAX_USD,
    }


@app.post("/api/billing/checkout")
def billing_checkout(body: TopupIn, c: dict = Depends(current_contractor)):
    """Create a Stripe Checkout Session and return its URL for redirect."""
    if not billing.is_configured():
        raise HTTPException(503, "billing not configured")
    amount = float(body.amount)
    if not (billing.MIN_USD <= amount <= billing.MAX_USD):
        raise HTTPException(
            400, f"amount must be between ${billing.MIN_USD} and ${billing.MAX_USD}"
        )
    try:
        session = billing.create_checkout_session(
            contractor_id=c["id"],
            amount_usd=amount,
            success_url=f"{FRONTEND_URL}/contractors?paid=1",
            cancel_url=f"{FRONTEND_URL}/contractors?canceled=1",
        )
    except Exception as e:  # noqa: BLE001 — surface Stripe errors to the client
        raise HTTPException(502, f"Stripe error: {e}")
    return {"url": session.url}


@app.post("/api/billing/webhook")
async def billing_webhook(request: Request):
    """Stripe -> us. Verifies signature, then credits balance on paid checkout."""
    payload = await request.body()
    sig = request.headers.get("stripe-signature", "")
    try:
        event = billing.construct_event(payload, sig)
    except Exception as e:  # invalid signature / bad payload
        raise HTTPException(400, f"webhook verification failed: {e}")

    if event["type"] == "checkout.session.completed":
        # Stripe SDK objects are dict-like via bracket access but don't expose
        # .get(); read fields with brackets + membership checks.
        session = event["data"]["object"]
        if session["payment_status"] == "paid":
            sid = session["id"]
            meta = session["metadata"] or {}
            contractor_id = int(meta["contractor_id"]) if "contractor_id" in meta else 0
            amount = float(meta["credit_usd"]) if "credit_usd" in meta else 0
            with db() as d:
                # Idempotent: Stripe may deliver a webhook more than once.
                if contractor_id and amount and not d.payment_exists(sid):
                    d.record_payment(
                        stripe_session_id=sid,
                        contractor_id=contractor_id,
                        amount=amount,
                    )
                    d.adjust_balance(contractor_id, amount)
    return {"received": True}


# --- homeowner side ----------------------------------------------------------

@app.post("/api/leads")
def submit_lead(lead: LeadIn, request: Request):
    """Capture a homeowner quote request from the landing page."""
    # Honeypot: a hidden field real users never fill. Silently accept-and-drop so
    # bots don't learn they were caught (return a normal-looking response).
    if lead.company_url:
        return {"ok": True, "lead_id": None}

    # Bot check: verify the Turnstile token before doing anything else.
    ip = request.client.host if request.client else None
    if not captcha.verify_token(lead.captcha_token, ip):
        raise HTTPException(400, "Please complete the human-verification check.")

    if not lead.consent:
        raise HTTPException(400, "consent is required to submit a lead")

    # Validate contact info — a lead is only worth selling if it's reachable.
    normalized = normalize_phone(lead.phone)
    if normalized is None:
        raise HTTPException(400, "Please enter a valid phone number.")
    if lead.email and not is_valid_email(lead.email):
        raise HTTPException(400, "Please enter a valid email address.")

    with db() as d:
        lead_id = d.add_lead(
            trade=lead.trade,
            full_name=lead.full_name,
            phone=normalized,  # store clean E.164
            email=lead.email,
            zip=lead.zip,
            details=lead.details,
            source=lead.source,
            consent=lead.consent,
            consent_text=lead.consent_text,
        )
    return {"ok": True, "lead_id": lead_id}


# --- contractor side ---------------------------------------------------------

def _preview(row: dict) -> dict:
    """Contractor-facing view: NO raw contact info until purchased."""
    cfg = pricing_for(row["trade"])
    return {
        "id": row["id"],
        "trade": row["trade"],
        "zip": row["zip"],
        "details": row["details"],
        "created_at": row["created_at"],
        "shares_sold": row["shares_sold"],
        "max_shares": row["max_shares"],
        "exclusive_available": row["exclusive_available"],
        "shared_available": row["shared_available"],
        "shared_price": cfg["shared"],
        "exclusive_price": cfg["exclusive"],
    }


@app.get("/api/leads")
def available_leads(trade: Optional[str] = None):
    """Masked previews of leads still open for purchase."""
    with db() as d:
        rows = d.available_leads(trade=trade)
    return [_preview(r) for r in rows]


@app.post("/api/leads/{lead_id}/buy")
def buy_lead(lead_id: int, buy: BuyIn, c: dict = Depends(current_contractor)):
    """Purchase a lead as the logged-in contractor; charges their balance and
    returns the now-unlocked contact details."""
    with db() as d:
        try:
            status = d.lead_status(lead_id)
        except LeadError as e:
            raise HTTPException(404, str(e))

        # Price check against balance before charging.
        price = pricing_for(status["trade"])[
            "exclusive" if buy.kind == "exclusive" else "shared"
        ]
        if c["balance"] < price:
            raise HTTPException(
                402,
                f"Insufficient balance — this lead is ${price:.0f}, "
                f"your balance is ${c['balance']:.0f}. Add credit to continue.",
            )

        try:
            sale = d.buy(lead_id, c["id"], buy.kind)
        except LeadError as e:
            raise HTTPException(400, str(e))

        new_balance = d.adjust_balance(c["id"], -sale.price)
        lead = dict(d.conn.execute(
            "SELECT trade, full_name, phone, email, zip, details FROM leads WHERE id=?",
            (lead_id,),
        ).fetchone())
        contractor = d.get_contractor(c["id"]) or {}

        # Deliver the contact to the buyer immediately (speed-to-lead).
        result = deliver_lead(contractor, lead, {"kind": sale.kind, "price": sale.price})
        d.record_delivery(
            sale_id=sale.sale_id, contractor_id=c["id"], lead_id=lead_id,
            channel=result.channel, destination=result.destination,
            ok=result.ok, error=result.error,
        )

    return {
        "ok": True,
        "sale": {"id": sale.sale_id, "kind": sale.kind, "price": sale.price},
        "balance": new_balance,
        "contact": {k: lead[k] for k in ("full_name", "phone", "email", "zip", "details")},
        "delivery": {
            "channel": result.channel,
            "destination": result.destination,
            "ok": result.ok,
            "error": result.error,
        },
    }


class AdminLoginIn(BaseModel):
    password: str


@app.post("/api/admin/login")
def admin_login(body: AdminLoginIn):
    """Owner login — single password from ADMIN_PASSWORD env (no public signup)."""
    pw = os.environ.get("ADMIN_PASSWORD", "")
    if not pw:
        raise HTTPException(503, "admin not configured (set ADMIN_PASSWORD)")
    if not hmac.compare_digest(body.password, pw):
        raise HTTPException(401, "incorrect password")
    with db() as d:
        token = d.create_admin_session()
    return {"token": token}


@app.get("/api/admin/overview")
def admin_overview(_: bool = Depends(current_admin)):
    """All leads, contractors, sales, and totals — the owner command center."""
    with db() as d:
        return d.admin_overview()


@app.get("/api/config")
def public_config():
    """Public front-end config (e.g. the Turnstile site key for the widget)."""
    return {
        "turnstile_site_key": captcha.site_key(),
        "turnstile_test_mode": captcha.using_test_keys(),
    }


@app.get("/api/pricing")
def pricing():
    from leadgen.models import PRICING
    return PRICING


@app.get("/api/stats")
def stats():
    with db() as d:
        return {"revenue": d.revenue(), "available": len(d.available_leads())}


# --- Serve the built React frontend (production single-service) ---------------
# In dev, the frontend runs separately on Vite (:5173). In production we build it
# to frontend/dist and serve it here so the whole app is one Render service.
from pathlib import Path as _Path  # noqa: E402

from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

_DIST = _Path(__file__).resolve().parent / "frontend" / "dist"
if _DIST.exists():
    app.mount("/assets", StaticFiles(directory=str(_DIST / "assets")), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str):
        """Serve real static files; fall back to index.html for client routes."""
        if full_path.startswith("api/"):
            raise HTTPException(404, "not found")
        candidate = _DIST / full_path
        if candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(_DIST / "index.html")

"""Data model + sale logic for the homeowner lead marketplace.

A homeowner submits a quote request (a *lead*). Contractors buy leads in one of
two ways:

- **Shared**  — the lead is sold to up to `max_shares` contractors at a lower
  price; they compete on speed-to-contact.
- **Exclusive** — the lead is sold to a single contractor at a premium, and no
  one else can have it.

The central rule: exclusivity is only available while a lead is *untouched*.
The moment a lead has been shared with anyone, the exclusive option is gone
(you can't promise exclusivity on a lead others already hold). Likewise once a
lead is sold exclusively, it can't be shared.

This module is the pure-logic core (no web framework) so the same rules back
the public site, the contractor portal, and any admin tooling.
"""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

# In production (Render) point this at a persistent disk, e.g. /data/leadgen.db.
DEFAULT_DB_PATH = Path(
    os.environ.get(
        "LEADGEN_DB_PATH",
        Path(__file__).resolve().parent.parent / "data" / "leadgen.db",
    )
)

# Per-trade pricing (USD) and how many contractors a shared lead may go to.
# Tune freely — these are starting points reflecting typical market values.
PRICING: Dict[str, Dict[str, Any]] = {
    # Realistic but slightly below mid-market, to be attractive to contractors
    # at launch. Tune freely once you know your lead quality / conversion.
    "roofing":    {"shared": 30, "exclusive": 75, "max_shares": 4},
    "remodeling": {"shared": 28, "exclusive": 70, "max_shares": 4},
    "_default":   {"shared": 20, "exclusive": 50, "max_shares": 4},
}


def pricing_for(trade: str) -> Dict[str, Any]:
    return PRICING.get(trade, PRICING["_default"])


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class LeadError(Exception):
    """Raised when a sale violates the shared/exclusive rules."""


@dataclass
class SaleResult:
    sale_id: int
    lead_id: int
    contractor_id: int
    kind: str            # 'shared' | 'exclusive'
    price: float


_SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at    TEXT NOT NULL,
    trade         TEXT NOT NULL,
    full_name     TEXT,
    phone         TEXT,
    email         TEXT,
    zip           TEXT,
    details       TEXT,
    source        TEXT,                 -- which ad / landing page
    consent       INTEGER NOT NULL DEFAULT 0,   -- TCPA: did they agree to be contacted
    consent_text  TEXT,                 -- exact wording they agreed to
    consent_at    TEXT,                 -- when they agreed
    sold_exclusive INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS contractors (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT NOT NULL,
    company     TEXT NOT NULL,
    email       TEXT UNIQUE,
    phone       TEXT,
    trades      TEXT,                   -- comma-separated
    service_zips TEXT,                  -- comma-separated
    balance     REAL NOT NULL DEFAULT 0,
    password_hash TEXT,
    salt          TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    token         TEXT PRIMARY KEY,
    contractor_id INTEGER NOT NULL REFERENCES contractors(id),
    created_at    TEXT NOT NULL,
    expires_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_sessions (
    token       TEXT PRIMARY KEY,
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS payments (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at        TEXT NOT NULL,
    stripe_session_id TEXT UNIQUE NOT NULL,   -- idempotency key
    contractor_id     INTEGER NOT NULL REFERENCES contractors(id),
    amount            REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS sales (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    sold_at       TEXT NOT NULL,
    lead_id       INTEGER NOT NULL REFERENCES leads(id),
    contractor_id INTEGER NOT NULL REFERENCES contractors(id),
    kind          TEXT NOT NULL,        -- 'shared' | 'exclusive'
    price         REAL NOT NULL,
    UNIQUE(lead_id, contractor_id)      -- a contractor buys a given lead once
);

CREATE TABLE IF NOT EXISTS deliveries (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    sent_at       TEXT NOT NULL,
    sale_id       INTEGER NOT NULL REFERENCES sales(id),
    contractor_id INTEGER NOT NULL REFERENCES contractors(id),
    lead_id       INTEGER NOT NULL REFERENCES leads(id),
    channel       TEXT NOT NULL,        -- 'console' | 'email' | 'sms'
    destination   TEXT,
    ok            INTEGER NOT NULL,
    error         TEXT
);
"""


class DB:
    """SQLite-backed store for leads, contractors, and sales."""

    def __init__(self, path: Path | str = DEFAULT_DB_PATH) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON;")
        self.conn.executescript(_SCHEMA)
        self.conn.commit()

    def __enter__(self) -> "DB":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.conn.close()

    # --- writes -------------------------------------------------------------

    def add_lead(
        self,
        *,
        trade: str,
        full_name: str,
        phone: str,
        email: Optional[str] = None,
        zip: Optional[str] = None,
        details: Optional[str] = None,
        source: Optional[str] = None,
        consent: bool = False,
        consent_text: Optional[str] = None,
    ) -> int:
        cur = self.conn.execute(
            """INSERT INTO leads
               (created_at, trade, full_name, phone, email, zip, details,
                source, consent, consent_text, consent_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (
                _utcnow(), trade, full_name, phone, email, zip, details, source,
                int(bool(consent)), consent_text, _utcnow() if consent else None,
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def add_contractor(
        self,
        *,
        company: str,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        trades: Optional[str] = None,
        service_zips: Optional[str] = None,
        balance: float = 0.0,
    ) -> int:
        cur = self.conn.execute(
            """INSERT INTO contractors
               (created_at, company, email, phone, trades, service_zips, balance)
               VALUES (?,?,?,?,?,?,?)""",
            (_utcnow(), company, email, phone, trades, service_zips, balance),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    # --- sale logic (the heart of the model) --------------------------------

    def lead_status(self, lead_id: int) -> Dict[str, Any]:
        """How a lead currently stands: shares used, remaining options."""
        lead = self.conn.execute(
            "SELECT * FROM leads WHERE id=?", (lead_id,)
        ).fetchone()
        if lead is None:
            raise LeadError(f"lead {lead_id} not found")
        shares = self.conn.execute(
            "SELECT COUNT(*) AS n FROM sales WHERE lead_id=? AND kind='shared'",
            (lead_id,),
        ).fetchone()["n"]
        max_shares = pricing_for(lead["trade"])["max_shares"]
        sold_exclusive = bool(lead["sold_exclusive"])
        return {
            "trade": lead["trade"],
            "sold_exclusive": sold_exclusive,
            "shares_sold": shares,
            "max_shares": max_shares,
            # Exclusive only while completely untouched.
            "exclusive_available": (not sold_exclusive) and shares == 0,
            "shared_available": (not sold_exclusive) and shares < max_shares,
        }

    def buy(self, lead_id: int, contractor_id: int, kind: str) -> SaleResult:
        """Sell a lead to a contractor as 'shared' or 'exclusive'.

        Enforces: no exclusive once shared; no shares once exclusive; shared cap;
        and one purchase of a given lead per contractor.
        """
        if kind not in ("shared", "exclusive"):
            raise LeadError("kind must be 'shared' or 'exclusive'")

        st = self.lead_status(lead_id)
        price_cfg = pricing_for(st["trade"])

        if st["sold_exclusive"]:
            raise LeadError("lead already sold exclusively")

        already = self.conn.execute(
            "SELECT 1 FROM sales WHERE lead_id=? AND contractor_id=?",
            (lead_id, contractor_id),
        ).fetchone()
        if already:
            raise LeadError("contractor already bought this lead")

        if kind == "exclusive":
            if not st["exclusive_available"]:
                raise LeadError(
                    f"exclusive unavailable — already shared with "
                    f"{st['shares_sold']} contractor(s)"
                )
            price = float(price_cfg["exclusive"])
        else:  # shared
            if not st["shared_available"]:
                raise LeadError("shared slots are full")
            price = float(price_cfg["shared"])

        cur = self.conn.execute(
            "INSERT INTO sales (sold_at, lead_id, contractor_id, kind, price) "
            "VALUES (?,?,?,?,?)",
            (_utcnow(), lead_id, contractor_id, kind, price),
        )
        if kind == "exclusive":
            self.conn.execute(
                "UPDATE leads SET sold_exclusive=1 WHERE id=?", (lead_id,)
            )
        self.conn.commit()
        return SaleResult(int(cur.lastrowid), lead_id, contractor_id, kind, price)

    # --- reads --------------------------------------------------------------

    def available_leads(self, *, trade: Optional[str] = None) -> List[Dict[str, Any]]:
        """Leads that still have at least one buying option open."""
        rows = self.conn.execute("SELECT * FROM leads ORDER BY created_at DESC").fetchall()
        out = []
        for r in rows:
            if trade and r["trade"] != trade:
                continue
            st = self.lead_status(r["id"])
            if st["exclusive_available"] or st["shared_available"]:
                d = dict(r)
                d.update(st)
                out.append(d)
        return out

    def revenue(self) -> float:
        row = self.conn.execute("SELECT COALESCE(SUM(price),0) AS r FROM sales").fetchone()
        return float(row["r"])

    # --- admin (owner) sessions + dashboard --------------------------------

    def create_admin_session(self, *, days: int = 7) -> str:
        from datetime import timedelta

        from leadgen.auth import new_token

        token = new_token()
        now = datetime.now(timezone.utc)
        self.conn.execute(
            "INSERT INTO admin_sessions (token, created_at, expires_at) VALUES (?,?,?)",
            (token, now.isoformat(timespec="seconds"),
             (now + timedelta(days=days)).isoformat(timespec="seconds")),
        )
        self.conn.commit()
        return token

    def admin_session_valid(self, token: str) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM admin_sessions WHERE token=? AND expires_at > ?",
            (token, _utcnow()),
        ).fetchone() is not None

    def admin_overview(self) -> Dict[str, Any]:
        c = self.conn
        totals = {
            "leads": c.execute("SELECT COUNT(*) AS n FROM leads").fetchone()["n"],
            "contractors": c.execute("SELECT COUNT(*) AS n FROM contractors").fetchone()["n"],
            "sales": c.execute("SELECT COUNT(*) AS n FROM sales").fetchone()["n"],
            "revenue": self.revenue(),
        }
        leads = [dict(r) for r in c.execute(
            """SELECT l.id, l.created_at, l.trade, l.full_name, l.phone, l.email,
                      l.zip, l.details, l.sold_exclusive,
                      (SELECT COUNT(*) FROM sales s WHERE s.lead_id=l.id) AS times_sold
               FROM leads l ORDER BY l.created_at DESC LIMIT 200""")]
        contractors = [dict(r) for r in c.execute(
            "SELECT id, company, email, phone, balance, created_at FROM contractors "
            "ORDER BY created_at DESC")]
        sales = [dict(r) for r in c.execute(
            """SELECT s.sold_at, s.kind, s.price, co.company, l.full_name
               FROM sales s JOIN contractors co ON co.id=s.contractor_id
               JOIN leads l ON l.id=s.lead_id ORDER BY s.sold_at DESC LIMIT 50""")]
        return {"totals": totals, "leads": leads, "contractors": contractors, "sales": sales}

    def get_contractor(self, contractor_id: int) -> Optional[Dict[str, Any]]:
        row = self.conn.execute(
            "SELECT * FROM contractors WHERE id=?", (contractor_id,)
        ).fetchone()
        return dict(row) if row else None

    # --- accounts & sessions ------------------------------------------------

    def signup(
        self,
        *,
        company: str,
        email: str,
        password: str,
        phone: Optional[str] = None,
        trades: Optional[str] = None,
        service_zips: Optional[str] = None,
        starter_credit: float = 0.0,
    ) -> int:
        """Create a contractor account. Raises LeadError if the email is taken."""
        from leadgen.auth import hash_password

        if self.conn.execute(
            "SELECT 1 FROM contractors WHERE email=?", (email,)
        ).fetchone():
            raise LeadError("an account with that email already exists")
        salt, pwhash = hash_password(password)
        cur = self.conn.execute(
            """INSERT INTO contractors
               (created_at, company, email, phone, trades, service_zips,
                balance, password_hash, salt)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (_utcnow(), company, email, phone, trades, service_zips,
             float(starter_credit), pwhash, salt),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def authenticate(self, email: str, password: str) -> Optional[Dict[str, Any]]:
        from leadgen.auth import verify_password

        row = self.conn.execute(
            "SELECT * FROM contractors WHERE email=?", (email,)
        ).fetchone()
        if row and verify_password(password, row["salt"], row["password_hash"]):
            return dict(row)
        return None

    def create_session(self, contractor_id: int, *, days: int = 30) -> str:
        from datetime import timedelta

        from leadgen.auth import new_token

        token = new_token()
        now = datetime.now(timezone.utc)
        self.conn.execute(
            "INSERT INTO sessions (token, contractor_id, created_at, expires_at) "
            "VALUES (?,?,?,?)",
            (token, contractor_id, now.isoformat(timespec="seconds"),
             (now + timedelta(days=days)).isoformat(timespec="seconds")),
        )
        self.conn.commit()
        return token

    def contractor_by_token(self, token: str) -> Optional[Dict[str, Any]]:
        row = self.conn.execute(
            """SELECT c.* FROM sessions s JOIN contractors c ON c.id = s.contractor_id
               WHERE s.token=? AND s.expires_at > ?""",
            (token, _utcnow()),
        ).fetchone()
        return dict(row) if row else None

    def delete_session(self, token: str) -> None:
        self.conn.execute("DELETE FROM sessions WHERE token=?", (token,))
        self.conn.commit()

    def payment_exists(self, stripe_session_id: str) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM payments WHERE stripe_session_id=?", (stripe_session_id,)
        ).fetchone() is not None

    def record_payment(
        self, *, stripe_session_id: str, contractor_id: int, amount: float
    ) -> None:
        self.conn.execute(
            "INSERT INTO payments (created_at, stripe_session_id, contractor_id, amount) "
            "VALUES (?,?,?,?)",
            (_utcnow(), stripe_session_id, contractor_id, float(amount)),
        )
        self.conn.commit()

    def adjust_balance(self, contractor_id: int, delta: float) -> float:
        self.conn.execute(
            "UPDATE contractors SET balance = balance + ? WHERE id=?",
            (float(delta), contractor_id),
        )
        self.conn.commit()
        row = self.conn.execute(
            "SELECT balance FROM contractors WHERE id=?", (contractor_id,)
        ).fetchone()
        return float(row["balance"])

    def purchases_for(self, contractor_id: int) -> List[Dict[str, Any]]:
        """Leads this contractor has bought, with full contact (they own them)."""
        rows = self.conn.execute(
            """SELECT s.sold_at, s.kind, s.price,
                      l.trade, l.full_name, l.phone, l.email, l.zip, l.details
               FROM sales s JOIN leads l ON l.id = s.lead_id
               WHERE s.contractor_id=? ORDER BY s.sold_at DESC""",
            (contractor_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def record_delivery(
        self,
        *,
        sale_id: int,
        contractor_id: int,
        lead_id: int,
        channel: str,
        destination: Optional[str],
        ok: bool,
        error: Optional[str] = None,
    ) -> int:
        cur = self.conn.execute(
            """INSERT INTO deliveries
               (sent_at, sale_id, contractor_id, lead_id, channel, destination, ok, error)
               VALUES (?,?,?,?,?,?,?,?)""",
            (_utcnow(), sale_id, contractor_id, lead_id, channel, destination,
             int(bool(ok)), error),
        )
        self.conn.commit()
        return int(cur.lastrowid)

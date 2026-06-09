# LeadGen — Homeowner Lead Marketplace

A lead-generation business: capture homeowner project requests (e.g. "free
roofing quote in Denver") via landing pages + paid ads, then sell those leads to
contractors. **Separate from the `Scraper` project** (which profiles contractors
and is left intact).

## The model

Homeowners submit quote requests. Contractors buy them two ways:

- **Shared** — sold to up to 4 contractors at a lower price; they compete on
  speed-to-contact.
- **Exclusive** — sold to one contractor at a premium; nobody else gets it.

Core rule: **exclusivity is only sellable while a lead is untouched.** Once a
lead is shared with anyone, the exclusive option is gone; once sold exclusively,
it can't be shared. Pricing is per-trade (see `PRICING` in `leadgen/models.py`).

## Status

- ✅ Core data model + shared/exclusive sale logic (`leadgen/models.py`) — built
  and tested (every rule + edge case).
- ⬜ Public landing page + lead-capture form (with TCPA consent).
- ⬜ Contractor portal (browse/buy leads, instant delivery).
- ⬜ Admin view, payments, ad integration.

## Compliance note

Homeowner leads must be **consented** — the capture form records the exact
consent wording and timestamp (TCPA). Only contact leads that opted in.

## Layout

```
LeadGen/
├── leadgen/
│   └── models.py     # DB + lead/contractor/sale logic (tested)
├── data/             # SQLite lives here
└── README.md
```

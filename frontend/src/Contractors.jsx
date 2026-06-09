import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  getLeads, buyLead, topup, getPurchases,
  getBillingConfig, checkout, getMe,
} from './api.js'

function timeAgo(iso) {
  const mins = Math.max(0, Math.round((Date.now() - new Date(iso)) / 60000))
  if (mins < 60) return `${mins}m ago`
  const h = Math.round(mins / 60)
  return h < 24 ? `${h}h ago` : `${Math.round(h / 24)}d ago`
}

export default function Contractors({ me, setMe }) {
  const [leads, setLeads] = useState([])
  const [bought, setBought] = useState({})
  const [purchases, setPurchases] = useState([])
  const [billing, setBilling] = useState({ configured: false, packages: [100, 250, 500] })
  const [notice, setNotice] = useState('')
  const [err, setErr] = useState('')
  const [params, setParams] = useSearchParams()

  async function refresh() {
    setLeads(await getLeads('roofing'))
    if (me) getPurchases().then(setPurchases).catch(() => {})
  }

  useEffect(() => { getBillingConfig().then(setBilling).catch(() => {}) }, [])
  useEffect(() => { refresh() }, [me])

  // Handle return from Stripe Checkout.
  useEffect(() => {
    if (!me) return
    if (params.get('paid')) {
      setNotice('✅ Payment received — updating your balance…')
      let tries = 0
      const poll = setInterval(async () => {
        tries++
        try { const fresh = await getMe(); setMe(fresh) } catch { /* ignore */ }
        if (tries >= 4) { clearInterval(poll); setNotice('') }
      }, 1500)
      params.delete('paid'); setParams(params, { replace: true })
      return () => clearInterval(poll)
    }
    if (params.get('canceled')) {
      setNotice('Checkout canceled — no charge made.')
      params.delete('canceled'); setParams(params, { replace: true })
    }
  }, [me]) // eslint-disable-line

  if (!me) {
    return (
      <main className="portal">
        <div className="gate">
          <h1>Contractor Portal</h1>
          <p>Log in or create an account to view and buy Denver roofing leads.</p>
          <Link to="/login" className="cta">Log in / Sign up →</Link>
        </div>
      </main>
    )
  }

  async function addCredit(amount) {
    setErr('')
    try {
      if (billing.configured) {
        const { url } = await checkout(amount)
        window.location.href = url // off to Stripe's hosted checkout
      } else {
        const { balance } = await topup(amount)
        setMe({ ...me, balance })
      }
    } catch (e) {
      setErr(e.message)
    }
  }

  async function purchase(leadId, kind) {
    setErr('')
    try {
      const res = await buyLead(leadId, kind)
      setBought({ ...bought, [leadId]: res })
      setMe({ ...me, balance: res.balance })
      refresh()
    } catch (e) {
      if (e.status === 401) { setMe(null); return }
      setErr(e.message)
    }
  }

  const amounts = billing.configured ? billing.packages : [100]

  return (
    <main className="portal">
      {notice && <div className="notice">{notice}</div>}

      <div className="balance-bar">
        <div>
          <span className="bal-label">Balance</span>
          <span className="bal-amt">${me.balance?.toFixed(0)}</span>
        </div>
        <div className="credit-btns">
          {amounts.map((a) => (
            <button key={a} className="ghost" onClick={() => addCredit(a)}>
              {billing.configured ? `Add $${a}` : `+ $${a} demo`}
            </button>
          ))}
        </div>
        <button className="ghost" onClick={refresh}>↻</button>
      </div>
      {!billing.configured && (
        <p className="fineprint">Demo credit (Stripe not configured). Add keys to enable real checkout.</p>
      )}

      <h1>Available Denver Roofing Leads</h1>
      {err && <p className="err">{err}</p>}
      {leads.length === 0 && (
        <p className="empty">No leads available. Submit one on the “Get Quotes” page to test.</p>
      )}

      <div className="lead-grid">
        {leads.map((l) => {
          const win = bought[l.id]
          return (
            <div className="lead-card" key={l.id}>
              <div className="lead-top">
                <span className="badge">{l.trade}</span>
                <span className="age">{timeAgo(l.created_at)}</span>
              </div>
              <p className="lead-detail">{l.details || 'Roofing project'}</p>
              <p className="lead-zip">📍 ZIP {l.zip || '—'}</p>
              <p className="shares">Shared: {l.shares_sold}/{l.max_shares} sold</p>

              {win ? (
                <div className="unlocked">
                  <strong>Unlocked ({win.sale.kind}) — ${win.sale.price}</strong>
                  <div>{win.contact.full_name}</div>
                  <div>📞 {win.contact.phone}</div>
                  {win.contact.email && <div>✉️ {win.contact.email}</div>}
                  {win.delivery && (
                    <div className="delivered">
                      {win.delivery.ok
                        ? `📨 Sent to ${win.delivery.destination} (${win.delivery.channel})`
                        : `⚠️ Delivery pending: ${win.delivery.error}`}
                    </div>
                  )}
                </div>
              ) : (
                <div className="buy-row">
                  {l.shared_available && (
                    <button onClick={() => purchase(l.id, 'shared')}>
                      Buy Shared ${l.shared_price}
                    </button>
                  )}
                  {l.exclusive_available && (
                    <button className="excl" onClick={() => purchase(l.id, 'exclusive')}>
                      Buy Exclusive ${l.exclusive_price}
                    </button>
                  )}
                </div>
              )}
            </div>
          )
        })}
      </div>

      {purchases.length > 0 && (
        <section className="purchases">
          <h2>Your purchased leads ({purchases.length})</h2>
          <div className="lead-grid">
            {purchases.map((p, i) => (
              <div className="lead-card owned" key={i}>
                <div className="lead-top">
                  <span className="badge">{p.kind}</span>
                  <span className="age">${p.price}</span>
                </div>
                <p className="lead-detail">{p.full_name}</p>
                <div>📞 {p.phone}</div>
                {p.email && <div>✉️ {p.email}</div>}
                <p className="lead-zip">{p.details} · ZIP {p.zip}</p>
              </div>
            ))}
          </div>
        </section>
      )}
    </main>
  )
}

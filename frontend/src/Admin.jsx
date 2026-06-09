import { useEffect, useState } from 'react'
import { adminLogin, getAdminOverview, isAdmin, adminLogout } from './api.js'

export default function Admin() {
  const [authed, setAuthed] = useState(isAdmin())
  const [pw, setPw] = useState('')
  const [err, setErr] = useState('')
  const [data, setData] = useState(null)

  useEffect(() => {
    if (authed) {
      getAdminOverview()
        .then(setData)
        .catch((e) => { if (e.status === 401) { adminLogout(); setAuthed(false) } })
    }
  }, [authed])

  async function onLogin(e) {
    e.preventDefault()
    setErr('')
    try { await adminLogin(pw); setAuthed(true) } catch (e2) { setErr(e2.message) }
  }

  if (!authed) {
    return (
      <main className="hero" style={{ gridTemplateColumns: '1fr', maxWidth: 420 }}>
        <form className="card" onSubmit={onLogin}>
          <h2>Owner login</h2>
          <label>Password
            <input type="password" value={pw} onChange={(e) => setPw(e.target.value)} autoFocus />
          </label>
          {err && <p className="err">{err}</p>}
          <button>Log in</button>
        </form>
      </main>
    )
  }

  if (!data) return <main className="portal"><p>Loading…</p></main>

  const t = data.totals
  return (
    <main className="portal admin">
      <div className="admin-head">
        <h1>Owner Dashboard</h1>
        <button className="ghost" onClick={() => { adminLogout(); setAuthed(false) }}>Log out</button>
      </div>

      <div className="stat-grid">
        <div className="stat"><span>Total leads</span><strong>{t.leads}</strong></div>
        <div className="stat"><span>Contractors</span><strong>{t.contractors}</strong></div>
        <div className="stat"><span>Leads sold</span><strong>{t.sales}</strong></div>
        <div className="stat"><span>Revenue</span><strong>${t.revenue.toFixed(0)}</strong></div>
      </div>

      <h2>Recent sales ({data.sales.length})</h2>
      <table className="admin-table">
        <thead><tr><th>When</th><th>Kind</th><th>$</th><th>Contractor</th><th>Lead</th></tr></thead>
        <tbody>
          {data.sales.map((s, i) => (
            <tr key={i}>
              <td>{new Date(s.sold_at).toLocaleString()}</td>
              <td>{s.kind}</td><td>${s.price}</td><td>{s.company}</td><td>{s.full_name}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <h2>Leads ({data.leads.length})</h2>
      <table className="admin-table">
        <thead><tr><th>When</th><th>Trade</th><th>Name</th><th>Phone</th><th>ZIP</th><th>Project</th><th>Sold</th></tr></thead>
        <tbody>
          {data.leads.map((l) => (
            <tr key={l.id}>
              <td>{new Date(l.created_at).toLocaleDateString()}</td>
              <td>{l.trade}</td><td>{l.full_name}</td><td>{l.phone}</td><td>{l.zip}</td>
              <td>{l.details}</td>
              <td>{l.sold_exclusive ? 'exclusive' : `${l.times_sold}× shared`}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <h2>Contractors ({data.contractors.length})</h2>
      <table className="admin-table">
        <thead><tr><th>Company</th><th>Email</th><th>Phone</th><th>Balance</th></tr></thead>
        <tbody>
          {data.contractors.map((c) => (
            <tr key={c.id}>
              <td>{c.company}</td><td>{c.email}</td><td>{c.phone}</td><td>${c.balance?.toFixed(0)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </main>
  )
}

// Client for the LeadGen FastAPI backend, with token auth.
// Dev: the API runs on :8000 (Vite serves the UI on :5173), so target that host
// (works for localhost and LAN/phone). Production: the backend serves the built
// UI on the same origin, so use relative URLs.
const BASE = import.meta.env.DEV ? `http://${window.location.hostname}:8000` : ''
const TOKEN_KEY = 'leadgen_token'

export const getToken = () => localStorage.getItem(TOKEN_KEY)
export const setToken = (t) =>
  t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY)
export const isLoggedIn = () => !!getToken()

async function req(path, { method = 'GET', body, auth = false } = {}) {
  const headers = { 'Content-Type': 'application/json' }
  if (auth) {
    const t = getToken()
    if (t) headers.Authorization = `Bearer ${t}`
  }
  const res = await fetch(BASE + path, {
    method,
    headers,
    body: body ? JSON.stringify(body) : undefined,
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    const err = new Error(data.detail || 'request failed')
    err.status = res.status
    throw err
  }
  return data
}

// Public config (Turnstile site key, etc.)
export const getConfig = () => req('/api/config')

// Homeowner
export const submitLead = (lead) => req('/api/leads', { method: 'POST', body: lead })

// Contractor (public browse, authed actions)
export const getLeads = (trade) =>
  req(`/api/leads${trade ? `?trade=${encodeURIComponent(trade)}` : ''}`)
export const buyLead = (leadId, kind) =>
  req(`/api/leads/${leadId}/buy`, { method: 'POST', body: { kind }, auth: true })

// Auth / account
export async function signup(payload) {
  const d = await req('/api/auth/signup', { method: 'POST', body: payload })
  setToken(d.token)
  return d.contractor
}
export async function login(email, password) {
  const d = await req('/api/auth/login', { method: 'POST', body: { email, password } })
  setToken(d.token)
  return d.contractor
}
export async function logout() {
  try { await req('/api/auth/logout', { method: 'POST', auth: true }) } catch { /* ignore */ }
  setToken(null)
}
export const getMe = () => req('/api/auth/me', { auth: true })
export const topup = (amount) =>
  req('/api/me/topup', { method: 'POST', body: { amount }, auth: true })
export const getPurchases = () => req('/api/me/purchases', { auth: true })

// Billing (Stripe)
export const getBillingConfig = () => req('/api/billing/config')
export const checkout = (amount) =>
  req('/api/billing/checkout', { method: 'POST', body: { amount }, auth: true })

// Admin (owner-only)
const ADMIN_KEY = 'leadgen_admin_token'
export const isAdmin = () => !!localStorage.getItem(ADMIN_KEY)
export const adminLogout = () => localStorage.removeItem(ADMIN_KEY)
async function adminReq(path, { method = 'GET', body } = {}) {
  const headers = { 'Content-Type': 'application/json' }
  const t = localStorage.getItem(ADMIN_KEY)
  if (t) headers.Authorization = `Bearer ${t}`
  const res = await fetch(BASE + path, {
    method, headers, body: body ? JSON.stringify(body) : undefined,
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) { const e = new Error(data.detail || 'request failed'); e.status = res.status; throw e }
  return data
}
export async function adminLogin(password) {
  const d = await adminReq('/api/admin/login', { method: 'POST', body: { password } })
  localStorage.setItem(ADMIN_KEY, d.token)
  return true
}
export const getAdminOverview = () => adminReq('/api/admin/overview')

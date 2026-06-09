import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { login, signup } from './api.js'

export default function Auth({ onAuthed }) {
  const [mode, setMode] = useState('login') // 'login' | 'signup'
  const [form, setForm] = useState({ company: '', email: '', password: '', phone: '' })
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const nav = useNavigate()
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value })

  async function onSubmit(e) {
    e.preventDefault()
    setErr(''); setBusy(true)
    try {
      const contractor =
        mode === 'signup'
          ? await signup(form)
          : await login(form.email, form.password)
      onAuthed(contractor)
      nav('/contractors')
    } catch (e2) {
      setErr(e2.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="hero" style={{ gridTemplateColumns: '1fr', maxWidth: 460 }}>
      <form className="card" onSubmit={onSubmit}>
        <h2>{mode === 'signup' ? 'Create contractor account' : 'Contractor log in'}</h2>
        {mode === 'signup' && (
          <>
            <label>Company
              <input required value={form.company} onChange={set('company')} placeholder="AAA Roofing" />
            </label>
            <label>Phone (for SMS lead delivery)
              <input value={form.phone} onChange={set('phone')} placeholder="(720) 555-0000" />
            </label>
          </>
        )}
        <label>Email
          <input required type="email" value={form.email} onChange={set('email')} placeholder="you@company.com" />
        </label>
        <label>Password
          <input required type="password" value={form.password} onChange={set('password')} placeholder="••••••••" />
        </label>
        {err && <p className="err">{err}</p>}
        <button disabled={busy}>
          {busy ? '…' : mode === 'signup' ? 'Sign up' : 'Log in'}
        </button>
        <p className="switch">
          {mode === 'signup' ? 'Already have an account?' : 'New here?'}{' '}
          <a onClick={() => { setMode(mode === 'signup' ? 'login' : 'signup'); setErr('') }}>
            {mode === 'signup' ? 'Log in' : 'Create an account'}
          </a>
        </p>
        {mode === 'signup' && (
          <p className="fineprint">New accounts get $100 in demo credit to try buying leads.</p>
        )}
      </form>
    </main>
  )
}

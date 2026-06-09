import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { submitLead, getConfig } from './api.js'

const CONSENT_TEXT =
  'By submitting, I agree to be contacted by up to 4 local roofing contractors ' +
  'and 5280 Roof Quotes at the phone and email I provided — including by ' +
  'autodialed calls and texts. Consent is not a condition of any purchase.'

const PROJECTS = [
  'Roof replacement',
  'Roof repair',
  'New roof (new construction)',
  'Storm / hail damage',
  'Inspection / estimate',
]

export default function Landing() {
  const [form, setForm] = useState({
    full_name: '', phone: '', email: '', zip: '', details: PROJECTS[0],
    company_url: '', // honeypot — stays empty for real users
  })
  const [consent, setConsent] = useState(false)
  const [status, setStatus] = useState('idle')
  const [error, setError] = useState('')

  // Turnstile (low-friction bot check)
  const [siteKey, setSiteKey] = useState('')
  const [token, setToken] = useState('')
  const tsRef = useRef(null)
  const widgetId = useRef(null)

  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value })

  useEffect(() => {
    getConfig().then((c) => setSiteKey(c.turnstile_site_key)).catch(() => {})
  }, [])

  useEffect(() => {
    if (!siteKey) return
    let cancelled = false
    const render = () => {
      if (cancelled) return
      if (window.turnstile && tsRef.current && widgetId.current === null) {
        widgetId.current = window.turnstile.render(tsRef.current, {
          sitekey: siteKey,
          callback: (t) => setToken(t),
          'error-callback': () => setToken(''),
          'expired-callback': () => setToken(''),
        })
      } else if (!window.turnstile) {
        setTimeout(render, 200)
      }
    }
    render()
    return () => { cancelled = true }
  }, [siteKey])

  async function onSubmit(e) {
    e.preventDefault()
    setError('')
    if (!consent) { setError('Please agree to be contacted to continue.'); return }
    if (siteKey && !token) { setError('Please complete the verification check.'); return }
    setStatus('sending')
    try {
      await submitLead({
        trade: 'roofing',
        ...form,
        source: 'denver-landing',
        consent: true,
        consent_text: CONSENT_TEXT,
        captcha_token: token,
      })
      setStatus('done')
    } catch (err) {
      setError(err.message)
      setStatus('error')
      if (window.turnstile && widgetId.current !== null) {
        window.turnstile.reset(widgetId.current)
        setToken('')
      }
    }
  }

  if (status === 'done') {
    return (
      <main className="hero">
        <div className="card thanks">
          <div className="check">✓</div>
          <h1>You're all set!</h1>
          <p>
            Up to 4 vetted Denver roofers will reach out shortly with free
            quotes. Keep your phone handy — the fastest responders usually have
            the best availability.
          </p>
        </div>
      </main>
    )
  }

  return (
    <main className="hero hero-landing">
      <div className="hero-intro">
        <p className="eyebrow">DENVER, COLORADO</p>
        <h1>Get 3+ Free Roofing Quotes From Trusted Local Pros</h1>
      </div>
      <div className="hero-copy">
        <ul className="benefits">
          <li>✓ Compare vetted Denver-area roofers side by side</li>
          <li>✓ 100% free, no obligation</li>
          <li>✓ Takes under 60 seconds</li>
        </ul>
        <p className="trust">Join thousands of Denver homeowners who found their roofer here.</p>
      </div>

      <form className="card" onSubmit={onSubmit}>
        <h2>Start your free quote</h2>
        <label>Full name
          <input required value={form.full_name} onChange={set('full_name')} placeholder="Jane Smith" />
        </label>
        <label>Phone
          <input required type="tel" value={form.phone} onChange={set('phone')} placeholder="(303) 555-0123" />
        </label>
        <label>Email
          <input type="email" value={form.email} onChange={set('email')} placeholder="jane@email.com" />
        </label>
        <label>ZIP code
          <input required value={form.zip} onChange={set('zip')} placeholder="80202" />
        </label>
        <label>Project type
          <select value={form.details} onChange={set('details')}>
            {PROJECTS.map((p) => <option key={p}>{p}</option>)}
          </select>
        </label>

        {/* Honeypot — hidden from real users; bots that fill it are rejected */}
        <input
          type="text" name="company_url" tabIndex="-1" autoComplete="off"
          aria-hidden="true" value={form.company_url} onChange={set('company_url')}
          style={{ position: 'absolute', left: '-9999px', width: 1, height: 1, opacity: 0 }}
        />

        <label className="consent">
          <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
          <span>{CONSENT_TEXT}</span>
        </label>
        <p className="privacy-link">
          See our <Link to="/privacy">Privacy Policy</Link>.
        </p>

        {siteKey && <div className="turnstile" ref={tsRef}></div>}

        {error && <p className="err">{error}</p>}
        <button disabled={status === 'sending'}>
          {status === 'sending' ? 'Sending…' : 'Get My Free Quotes →'}
        </button>
      </form>
    </main>
  )
}

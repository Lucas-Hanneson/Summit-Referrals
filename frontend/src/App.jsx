import { useEffect, useState } from 'react'
import { Routes, Route, Link, useLocation } from 'react-router-dom'
import Landing from './Landing.jsx'
import Contractors from './Contractors.jsx'
import Auth from './Auth.jsx'
import Privacy from './Privacy.jsx'
import Admin from './Admin.jsx'
import { getMe, logout, isLoggedIn } from './api.js'

function App() {
  const loc = useLocation()
  const [me, setMe] = useState(null)

  useEffect(() => {
    if (isLoggedIn()) getMe().then(setMe).catch(() => setMe(null))
  }, [])

  async function doLogout() {
    await logout()
    setMe(null)
  }

  return (
    <>
      <header className="topbar">
        <Link to="/" className="brand">5280 <span>Roof Quotes</span></Link>
        <nav>
          <Link to="/" className={loc.pathname === '/' ? 'active' : ''}>Get Quotes</Link>
          <Link to="/contractors" className={loc.pathname === '/contractors' ? 'active' : ''}>
            Contractor Portal
          </Link>
          {me ? (
            <span className="account">
              <span className="bal">${me.balance?.toFixed(0)}</span>
              <span className="who">{me.company}</span>
              <a onClick={doLogout} className="logout">Log out</a>
            </span>
          ) : (
            <Link to="/login" className={loc.pathname === '/login' ? 'active' : ''}>Log in</Link>
          )}
        </nav>
      </header>
      <Routes>
        <Route path="/" element={<Landing />} />
        <Route path="/login" element={<Auth onAuthed={setMe} />} />
        <Route path="/contractors" element={<Contractors me={me} setMe={setMe} />} />
        <Route path="/privacy" element={<Privacy />} />
        <Route path="/admin" element={<Admin />} />
      </Routes>

      <footer className="footer">
        <span>© {new Date().getFullYear()} 5280 Roof Quotes — a Summit Referrals company</span>
        <Link to="/privacy">Privacy Policy</Link>
      </footer>
    </>
  )
}

export default App

import { Route, Routes, NavLink, useLocation } from 'react-router-dom'
import { useCallback, useEffect, useState } from 'react'
import { HealthContext, useApiHealth } from './health.js'
import { ProfileContext, permissionCheck, readProfile, storeProfile } from './profile.js'
import { AccessDenied, api } from './api.js'
import Home from './pages/Home.jsx'
import Analyze from './pages/Analyze.jsx'
import Result from './pages/Result.jsx'
import History from './pages/History.jsx'
import Lab from './pages/Lab.jsx'
import AccessKeyForm from './components/AccessKeyForm.jsx'
import Login from './components/Login.jsx'

// Sesión con cuenta (solo modo cognito). status: checking | in | out | error
function useSession(enabled) {
  const [state, setState] = useState({ status: 'checking', account: null })
  const refresh = useCallback(() => {
    api.session().then((account) => setState({ status: 'in', account }))
      .catch((e) => setState({ status: e instanceof AccessDenied ? 'out' : 'error', account: null, error: e.message }))
  }, [])
  useEffect(() => { if (enabled) refresh() }, [enabled, refresh])
  useEffect(() => {
    if (!enabled) return undefined
    const expired = () => setState((s) => (s.status === 'in' ? { status: 'out', account: null, expired: true } : s))
    window.addEventListener('nawia-401', expired)
    return () => window.removeEventListener('nawia-401', expired)
  }, [enabled])
  const signIn = useCallback((account) => setState({ status: 'in', account }), [])
  return { ...state, signIn }
}

// Cierra la sesión en el servidor (borra la cookie) y vuelve al inicio limpio.
async function logout() {
  await api.endSession().catch(() => {})
  window.location.assign('/')
}

export default function App() {
  const health = useApiHealth()
  const [typedName, updateName] = useState(readProfile)
  const { pathname } = useLocation()
  const auth = health.auth
  const cognito = auth?.mode === 'cognito'
  const session = useSession(cognito)
  const account = cognito ? session.account : null
  const name = cognito ? account?.name || '' : typedName
  const can = permissionCheck(account)
  const profile = { name, account, can, setName: (value) => updateName(storeProfile(value)), logout: cognito ? logout : null }

  let content
  if (health.status === 'checking' || (cognito && session.status === 'checking')) content = <p className="muted">Conectando…</p>
  else if (cognito && session.status !== 'in') content = <Login lab={auth.lab} expired={session.expired} error={session.status === 'error' ? session.error : ''} onLoggedIn={session.signIn} />
  else if (!name) content = <Home />
  else content = <Routes>
    <Route path="/" element={<Home />} />
    <Route path="/analizar" element={can('analizar') ? <Analyze /> : <Home />} />
    <Route path="/resultado/:id" element={<Result />} />
    <Route path="/historial" element={<History />} />
    <Route path="/laboratorio" element={account && can('administrar') ? <Lab /> : <Home />} />
    <Route path="*" element={<Home />} />
  </Routes>

  return (
    <ProfileContext.Provider value={profile}>
      <HealthContext.Provider value={health}>
        <header><div className="bar">
          <NavLink to="/" className="brand" aria-label="ÑawIA, inicio">
            <img src="/brand/nawia-horizontal.png" alt="ÑawIA · Conteo de UFC" />
          </NavLink>
          {(account || (!cognito && (name || pathname !== '/'))) && <nav className="nav" aria-label="Navegación principal">
            <NavLink to="/" end>Inicio</NavLink>
            {can('analizar') && <NavLink to="/analizar">Nueva placa</NavLink>}
            <NavLink to="/historial">Historial</NavLink>
            {account && can('administrar') && <NavLink to="/laboratorio">Laboratorio</NavLink>}
          </nav>}
          {account && <div className="account">
            <span><b>{account.name}</b><small>{(account.role_names || []).join(', ')}</small></span>
            <button type="button" onClick={profile.logout}>Cerrar sesión</button>
          </div>}
          <div className="unalm-brand">
            <img src="/brand/crest.png" alt="Escudo de la UNALM" />
            <div><b>UNALM <span className="brand-app">ÑawIA</span></b><small>Universidad Nacional Agraria La Molina</small><small>Facultad de Agronomía</small></div>
          </div>
        </div></header>
        <main>
          {health.status === 'denied' && <AccessKeyForm />}
          {content}
        </main>
        <footer>ÑawIA · Conteo de colonias con inteligencia artificial · UNALM</footer>
      </HealthContext.Provider>
    </ProfileContext.Provider>
  )
}

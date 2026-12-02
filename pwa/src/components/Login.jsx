import { useState } from 'react'
import { api } from '../api.js'
import { Icon } from '../icons.jsx'
import PetriMascot from './PetriMascot.jsx'

const POLICY = 'Al menos 8 caracteres, con mayúscula, minúscula y número.'
export function passwordProblem(password, repeat) {
  if (password.length < 8 || !/[A-Z]/.test(password) || !/[a-z]/.test(password) || !/\d/.test(password)) return POLICY
  if (password !== repeat) return 'Las contraseñas no coinciden.'
  return ''
}

// Ingreso con cuenta (modo cognito) en la propia pantalla de ÑawIA. Pasos: entrar, crear contraseña (primera vez),
// pedir código (olvidé mi contraseña) y cambiarla con el código. La contraseña va al servidor por HTTPS y de ahí a Cognito.
export default function Login({ lab, expired = false, error = '', onLoggedIn }) {
  const [step, setStep] = useState('entrar')
  const [form, setForm] = useState({ email: '', password: '', next: '', repeat: '', code: '' })
  const [session, setSession] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState({ text: expired ? 'Tu sesión terminó. Vuelve a entrar.' : error, bad: !!error })
  const set = (patch) => setForm((f) => ({ ...f, ...patch }))
  const go = (next, text = '', bad = false) => { setStep(next); setMessage({ text, bad }) }

  async function run(action) {
    setBusy(true); setMessage({ text: '' })
    try { await action() } catch (e) { setMessage({ text: e.message, bad: true }) } finally { setBusy(false) }
  }
  const finish = (r) => {
    if (r.challenge === 'nueva_contrasena') { setSession(r.session); set({ next: '', repeat: '' }); go('nueva', 'Es tu primera vez: crea tu contraseña.') }
    else onLoggedIn(r)
  }
  const submit = (e) => {
    e.preventDefault()
    const email = form.email.trim()
    if (step === 'entrar') return run(async () => finish(await api.login(email, form.password)))
    if (step === 'nueva' || step === 'codigo') {
      const problem = passwordProblem(form.next, form.repeat)
      if (problem) return setMessage({ text: problem, bad: true })
      if (step === 'nueva') return run(async () => finish(await api.newPassword(email, session, form.next)))
      return run(async () => { await api.resetPassword(email, form.code.trim(), form.next); set({ password: '' }); go('entrar', 'Contraseña cambiada. Entra con la nueva.') })
    }
    return run(async () => { await api.forgotPassword(email); go('codigo', 'Si el correo tiene cuenta, te llegó un código.') })
  }

  const titles = { entrar: 'Inicia sesión', nueva: 'Crea tu contraseña', olvido: 'Recupera tu contraseña', codigo: 'Nueva contraseña' }
  const buttons = { entrar: 'Entrar', nueva: 'Guardar y entrar', olvido: 'Enviar código', codigo: 'Cambiar contraseña' }
  return <section className="welcome">
    <div className="artbox"><h1>ÑawIA</h1><p className="art-subtitle">Una nueva mirada<br />a tus colonias.</p><PetriMascot /></div>
    <form className="formside" onSubmit={submit}>
      <h2>{titles[step]}</h2>
      {step === 'entrar' && <p className="muted">Con la cuenta que te dio {lab || 'el laboratorio'}.</p>}
      <label className="field">Correo<input type="email" required autoComplete="username" maxLength={120} value={form.email}
        readOnly={step === 'nueva'} onChange={(e) => set({ email: e.target.value })} /></label>
      {step === 'entrar' && <label className="field">Contraseña<input type="password" required autoComplete="current-password"
        maxLength={256} value={form.password} onChange={(e) => set({ password: e.target.value })} /></label>}
      {step === 'codigo' && <label className="field">Código del correo<input inputMode="numeric" required autoComplete="one-time-code"
        maxLength={10} value={form.code} onChange={(e) => set({ code: e.target.value.replace(/\D/g, '') })} /></label>}
      {(step === 'nueva' || step === 'codigo') && <>
        <label className="field">Contraseña nueva<input type="password" required autoComplete="new-password" maxLength={256}
          value={form.next} onChange={(e) => set({ next: e.target.value })} /></label>
        <label className="field">Repite la contraseña<input type="password" required autoComplete="new-password" maxLength={256}
          value={form.repeat} onChange={(e) => set({ repeat: e.target.value })} /></label>
        <p className="small muted">{POLICY}</p>
      </>}
      {message.text && <p className={message.bad ? 'alert' : 'ok-note'} role={message.bad ? 'alert' : 'status'}>{message.text}</p>}
      <button className="primary" type="submit" disabled={busy}>{busy ? 'Un momento…' : buttons[step]} <Icon name="chevron" /></button>
      {step === 'entrar'
        ? <button type="button" className="link small" onClick={() => go('olvido')}>¿Olvidaste tu contraseña?</button>
        : <button type="button" className="link small" onClick={() => go('entrar')}>Volver a iniciar sesión</button>}
    </form>
  </section>
}

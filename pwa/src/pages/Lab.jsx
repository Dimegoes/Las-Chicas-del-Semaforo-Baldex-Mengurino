import { useCallback, useEffect, useState } from 'react'
import { api } from '../api.js'
import { useProfile } from '../profile.js'

// Gestión interna del laboratorio (rol Administración del laboratorio): miembros, roles y acceso.
// Las cuentas no se borran: se desactivan, así su nombre sigue en el historial de cada placa.
export const ROLE_OPTIONS = [
  ['analista', 'Analista'], ['especialista', 'Especialista'], ['calidad', 'Calidad'], ['lector', 'Lector'],
  ['admin_lab', 'Administración del laboratorio'],
]
const PERMISSION_TEXT = {
  ver: 'ver placas e historial', exportar: 'exportar a Excel', auditar: 'ver el registro de cambios',
  analizar: 'analizar fotos y guardar UFC', revisar: 'registrar revisiones de especialista', administrar: 'gestionar el laboratorio',
}
const STATUS_TEXT = { FORCE_CHANGE_PASSWORD: 'Aún no entra (contraseña temporal)', RESET_REQUIRED: 'Debe cambiar su contraseña', UNCONFIRMED: 'Sin confirmar' }
const BLANK = { name: '', email: '', role: 'analista', send_email: true }

export function statusText(member) {
  if (!member.enabled) return 'Desactivada'
  return STATUS_TEXT[member.status] || 'Activa'
}

export default function Lab() {
  const { account } = useProfile()
  const [members, setMembers] = useState(null)
  const [roles, setRoles] = useState([])
  const [form, setForm] = useState(BLANK)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [secret, setSecret] = useState(null) // contraseña temporal recién creada: se muestra una sola vez

  const [server, setServer] = useState(null) // solo en el servidor de AWS
  const [stopped, setStopped] = useState(false)
  const load = useCallback(() => api.lab.members().then(setMembers).catch((e) => setError(e.message)), [])
  useEffect(() => { load(); api.lab.roles().then(setRoles).catch(() => {}); api.server().then(setServer).catch(() => {}) }, [load])
  async function stopServer() {
    if (!window.confirm('¿Apagar el servidor ahora? La app dejará de funcionar para todos hasta que alguien lo encienda.')) return
    setBusy('servidor'); setError('')
    try { await api.stopServer(); setStopped(true) } catch (e) { setError(e.message) } finally { setBusy('') }
  }

  async function run(key, action) {
    setBusy(key); setError('')
    try { await action(); await load() } catch (e) { setError(e.message) } finally { setBusy('') }
  }
  const create = (e) => {
    e.preventDefault()
    run('nuevo', async () => {
      const r = await api.lab.create({ ...form, name: form.name.trim(), email: form.email.trim() })
      setSecret({ who: r.member.name || r.member.email, email: r.member.email, password: r.temporary_password, sent: form.send_email })
      setForm(BLANK)
    })
  }
  const resetPassword = (m) => run(m.username, async () => {
    const r = await api.lab.resetPassword(m.username)
    setSecret({ who: m.name || m.email, email: m.email, password: r.temporary_password, sent: false })
  })
  const toggle = (m) => {
    if (m.enabled && !window.confirm(`¿Desactivar la cuenta de ${m.name || m.email}? No podrá entrar hasta que la actives de nuevo.`)) return
    run(m.username, () => api.lab.setEnabled(m.username, !m.enabled))
  }

  return <section className="stack lab">
    <div className="pagehead">
      <p className="small muted">{account?.lab}</p>
      <h1>Laboratorio</h1>
      <p className="muted">{members ? `${members.length} ${members.length === 1 ? 'miembro' : 'miembros'}` : 'Cargando miembros…'}</p>
    </div>
    {error && <p className="alert" role="alert">{error}</p>}
    {secret && <div className="panel stack secret" role="status">
      <strong>Contraseña temporal de {secret.who}</strong>
      <code>{secret.password}</code>
      <p className="small">Usuario: {secret.email}. Se muestra solo esta vez; al entrar se le pedirá cambiarla.{secret.sent ? ' También se envió por correo.' : ''}</p>
      <button className="secondary" onClick={() => setSecret(null)}>Listo, ya la anoté</button>
    </div>}

    <ul className="panel member-list" aria-label="Miembros del laboratorio">
      {(members || []).map((m) => {
        const self = m.username === account?.username
        return <li key={m.username} className={m.enabled ? 'member' : 'member member-off'}>
          <span className="member-who"><b>{m.name || m.email}{self ? ' (tú)' : ''}</b><small>{m.email} · {statusText(m)}</small></span>
          <label className="field member-role"><span className="sr">Rol de {m.name || m.email}</span>
            <select value={m.role || ''} disabled={self || !!busy} onChange={(e) => run(m.username, () => api.lab.setRole(m.username, e.target.value))}>
              {!m.role && <option value="">Sin rol</option>}
              {ROLE_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
          {!self && <span className="row member-actions">
            <button className="secondary" disabled={!!busy} onClick={() => resetPassword(m)}>Nueva contraseña</button>
            <button className="secondary" disabled={!!busy} onClick={() => toggle(m)}>{m.enabled ? 'Desactivar' : 'Activar'}</button>
          </span>}
        </li>
      })}
    </ul>

    <div className="columns">
      <form className="panel stack" onSubmit={create}>
        <h2>Agregar miembro</h2>
        <label className="field">Nombre completo<input required minLength={2} maxLength={80} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
        <label className="field">Correo<input type="email" required maxLength={120} value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></label>
        <label className="field">Rol<select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
          {ROLE_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select></label>
        <label className="check"><input type="checkbox" checked={form.send_email} onChange={(e) => setForm({ ...form, send_email: e.target.checked })} /> Enviar la invitación por correo</label>
        <button className="primary" type="submit" disabled={!!busy}>{busy === 'nuevo' ? 'Creando…' : 'Crear cuenta'}</button>
      </form>
      <article className="panel stack">
        <h2>Qué puede hacer cada rol</h2>
        <ul className="role-list">
          {roles.map((r) => <li key={r.role}><b>{r.name}</b><small>{r.permissions.map((p) => PERMISSION_TEXT[p] || p).join(' · ')}</small></li>)}
        </ul>
        <p className="small muted">Al cambiar el rol o desactivar una cuenta, su sesión abierta se cierra y debe volver a entrar.</p>
      </article>
    </div>

    {server && <article className="panel stack server-panel">
      <h2>Servidor</h2>
      {stopped
        ? <p className="warn" role="status">Apagándose. Para volver a usar ÑawIA, enciéndelo desde la página de encendido.</p>
        : <p className="small muted">Se apaga solo: {server.auto_shutdown}. Apagado no cobra por hora.</p>}
      {server.power_url && <p className="small">Para encenderlo cuando está apagado: <a className="link" href={server.power_url} target="_blank" rel="noreferrer">página de encendido</a> (guárdala en favoritos).</p>}
      {!stopped && <button className="secondary" disabled={!!busy} onClick={stopServer}>{busy === 'servidor' ? 'Apagando…' : 'Apagar servidor ahora'}</button>}
    </article>}
  </section>
}

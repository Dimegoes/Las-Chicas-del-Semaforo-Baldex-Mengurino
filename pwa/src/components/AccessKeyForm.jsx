import { useState } from 'react'
import { checkAccessKey, saveAccessKey } from '../api.js'

// Se muestra cuando el servidor pide clave y el navegador no la tiene (se abrio la direccion sin ?clave=).
export default function AccessKeyForm() {
  const [key, setKey] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function submit(e) {
    e.preventDefault()
    setBusy(true); setError('')
    try {
      if (await checkAccessKey(key.trim())) saveAccessKey(key.trim())
      else setError('Clave incorrecta.')
    } catch (err) { setError(err.message) } finally { setBusy(false) }
  }
  return (
    <form className="panel stack access-key" onSubmit={submit}>
      <label className="field">Clave de acceso
        <input type="password" autoComplete="current-password" value={key} onChange={(e) => setKey(e.target.value)} disabled={busy} required />
      </label>
      <button className="primary" type="submit" disabled={busy || !key.trim()}>{busy ? 'Verificando…' : 'Entrar'}</button>
      {error && <p className="alert" role="alert">{error}</p>}
    </form>
  )
}

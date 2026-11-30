import { useEffect } from 'react'
import { Icon } from '../icons.jsx'

// Aviso breve con el estilo de la app. Desaparece solo (toast.ms o 6 s) o con la ×.
// toast: { title, text?, kind?: 'info' | 'ok', icon?, ms? }. onClose debe ser estable (useCallback).
export default function Toast({ toast, onClose }) {
  useEffect(() => {
    if (!toast) return undefined
    const t = setTimeout(onClose, toast.ms || 6000)
    return () => clearTimeout(t)
  }, [toast, onClose])
  if (!toast) return null
  return (
    <div className={`toast toast-${toast.kind || 'info'}`} role="status" aria-live="polite">
      <Icon name={toast.icon || 'shield'} size={22} />
      <div className="toast-body"><strong>{toast.title}</strong>{toast.text && <p>{toast.text}</p>}</div>
      <button type="button" className="toast-close" onClick={onClose} aria-label="Cerrar aviso">×</button>
    </div>
  )
}

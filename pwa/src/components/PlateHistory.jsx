import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { fmtDateTime } from '../recent.js'
import { dilutionLabel, sci } from '../ufc.js'

const FIELD = { code: 'código', sample_type: 'tipo', notes: 'observaciones' }
const TYPE = { analisis: 'IA', muestra: 'Muestra', ufc: 'UFC', revision: 'Especialista' }
const signed = (n) => (n > 0 ? `+${n}` : String(n))
const quoted = (v) => (v ? `«${v}»` : '(vacío)')
// 1 añadida / 2 añadidas
export const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`
export const addedRemoved = (added, removed) => `${plural(added, 'añadida', 'añadidas')}, ${plural(removed, 'quitada', 'quitadas')}`

// Texto de un cambio del registro de la placa (cambios.jsonl).
export function describeEvent(event) {
  const d = event.data || {}
  switch (event.type) {
    case 'analisis':
      return `Análisis de la IA: ${d.count} colonias`
    case 'muestra': {
      const entries = Object.entries(d.changes || {})
      if (d.initial) return `Datos de muestra registrados: ${entries.filter(([, [, after]]) => after).map(([k, [, after]]) => `${FIELD[k]} ${quoted(after)}`).join(', ') || 'sin datos'}`
      return `Datos de muestra cambiados: ${entries.map(([k, [before, after]]) => `${FIELD[k]} ${quoted(before)} → ${quoted(after)}`).join('; ')}`
    }
    case 'ufc':
      return `Cálculo de UFC: ${d.reported == null ? '—' : sci(d.reported)} ${d.unit || ''} con ${d.count} colonias (dilución ${dilutionLabel(d.exponent)}, ${d.volume_ml} mL${d.duplicate_count != null ? `, placa B manual: ${d.duplicate_count}` : ''})`
    case 'revision':
      return `Revisión de especialista${d.review_number ? ` n.º ${d.review_number}` : ''}: ${d.reviewed_count} colonias (${signed(d.reviewed_count - d.automatic_count)}${d.added != null ? `; ${addedRemoved(d.added, d.removed)}` : ''})${d.note ? ` — «${d.note}»` : ''}`
    default:
      return 'Registro ilegible o alterado'
  }
}

// Historial de cambios de la placa, del mas reciente al mas antiguo. Nada se borra: cada cambio guarda la huella del anterior.
export default function PlateHistory({ id, version }) {
  const [log, setLog] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let alive = true
    api.changes(id).then((l) => alive && setLog(l)).catch((e) => alive && setError(e.message))
    return () => { alive = false }
  }, [id, version])

  // Una alteracion del registro nunca se oculta: se avisa en una linea.
  if (log?.chain === 'roto') return <p className="alert" role="alert">Registro de cambios alterado desde el cambio n.º {log.broken_at}.</p>
  if (!log?.events?.length || error) return null
  return <details className="panel plate-history">
    <summary>Historial de cambios de esta placa</summary>
    <ol className="changes">{[...log.events].reverse().map(e => <li key={`${e.n}-${e.type}`}>
      <span className={`change-type change-${e.type}`}>{TYPE[e.type] || ''}</span>
      <span className="change-text">{describeEvent(e)}<span className="muted small">{fmtDateTime(e.at)}{e.by ? ` · ${e.by}` : ''}</span></span>
    </li>)}</ol>
  </details>
}

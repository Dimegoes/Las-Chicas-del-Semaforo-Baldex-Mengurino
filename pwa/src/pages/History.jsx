import { Link } from 'react-router-dom'
import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { Icon } from '../icons.jsx'
import { fmtDateTime } from '../recent.js'
import { dilutionLabel, ufcText } from '../ufc.js'

const signed = (n) => (n > 0 ? `+${n}` : String(n))

// Una fila del historial: foto, fecha, muestra, conteo de la IA, auditoria de especialista y UFC (si ya se calculo).
export function HistoryRow({ item }) {
  const { analysis_id: id, ufc, specialist } = item
  const sample = item.sample || ufc?.sample
  const duplicate = ufc?.duplicate_count != null ? ` y ${ufc.duplicate_count} (placa B)` : ''
  return (
    <Link to={`/resultado/${id}?revision=${item.review_number || 0}`} className="history-row">
      <img src={api.fileUrl(id, 'miniatura.jpg')} alt="" loading="lazy" />
      <span className="history-main">
        <strong>{ufc ? <>{ufcText(ufc)} <span className="unit">{ufc.unit}</span></> : 'Sin cálculo de UFC'}</strong>
        <span className="muted small">IA: {item.automatic_count} colonias{duplicate}{ufc ? ` · dilución ${dilutionLabel(ufc.exponent)} · ${ufc.volume_ml} mL` : ''}</span>
        {specialist && <span className="muted small">Especialista: {specialist.reviewed_count} ({signed(specialist.difference)}){specialist.reviewer ? ` · ${specialist.reviewer}` : ''}{specialist.reviews > 1 ? ` · ${specialist.reviews} revisiones` : ''}</span>}
        <span className="small">{item.review_number ? `Revisión ${item.review_number}` : 'Original · IA'}</span>
        {item.integrity === 'modificado' && <span className="warn small">Archivos de la IA modificados después del análisis</span>}
        {item.change_log === 'roto' && <span className="warn small">Registro de cambios alterado</span>}
        <span className="muted small">{fmtDateTime(item.analyzed_at)}{sample?.code ? ` · ${sample.code}` : ''}{sample?.sample_type ? ` · ${sample.sample_type}` : ''}</span>
      </span>
      <Icon name="chevron" />
    </Link>
  )
}

export default function History() {
  const [items, setItems] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let alive = true
    api.history().then((list) => alive && setItems(list)).catch((e) => alive && setError(e.message))
    return () => { alive = false }
  }, [])

  return (
    <div className="stack">
      <div className="between title-row">
        <div className="pagehead">
          <h1>Historial del laboratorio</h1>
          <p className="muted small">Análisis guardados en este servidor, del más reciente al más antiguo.</p>
        </div>
        <div className="row">
          <a className="btn btn-primary" href={api.historyXlsxUrl()} download="historial_ufc.xlsx"><Icon name="download" size={20} /> Exportar Excel</a>
          <a className="link small" href={api.historyCsvUrl()} download="historial_ufc.csv" title="Para otros programas; en Excel usa Exportar Excel">CSV</a>
        </div>
      </div>
      {error && <p className="alert" role="alert">{error}</p>}
      {!items && !error && <p className="muted">Cargando historial…</p>}
      {items?.length === 0 && <p className="muted">Todavía no hay análisis guardados. <Link to="/analizar">Analiza una placa</Link>.</p>}
      {items?.length > 0 && (
        <ul className="panel samples history-list">
          {items.map((item) => <li key={`${item.analysis_id}-${item.review_number || 0}`}><HistoryRow item={item} /></li>)}
        </ul>
      )}
    </div>
  )
}

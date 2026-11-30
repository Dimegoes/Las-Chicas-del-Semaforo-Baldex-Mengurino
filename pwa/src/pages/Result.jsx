import { Link, useParams } from 'react-router-dom'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, readSpecialistKey, storeSpecialistKey } from '../api.js'
import { Icon } from '../icons.jsx'
import { useHealth } from '../health.js'
import PlateReview, { pointsFromResult, reviewStats } from '../components/PlateReview.jsx'
import UfcCalculator from '../components/UfcCalculator.jsx'
import PlateHistory, { addedRemoved } from '../components/PlateHistory.jsx'
import Toast from '../components/Toast.jsx'
import { useProfile } from '../profile.js'
import { blankSample } from '../components/SampleFields.jsx'
import { fmtDateTime } from '../recent.js'

const signed = (n) => (n > 0 ? `+${n}` : String(n))

// "IA: 42 · Especialista: 43 · Diferencia: +1"
export function auditText(review) {
  if (!review) return ''
  return `IA: ${review.automatic_count} · Especialista: ${review.reviewed_count} · Diferencia: ${signed(review.reviewed_count - review.automatic_count)}`
}

// El conteo de la IA es el resultado oficial y el que usa el UFC. La revision de especialista es una auditoria aparte:
// se guarda con nombre y fecha, sin reemplazar el conteo ni el calculo.
export default function Result() {
  const { id } = useParams()
  const { name } = useProfile()
  const health = useHealth()
  const keyRequired = health.specialist_key_required !== false
  const [result, setResult] = useState(null)
  const [review, setReview] = useState(null) // ultima revision de especialista
  const [ufc, setUfc] = useState(null) // calculo de UFC guardado junto a la foto
  const [sample, setSample] = useState(blankSample)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  // Revision de especialista
  const [expertKey, setExpertKey] = useState(readSpecialistKey)
  const [unlocking, setUnlocking] = useState(false)
  const [keyDraft, setKeyDraft] = useState('')
  const [editing, setEditing] = useState(false)
  const [points, setPoints] = useState([])
  const [note, setNote] = useState('')
  const [askNote, setAskNote] = useState(false) // se pidio un comentario antes de guardar sin uno
  const [expertError, setExpertError] = useState('')
  const [toast, setToast] = useState(null)
  const closeToast = useCallback(() => setToast(null), [])
  const [version, setVersion] = useState(0) // recarga el historial de cambios de la placa
  const plateRef = useRef(null)
  const noteRef = useRef(null)

  useEffect(() => {
    let alive = true
    setResult(null); setError(''); setEditing(false); setUnlocking(false)
    Promise.all([api.result(id), api.savedReview(id), api.savedUfc(id), api.savedSample(id)])
      .then(([r, savedReview, savedUfc, storedSample]) => {
        if (!alive) return
        setResult(r); setReview(savedReview); setUfc(savedUfc)
        setSample({ ...blankSample, ...(storedSample || savedUfc?.sample || savedReview?.sample) })
      })
      .catch((e) => alive && setError(e.message))
    return () => { alive = false }
  }, [id])

  const aiPoints = useMemo(() => (result ? pointsFromResult(result) : []), [result])

  function openEditor() {
    setPoints(aiPoints); setNote(''); setAskNote(false); setUnlocking(false); setEditing(true)
    setToast({ title: 'Edición de especialista activada', icon: 'lock', ms: 8000,
      text: 'Realiza en la placa los ajustes que consideres necesarios y, de preferencia, deja un comentario antes de guardar. El conteo oficial de la IA no cambia.' })
    const smooth = !window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    setTimeout(() => plateRef.current?.scrollIntoView({ behavior: smooth ? 'smooth' : 'auto', block: 'start' }), 0)
  }

  async function startReview() {
    setExpertError('')
    if (!keyRequired) return openEditor()
    if (!expertKey) return setUnlocking(true)
    try { await api.checkSpecialist(expertKey); openEditor() } catch {
      storeSpecialistKey(''); setExpertKey(''); setUnlocking(true)
    }
  }

  async function unlock(e) {
    e.preventDefault()
    const k = keyDraft.trim()
    setBusy(true); setExpertError('')
    try {
      await api.checkSpecialist(k)
      storeSpecialistKey(k); setExpertKey(k); setKeyDraft(''); openEditor()
    } catch (err) { setExpertError(err.message) } finally { setBusy(false) }
  }

  async function saveReview() {
    // El comentario es opcional, pero se pide una vez: explica los cambios a quien revise despues.
    if (!note.trim() && !askNote) { setAskNote(true); noteRef.current?.focus(); return }
    setBusy(true); setExpertError('')
    try {
      const record = await api.review(id, points.map(({ x, y, r, kind }) => ({ x, y, r: r || undefined, kind })), name, note.trim(), expertKey)
      setReview(record); setEditing(false); setVersion((v) => v + 1)
      setToast({ title: `Revisión n.º ${record.review_number} guardada`, kind: 'ok', icon: 'check',
        text: 'Quedó en el historial de cambios de la placa con tu nombre y la fecha. El conteo oficial de la IA no cambió.' })
    } catch (err) { setExpertError(err.message) } finally { setBusy(false) }
  }

  // El servidor calcula siempre con el conteo de la IA.
  async function saveUfc(body) {
    setBusy(true)
    try {
      const record = await api.saveUfc(id, { ...body, sample: { ...sample, code: sample.code.trim(), sample_type: sample.sample_type.trim(), responsible: name } })
      setUfc(record); setVersion((v) => v + 1)
      return record
    } finally { setBusy(false) }
  }

  if (error && !result) return <div className="stack"><p className="alert">{error}</p><Link className="btn btn-ghost" to="/analizar">Analizar otra foto</Link></div>
  if (!result) return <p className="muted">Cargando resultado…</p>

  const stats = reviewStats(points, result.count)
  const edge = aiPoints.filter((p) => p.kind === 'edge').length
  return <section>
    <div className="between title-row"><div className="pagehead"><p className="small muted">Análisis {id.slice(0, 8)}</p><h1>Resultado del análisis</h1></div>
      <div className="row"><Link className="secondary" to="/analizar"><Icon name="camera" />Nueva foto</Link><Link className="secondary" to="/historial"><Icon name="list" />Historial</Link></div>
    </div>
    <div className="columns result-columns">
      <div className="stack">
        <article className="panel stack" ref={plateRef}>
          <div className="between"><h2>{editing ? 'Revisión de especialista' : 'Conteo de la IA'}</h2>
            <strong className="count-total" aria-live="polite">{editing ? stats.total : result.count} colonias</strong></div>
          {editing
            ? <p className="warn small">Estás registrando tu propio conteo. No cambia el conteo de la IA ni el UFC.</p>
            : <p className="official small"><Icon name="shield" size={18} />Resultado oficial de la IA: no se puede modificar.</p>}
          <PlateReview key={editing ? 'especialista' : 'ia'} imageUrl={api.fileUrl(id, 'foto_original.jpg')} size={result.image_size}
            points={editing ? points : aiPoints} onChange={setPoints} readOnly={!editing} disabled={busy} />
          {editing
            ? <div className="stats"><span>IA: <b>{result.count}</b></span><span>Añadidas: <b>{stats.added}</b></span><span>Quitadas: <b>{stats.removed}</b></span></div>
            : edge > 0 && <p className="small muted">{edge === 1 ? '1 colonia cerca del borde: revísala' : `${edge} colonias cerca del borde: revísalas`} con el zoom.</p>}
          <a className="link small" href={api.fileUrl(id, 'foto_conteo.jpg')} target="_blank" rel="noreferrer">Ver imagen anotada por el motor</a>
        </article>

        <article className="panel stack audit" aria-labelledby="audit-title">
          <div className="between"><h3 id="audit-title">Revisión de especialista</h3><span className="pill">Auditoría</span></div>
          <p className="small muted">Un especialista puede registrar su propio conteo para medir el error de la IA. Queda guardado con su nombre y fecha, y no cambia el conteo oficial ni el UFC.</p>
          {review
            ? <div className="audit-box">
                <strong>{auditText(review)}</strong>
                <span className="small muted">
                  {review.reviewer ? `Revisión n.º ${review.review_number ?? 1} · ${review.reviewer}` : 'Revisión de una versión anterior'}
                  {review.saved_at ? ` · ${fmtDateTime(review.saved_at)}` : ''}
                  {review.added != null ? ` · ${addedRemoved(review.added, review.removed)}` : ''}
                </span>
                {review.note && <span className="small">«{review.note}»</span>}
              </div>
            : <p className="small muted">Sin revisiones de especialista.</p>}
          {editing ? <>
            <label className="field">Comentario del especialista (recomendado)
              <textarea ref={noteRef} rows={2} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} disabled={busy}
                placeholder="Ej.: 2 colonias pequeñas junto al borde que la IA no marcó; 1 marca sobre un reflejo." />
            </label>
            {askNote && !note.trim() && <p className="warn small" role="alert">Te recomendamos explicar los cambios en un comentario: ayuda a quien revise después. Si prefieres, puedes guardar sin comentario.</p>}
            <p className="small muted">Revisor: {name}</p>
            <div className="row">
              <button className="primary" onClick={saveReview} disabled={busy}>{busy ? 'Guardando…' : askNote && !note.trim() ? 'Guardar sin comentario' : 'Guardar revisión'}</button>
              <button className="secondary" onClick={() => setEditing(false)} disabled={busy}>Cancelar</button>
            </div>
          </> : unlocking ? (
            <form className="stack" onSubmit={unlock}>
              <label className="field">Clave de especialista
                <input type="password" autoComplete="off" value={keyDraft} onChange={(e) => setKeyDraft(e.target.value)} disabled={busy} />
              </label>
              <p className="small muted">Es distinta de la clave del link. La muestra la ventana del servidor al iniciar.</p>
              <div className="row">
                <button className="primary" type="submit" disabled={!keyDraft.trim() || busy}>Verificar</button>
                <button className="secondary" type="button" onClick={() => setUnlocking(false)} disabled={busy}>Cancelar</button>
              </div>
            </form>
          ) : <button className="secondary" onClick={startReview}><Icon name="lock" size={18} />Registrar revisión de especialista</button>}
          {expertError && <p className="alert" role="alert">{expertError}</p>}
        </article>
      </div>
      <UfcCalculator key={id} count={result.count} specialist={review} saved={ufc} onSave={saveUfc}
        sample={{ ...sample, responsible: name }} onSampleChange={setSample} saving={busy} />
    </div>
    <PlateHistory id={id} version={version} />
    <Toast toast={toast} onClose={closeToast} />
  </section>
}

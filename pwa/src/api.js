// Cliente de la API local. La PWA usa: health, analyze, results, la revision de especialista, el calculo de UFC y el historial.
const BASE = '/api'
const OFFLINE = 'Sin conexión con el servidor.'
const KEY_STORE = 'ufc-clave'

export class AccessDenied extends Error {}

// El lanzador abre la app con ?clave=...: se guarda en este dispositivo y se quita de la barra de direcciones.
function readKey() {
  const url = new URL(window.location.href)
  const fromLink = url.searchParams.get('clave')
  if (fromLink) {
    try { localStorage.setItem(KEY_STORE, fromLink) } catch { /* almacenamiento bloqueado */ }
    url.searchParams.delete('clave')
    window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash)
    return fromLink
  }
  try { return localStorage.getItem(KEY_STORE) || '' } catch { return '' }
}
const key = readKey()

// Clave escrita a mano (si se abrio la direccion sin ?clave=): se comprueba, se guarda y se recarga la app.
export async function checkAccessKey(k) {
  const res = await fetch(BASE + '/health', { cache: 'no-store', headers: { 'X-Clave': k } }).catch(() => { throw new Error(OFFLINE) })
  return res.ok
}
export function saveAccessKey(k) {
  try { localStorage.setItem(KEY_STORE, k) } catch { /* almacenamiento bloqueado */ }
  window.location.reload()
}

async function req(path, opts = {}) {
  let res
  try {
    res = await fetch(BASE + path, { cache: 'no-store', ...opts, headers: { ...(opts.headers || {}), ...(key ? { 'X-Clave': key } : {}) } })
  } catch {
    throw new Error(OFFLINE)
  }
  // Vite responde 502/504 cuando la API no esta levantada.
  if (res.status === 502 || res.status === 504) throw new Error(OFFLINE)
  if (res.status === 401) throw new AccessDenied('Falta la clave de acceso.')
  if (!res.ok) {
    let detail = null
    try { detail = (await res.json()).detail } catch { /* sin cuerpo JSON */ }
    throw new Error(typeof detail === 'string' ? detail : `La API respondió con error ${res.status}.`)
  }
  return res.json()
}

const postJson = (path, body, headers = {}) => req(path, { method: 'POST', headers: { 'Content-Type': 'application/json', ...headers }, body: JSON.stringify(body) })
const keyQuery = key ? `?clave=${encodeURIComponent(key)}` : ''

// Clave de especialista: la escribe quien revisa y se recuerda solo mientras la pestaña esté abierta.
const EXPERT_STORE = 'nawia-especialista'
export function readSpecialistKey() {
  try { return sessionStorage.getItem(EXPERT_STORE) || '' } catch { return '' }
}
export function storeSpecialistKey(value) {
  try { if (value) sessionStorage.setItem(EXPERT_STORE, value); else sessionStorage.removeItem(EXPERT_STORE) } catch { /* almacenamiento bloqueado */ }
}
const expertHeader = (k) => (k ? { 'X-Clave-Especialista': k } : {})

export const api = {
  health: () => req('/health'),
  analyze: (file, engine = 'auto') => {
    const fd = new FormData()
    fd.append('file', file)
    return req(`/analyze?engine=${engine}`, { method: 'POST', body: fd })
  },
  versions: (id) => req(`/results/${id}/versiones`),
  result: (id) => req(`/results/${id}/foto_resultado.json`),
  // Ultima revision de especialista. Es una auditoria: no cambia el conteo de la IA ni el UFC.
  savedReview: (id) => req(`/results/${id}/revision.json`).catch(() => null),
  checkSpecialist: (k) => req('/specialist', { headers: expertHeader(k) }),
  // Historial de cambios de la placa y si su cadena de huellas sigue intacta.
  changes: (id) => req(`/results/${id}/cambios`),
  review: (id, centers, reviewer, note, k) => postJson(`/results/${id}/review`, { centers, reviewer, note }, expertHeader(k)),
  savedSample: (id) => req(`/results/${id}/muestra.json`).catch(() => null),
  // Calculo sin guardar (vista previa) y calculo guardado junto a la foto y en el historial.
  ufcPreview: (body) => postJson('/ufc', body),
  saveUfc: (id, body) => postJson(`/results/${id}/ufc`, body),
  savedUfc: (id) => req(`/results/${id}/ufc.json`).catch(() => null),
  history: () => req('/history'),
  // <img> y los enlaces de descarga no pueden enviar encabezados: la clave va en la URL.
  fileUrl: (id, name) => `${BASE}/results/${id}/${name}${keyQuery}`,
  historyCsvUrl: () => `${BASE}/history/csv${keyQuery}`,
  // Excel (.xlsx): se abre con columnas, numeros y fechas sin depender de la configuracion regional.
  historyXlsxUrl: () => `${BASE}/history/xlsx${keyQuery}`,
}

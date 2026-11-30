import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
vi.mock('../api.js', () => ({ api: {}, readSpecialistKey: () => '', storeSpecialistKey: () => {} }))
import { auditText } from './Result.jsx'
import PlateReview from '../components/PlateReview.jsx'

describe('IA oficial y revision de especialista', () => {
  it('resume la auditoria sin reemplazar el conteo de la IA', () => {
    expect(auditText({ automatic_count: 42, reviewed_count: 43 })).toBe('IA: 42 · Especialista: 43 · Diferencia: +1')
    expect(auditText({ automatic_count: 42, reviewed_count: 40 })).toBe('IA: 42 · Especialista: 40 · Diferencia: -2')
    expect(auditText(null)).toBe('')
  })

  it('muestra las marcas de la IA en solo lectura', () => {
    const props = { imageUrl: 'x.jpg', size: { width: 100, height: 100 }, points: [{ x: 10, y: 10, r: 3, kind: 'auto' }], onChange: () => {} }
    const readOnly = renderToStaticMarkup(<PlateReview {...props} readOnly />)
    expect(readOnly).not.toContain('Deshacer')
    expect(readOnly).not.toContain('Añadida por el especialista')
    expect(readOnly).toContain('read-only')
    expect(renderToStaticMarkup(<PlateReview {...props} />)).toContain('Deshacer')
  })
})

import { describe, expect, it, vi } from 'vitest'
vi.mock('../api.js', () => ({ api: {} }))
import { describeEvent } from './PlateHistory.jsx'

describe('historial de cambios de la placa', () => {
  it('describe cada tipo de cambio sin perder el valor anterior', () => {
    expect(describeEvent({ type: 'analisis', data: { count: 94, sealed: {} } })).toBe('Análisis de la IA: 94 colonias. Foto y resultado sellados con huella SHA-256')
    expect(describeEvent({ type: 'muestra', data: { initial: true, changes: { code: ['', 'M-1'], sample_type: ['', 'Agua'], notes: ['', ''] } } }))
      .toBe('Datos de muestra registrados: código «M-1», tipo «Agua»')
    expect(describeEvent({ type: 'muestra', data: { initial: false, changes: { code: ['M-1', 'M-2'], notes: ['a', ''] } } }))
      .toBe('Datos de muestra cambiados: código «M-1» → «M-2»; observaciones «a» → (vacío)')
    expect(describeEvent({ type: 'ufc', data: { reported: 9400, unit: 'UFC/mL', count: 94, exponent: 1, volume_ml: 0.1, duplicate_count: null } }))
      .toBe('Cálculo de UFC: 9.4 × 10³ UFC/mL con 94 colonias de la IA (dilución 10⁻¹, 0.1 mL)')
    expect(describeEvent({ type: 'revision', data: { review_number: 2, automatic_count: 94, reviewed_count: 95, added: 2, removed: 1, note: 'reflejo' } }))
      .toBe('Revisión de especialista n.º 2: 95 colonias (+1; 2 añadidas, 1 quitada) — «reflejo»')
    expect(describeEvent({ type: 'revision', data: { automatic_count: 3, reviewed_count: 3, added: 1, removed: 1 } }))
      .toBe('Revisión de especialista: 3 colonias (0; 1 añadida, 1 quitada)')
    expect(describeEvent({ type: 'ilegible' })).toBe('Registro ilegible o alterado')
  })
})

import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
vi.mock('./api.js', () => ({ api: {} }))
import { permissionCheck } from './profile.js'
import { statusText } from './pages/Lab.jsx'
import Login, { passwordProblem } from './components/Login.jsx'

describe('cuentas', () => {
  it('permisos: sin cuenta todo, con cuenta solo los de su rol', () => {
    expect(permissionCheck(null)('administrar')).toBe(true)
    const lector = permissionCheck({ permissions: ['ver'] })
    expect(lector('ver')).toBe(true)
    expect(lector('analizar')).toBe(false)
  })

  it('estado de cada cuenta en la gestión del laboratorio', () => {
    expect(statusText({ enabled: false, status: 'CONFIRMED' })).toBe('Desactivada')
    expect(statusText({ enabled: true, status: 'FORCE_CHANGE_PASSWORD' })).toBe('Aún no entra (contraseña temporal)')
    expect(statusText({ enabled: true, status: 'CONFIRMED' })).toBe('Activa')
  })

  it('contraseña nueva: misma política que Cognito y repetida igual', () => {
    expect(passwordProblem('corta1A', 'corta1A')).toMatch(/8 caracteres/)
    expect(passwordProblem('sinmayuscula1', 'sinmayuscula1')).toMatch(/mayúscula/)
    expect(passwordProblem('Valida2026', 'Valida2027')).toBe('Las contraseñas no coinciden.')
    expect(passwordProblem('Valida2026', 'Valida2026')).toBe('')
  })

  it('el ingreso es un formulario de ÑawIA (correo y contraseña), sin salir a otra página', () => {
    const html = renderToStaticMarkup(<Login lab="Laboratorio UNALM" onLoggedIn={() => {}} />)
    expect(html).toContain('Inicia sesión')
    expect(html).toContain('type="password"')
    expect(html).toContain('¿Olvidaste tu contraseña?')
    expect(html).not.toContain('amazoncognito')
  })
})

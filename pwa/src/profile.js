import { createContext, useContext } from 'react'
const KEY = 'nawia-profile'
export function readProfile() {
  try { return (localStorage.getItem(KEY) || '').trim().slice(0, 40) } catch { return '' }
}
export function storeProfile(name) {
  const value = name.trim().slice(0, 40)
  try { localStorage.setItem(KEY, value) } catch { /* sigue disponible durante esta sesión */ }
  return value
}

// Permisos de la cuenta. Sin cuentas (modo clave) todo está permitido, como antes.
export function permissionCheck(account) {
  if (!account) return () => true
  const granted = new Set(account.permissions || [])
  return (permission) => granted.has(permission)
}

// name: quien firma (la cuenta o el nombre escrito). account: null en modo clave.
export const ProfileContext = createContext({ name: '', setName: () => {}, account: null, can: () => true, logout: null })
export const useProfile = () => useContext(ProfileContext)

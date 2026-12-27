/* „Моята мрежа“: един избор за цялата програма — само моите гейтове, радиата зад MeshControl и чутото от тях. Пази се в браузъра. */
import { useSyncExternalStore } from 'react'

export type Scope = 'all' | 'net'
const KEY = 'mg.scope', ls = new Set<() => void>()
let cur: Scope = (() => { try { return localStorage.getItem(KEY) === 'net' ? 'net' : 'all' } catch { return 'all' } })()
export const getScope = (): Scope => cur
export function setScope(s: Scope): void { cur = s; try { localStorage.setItem(KEY, s) } catch { /* само за този прозорец */ } ls.forEach((f) => f()) }
export const useScope = (): Scope => useSyncExternalStore((f) => { ls.add(f); return () => { ls.delete(f) } }, () => cur, () => cur)
/** добавка към адреса на справките, които сървърът стеснява сам */
export const scopeQs = (s: Scope): string => (s === 'net' ? '&scope=net' : '')

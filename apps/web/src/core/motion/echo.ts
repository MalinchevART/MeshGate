/* Е1ж — „ехо“: посоченият обект (гейт, мост, зона) светва във ВСИЧКИ графики на екрана едновременно.
 * Графиката вика echoOn(kind, id) при посочване и echoOff() при излизане; useEcho() казва кой е посочен сега. */
import { useSyncExternalStore } from 'react'

export type EchoKind = 'gateway' | 'bridge' | 'zone'
export type Echo = { kind: EchoKind; id: string } | null
let cur: Echo = null
const ls = new Set<() => void>()
const set = (e: Echo) => { if (e?.kind === cur?.kind && e?.id === cur?.id) return; cur = e; ls.forEach((l) => l()) }
export const echoOn = (kind: EchoKind, id: string) => set({ kind, id })
export const echoOff = () => set(null)
export const getEcho = () => cur
export function useEcho(): Echo { return useSyncExternalStore((cb) => { ls.add(cb); return () => { ls.delete(cb) } }, getEcho, getEcho) }
/** удобство за JSX: {...echoProps('gateway', id)} */
export const echoProps = (kind: EchoKind, id: string) => ({ onMouseEnter: () => echoOn(kind, id), onMouseLeave: () => echoOff(), onFocus: () => echoOn(kind, id), onBlur: () => echoOff() })
export const isEcho = (e: Echo, kind: EchoKind, id: string) => !!e && e.kind === kind && e.id === id

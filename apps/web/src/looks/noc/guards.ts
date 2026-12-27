/* Защитите на моста — типове и помощници на облика „NOC“ (режим = цвят: спира / само брои / изкл.). */
import { useLive } from '../../core/live'
import { t } from '../../i18n'
import { useMany } from './data'

export type GWin = { pass: number; block: number; would_block: number }
export type Sample = { ts: string; topic: string; from: string | null; gateway: string | null; reason: string; verdict: string }
export type Guard = {
  guard: string; order: number; enabled: boolean; mode: 'enforce' | 'monitor'; params: Record<string, unknown>
  counters: { m1: GWin; m15: GWin; h24: GWin }; last_hit_ts: string | null; samples: Sample[]
}
export type Totals = { received: number; passed: number; blocked: number }
export type GuardsData = { bridge_id: string; role: string; region_filter: string | null; active: boolean; direction: string; guards: Guard[]; totals: { m1: Totals; m15: Totals; h24: Totals } }
export type Mode = 'stop' | 'count' | 'off'

export const GUARD_IDS = ['malformed', 'echo', 'own_gateway_echo', 'loop_via_mqtt', 'hop_sanity', 'stale', 'size_max', 'portnum', 'ok_to_mqtt', 'pki_private', 'channel', 'region',
  'same_bridge_dup', 'cross_bridge_dup', 'sample', 'rate_node', 'rate_gateway', 'rate_bridge'] as const

export const modeOf = (g: Guard): Mode => (!g.enabled ? 'off' : g.mode === 'enforce' ? 'stop' : 'count')
export const modeGlyph: Record<Mode, string> = { stop: 'guard_on', count: 'guard_count', off: 'guard_off' }
export const modeVar: Record<Mode, string> = { stop: 'var(--status-info)', count: 'var(--status-warning)', off: 'var(--text-muted)' }
export function isSpike(g: Guard): boolean {
  const m1 = g.counters.m1.block, avg = g.counters.m15.block / 15
  return m1 >= 5 && m1 > avg * 3
}
export const guardName = (id: string) => t(`noc.g.${id}`)
export const guardWithout = (id: string) => t(`noc.g.${id}.without`)

export function useGuards(id: string | undefined, interval = 4000) {
  return useLive<GuardsData>(id ? `/v1/bridges/${encodeURIComponent(id)}/guards` : null, { interval })
}
export function useGuardsMany(ids: string[], interval = 5000): Record<string, GuardsData | undefined> {
  const rows = useMany<GuardsData>(ids.map((id) => `/v1/bridges/${encodeURIComponent(id)}/guards`), interval)
  return Object.fromEntries(ids.map((id, i) => [id, rows[i]]))
}

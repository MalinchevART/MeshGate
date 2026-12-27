/* Данни за панорамата (общо за NOC и Метро): мостове, матрица гейт×мост, защити, зони на гейтовете, машина на времето.
 * Всичко през useLive/liveStore (дедупликация и кеш) — един и същ ключ в много компоненти = една заявка. */
import { scopeQs, useScope } from '../../../core/scope'
import { useEffect, useMemo, useReducer } from 'react'
import { liveStore, useLive } from '../../../core/live'

export type Bridge = { id: string; name: string; enabled: boolean; direction: string; role: string | null; health: string; remote_host: string; remote_port?: number
  last_error: string | null; region_filter: string | null; rate_limit_per_min: number; counters: Record<string, number> }
export type Cell = { packets: number; unique_pkts: number; first_wins: number; dup_copies: number; first_win_pct: number | null }
export type MGateway = { gateway_id: string; name: string; badge: string; quality: string; node_status: string; kind: string; trust: 'trusted' | 'observed' | 'unknown' | string
  last_heard: string | null; cells: Record<string, Cell>; total: Cell; uniqueness: number; bridges_heard: string[] }
export type MBridge = { id: string; name: string; direct: boolean; gateways: number; only_here: number; total: Cell }
export type Matrix = { hours: number; bridges: MBridge[]; gateways: MGateway[]; totals: Cell; summary: { via_1: number; via_2: number; via_3plus: number; direct_only: number; gateways: number } }
export type Anom = { id: number; kind: string; subject: string; score: number; explain: string; first_ts: string; last_ts: string; status: string
  occurrences: number; culprit: { id: string; name: string; type: string } | null }
export const useBridges = (interval = 6000) => useLive<Bridge[]>('/v1/bridges', { interval })
export const useMatrix = (hours: number) => useLive<Matrix>(`/v1/gateways/matrix?hours=${hours}${scopeQs(useScope())}`, { interval: 15_000 })
export const useAnoms = (limit = 60) => useLive<{ anomalies: Anom[]; counts: { open: number } }>(`/v1/analytics/anomalies?limit=${limit}`, { interval: 12_000 })

/** няколко ключа наведнъж (брой, неизвестен при компилация) */
export function useMany<T = any>(keys: string[], interval: number): (T | undefined)[] {
  const [, bump] = useReducer((x: number) => x + 1, 0)
  const sig = keys.join('|')
  useEffect(() => {
    const offs = keys.map((k) => liveStore.subscribe(k, interval, bump))
    return () => offs.forEach((f) => f())
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sig, interval])
  return keys.map((k) => liveStore.getSnapshot<T>(k).data)
}

/** гейт → зона (own / external; останалите са „unknown“) */
export function useZoneOfGateway(): Record<string, string> {
  const rows = useMany<{ gateways: { gateway_id: string }[] }>(['/v1/zones/external/members', '/v1/zones/own/members'], 60_000)
  return useMemo(() => {
    const out: Record<string, string> = {}
    ;['external', 'own'].forEach((z, i) => (rows[i]?.gateways ?? []).forEach((g) => { out[g.gateway_id] = z }))
    return out
  }, [rows[0], rows[1]]) // eslint-disable-line react-hooks/exhaustive-deps
}

export type GWin = { pass: number; block: number; would_block: number }
export type Sample = { ts: string; topic: string; from: string | null; gateway: string | null; reason: string; verdict: string }
export type Guard = { guard: string; order: number; enabled: boolean; mode: 'enforce' | 'monitor'; params: Record<string, unknown>
  counters: { m1: GWin; m15: GWin; h24: GWin }; last_hit_ts: string | null; samples: Sample[] }
export type Totals = { received: number; passed: number; blocked: number }
export type GuardsData = { bridge_id: string; role: string; region_filter: string | null; active: boolean; direction: string; guards: Guard[]; totals: { m1: Totals; m15: Totals; h24: Totals } }
export type Mode = 'stop' | 'count' | 'off'
export const useGuards = (id: string | undefined, interval = 4000) => useLive<GuardsData>(id ? `/v1/bridges/${encodeURIComponent(id)}/guards` : null, { interval })
export function useGuardsMany(ids: string[], interval = 5000): Record<string, GuardsData | undefined> {
  const rows = useMany<GuardsData>(ids.map((id) => `/v1/bridges/${encodeURIComponent(id)}/guards`), interval)
  return Object.fromEntries(ids.map((id, i) => [id, rows[i]]))
}

/* — машина на времето (/v1/timeline) и мащабна проверка (?scale=N) — */
export type TL = { hours: string[]; gw: [string, string, number, number, number, number, number][]; guards: [string, number, string, number, number, number][]; zones: [number, string, string, string, number][] }
export const useTimeline = (hours = 48) => useLive<TL>(`/v1/timeline?hours=${hours}`, { interval: 60_000 })
export const DIRECT = 'direct'
/** общо пакети / спрени по час (за лентата на времето) */
export function tlSeries(tl: TL | undefined): { t: number; packets: number; blocked: number }[] {
  if (!tl) return []
  const out = tl.hours.map((h) => ({ t: new Date(h).getTime(), packets: 0, blocked: 0 }))
  for (const r of tl.gw) if (out[r[2]]) out[r[2]].packets += r[3]
  for (const r of tl.guards) if (out[r[1]]) out[r[1]].blocked += r[4]
  return out
}
const scaleCount = (): number => { try { return Math.min(300, Math.max(0, parseInt(new URLSearchParams(location.search).get('scale') ?? '0', 10) || 0)) } catch { return 0 } }
const rnd = (i: number) => { const x = Math.sin(i * 127.1 + 311.7) * 43758.5453; return x - Math.floor(x) }

export type PanoModel = { gateways: MGateway[]; bridges: MBridge[]; zog: Record<string, string>; live: boolean; blockedShare: Record<string, number> }
/** модел на панорамата: на живо (матрица) или за избран час от /v1/timeline; ?scale=N добавя N синтетични гейта */
export function usePano(hours: number, at: number | null): PanoModel & { loading: boolean; tl?: TL } {
  const mx = useMatrix(hours)
  const tl = useTimeline(48)
  const zog0 = useZoneOfGateway()
  const sc = scaleCount()
  return useMemo(() => {
    const base = mx.data
    let gateways = base?.gateways ?? [], bridges = base?.bridges ?? []
    const blockedShare: Record<string, number> = {}
    if (at != null && tl.data && base) {
      const cells: Record<string, Record<string, Cell>> = {}
      for (const r of tl.data.gw) if (r[2] === at) (cells[r[0]] ??= {})[r[1]] = { packets: r[3], unique_pkts: r[4], first_wins: r[5], dup_copies: r[6], first_win_pct: r[3] ? (100 * r[5]) / r[3] : null }
      gateways = base.gateways.map((g) => {
        const c = cells[g.gateway_id] ?? {}
        const sum = Object.values(c).reduce((a, x) => a + x.packets, 0)
        return { ...g, cells: c, total: { ...g.total, packets: sum }, bridges_heard: Object.keys(c), last_heard: sum ? new Date(tl.data!.hours[at]).toISOString() : null }
      })
      const pass: Record<string, number> = {}, blk: Record<string, number> = {}
      for (const r of tl.data.guards) if (r[1] === at) { pass[r[0]] = (pass[r[0]] ?? 0) + r[3]; blk[r[0]] = (blk[r[0]] ?? 0) + r[4] }
      for (const b of bridges) { const p = pass[b.id] ?? 0, k = blk[b.id] ?? 0; blockedShare[b.id] = p + k ? k / (p + k) : 0 }
    }
    const zog = { ...zog0 }
    if (sc > 0) {
      const keys = bridges.map((b) => b.id)
      const extra: MGateway[] = []
      for (let i = 0; i < sc; i++) {
        const id = `!5c${(0x100000 + i).toString(16)}`
        const wave = at == null ? 1 : 0.45 + 0.55 * Math.sin((at + i) / 3.2) ** 2
        const p = Math.floor((1800 * rnd(i + 3) ** 3 + 20) * wave)
        const k1 = keys[Math.floor(rnd(i + 11) * keys.length)]
        const cells: Record<string, Cell> = { [k1]: { packets: p, unique_pkts: Math.floor(p * 0.4), first_wins: Math.floor(p * 0.5), dup_copies: Math.floor(p * 0.3), first_win_pct: 50 } }
        if (rnd(i + 21) > 0.62) { const k2 = keys[Math.floor(rnd(i + 31) * keys.length)]; if (k2 !== k1) cells[k2] = { packets: Math.floor(p * 0.5), unique_pkts: 0, first_wins: 2, dup_copies: 9, first_win_pct: 10 } }
        const z = rnd(i + 61) > 0.78 ? 'own' : rnd(i + 71) > 0.88 ? 'unknown' : 'external'
        zog[id] = z
        extra.push({ gateway_id: id, name: id, badge: 'G', quality: 'ok', node_status: z === 'unknown' ? 'unknown' : 'known', kind: 'mqtt', trust: z === 'own' ? 'trusted' : z === 'unknown' ? 'unknown' : 'observed',
          last_heard: new Date().toISOString(), cells, total: { packets: Object.values(cells).reduce((a, c) => a + c.packets, 0), unique_pkts: 0, first_wins: 0, dup_copies: 0, first_win_pct: 40 }, uniqueness: 0.3, bridges_heard: Object.keys(cells) })
      }
      gateways = [...gateways, ...extra]
    }
    return { gateways, bridges, zog, live: at == null, blockedShare, loading: !base, tl: tl.data }
  }, [mx.data, tl.data, zog0, at, sc]) // eslint-disable-line react-hooks/exhaustive-deps
}


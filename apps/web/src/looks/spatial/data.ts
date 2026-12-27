/* Слой данни на облика „Пространствен“: един модел на мрежата (мостове = линии, гейтове = спирки)
 * за избрания момент — „сега“ или час от Машината на времето.
 * Всичко през useLive/liveStore (дедупликация, кеш); не се прави собствен fetch/setInterval. */
import { scopeQs, useScope } from '../../core/scope'
import { useEffect, useMemo, useReducer } from 'react'
import { liveStore, useLive } from '../../core/live'
import { setHours, useSpatial } from './store'
import { hhmm } from '../_shared/fmt'
import { peekTitle } from '../../names'

export const DIRECT = 'direct'

/* — суров API — */
export type Bridge = { id: string; name: string; enabled: boolean; direction: string; role: string | null; health: string; remote_host: string
  last_error: string | null; region_filter: string | null; rate_limit_per_min: number; counters: Record<string, number> }
export type Cell = { packets: number; unique_pkts: number; first_wins: number; dup_copies: number; first_win_pct: number | null }
export type MGateway = { gateway_id: string; name: string; badge: string; quality: string; node_status: string; kind: string; trust: string
  last_heard: string | null; cells: Record<string, Cell>; total: Cell; uniqueness: number; bridges_heard: string[] }
export type MBridge = { id: string; name: string; direct: boolean; gateways: number; only_here: number; total: Cell }
export type Matrix = { hours: number; bridges: MBridge[]; gateways: MGateway[]; totals: Cell; summary: { via_1: number; via_2: number; via_3plus: number; direct_only: number; gateways: number } }
export type Flow = { src: string; dst: string; allow: number; deny: number; monitor: number; src_label: string; dst_label: string; total: number; policy?: string | null }
export type Anom = { id: number; kind: string; subject: string; score: number; explain: string; first_ts: string; last_ts: string; status: string
  occurrences: number; culprit: { id: string; name: string; type: string } | null; details?: any }
export type TL = { hours: string[]; gw: [string, string, number, number, number, number, number][]; guards: [string, number, string, number, number, number][]; zones: [number, string, string, string, number][] }

export const useBridges = (interval = 6000) => useLive<Bridge[]>('/v1/bridges', { interval })
export const useMatrix = (hours: number) => useLive<Matrix>(`/v1/gateways/matrix?hours=${hours}${scopeQs(useScope())}`, { interval: 15_000 })
export const useTimeline = () => useLive<TL>('/v1/timeline?hours=24', { interval: 30_000 })
export const useAnoms = (limit = 100) => useLive<{ anomalies: Anom[]; counts: { open: number } }>(`/v1/analytics/anomalies?limit=${limit}`, { interval: 12_000 })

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

/* — защити — */
export type GWin = { pass: number; block: number; would_block: number }
export type Sample = { ts: string; topic: string; from: string | null; gateway: string | null; reason: string; verdict: string }
export type Guard = { guard: string; order: number; enabled: boolean; mode: 'enforce' | 'monitor'; params: Record<string, unknown>
  counters: { m1: GWin; m15: GWin; h24: GWin }; last_hit_ts: string | null; samples: Sample[] }
export type Totals = { received: number; passed: number; blocked: number }
export type GuardsData = { bridge_id: string; role: string; region_filter: string | null; active: boolean; direction: string; guards: Guard[]
  totals: { m1: Totals; m15: Totals; h24: Totals } }
export const GUARD_IDS = ['malformed', 'echo', 'own_gateway_echo', 'loop_via_mqtt', 'hop_sanity', 'stale', 'size_max', 'portnum', 'ok_to_mqtt', 'pki_private', 'channel', 'region',
  'same_bridge_dup', 'cross_bridge_dup', 'sample', 'rate_node', 'rate_gateway', 'rate_bridge'] as const

export type Mode = 'stop' | 'count' | 'off'
export interface GStat { guard: string; order: number; mode: Mode; pass: number; block: number; would: number; reached: number
  /** колко от входа е останало след тази защита (0..1) */ after: number; spike: boolean; samples: Sample[]; last: string | null; params: Record<string, unknown> }
export const modeOf = (g: { enabled: boolean; mode: string }): Mode => (!g.enabled ? 'off' : g.mode === 'enforce' ? 'stop' : 'count')

export const useGuards = (id: string | undefined, interval = 5000) => useLive<GuardsData>(id ? `/v1/bridges/${encodeURIComponent(id)}/guards` : null, { interval })

/** Статистика по защитите на мост: „сега“ = последните 15 мин от API; минало = избраният час от timeline. */
export function guardStats(g: GuardsData | undefined, tl: TL | undefined, bridgeId: string, hourIdx: number): { stats: GStat[]; received: number; blocked: number; passed: number; window: 'h24' | 'hour' } {
  const cfg = [...(g?.guards ?? [])].sort((a, b) => a.order - b.order)
  const hist = hourIdx >= 0 && tl
  const byGuard: Record<string, [number, number, number]> = {}
  if (hist) for (const r of tl!.guards) if (r[0] === bridgeId && r[1] === hourIdx) byGuard[r[2]] = [r[3], r[4], r[5]]
  const stats: GStat[] = cfg.map((c) => {
    const w = hist ? { pass: byGuard[c.guard]?.[0] ?? 0, block: byGuard[c.guard]?.[1] ?? 0, would_block: byGuard[c.guard]?.[2] ?? 0 } : c.counters.h24
    const m1 = c.counters.m1.block, avg = c.counters.m15.block / 15
    return { guard: c.guard, order: c.order, mode: modeOf(c), pass: w.pass, block: w.block, would: w.would_block, reached: w.pass + w.block, after: 0,
      spike: !hist && m1 >= 20 && m1 > avg * 3, samples: c.samples, last: c.last_hit_ts, params: c.params }
  })
  const received = hist ? (byGuard._total ? byGuard._total[0] + byGuard._total[1] : (stats[0]?.reached ?? 0)) : (g?.totals.h24.received ?? stats[0]?.reached ?? 0)
  const blocked = hist ? (byGuard._total?.[1] ?? stats.reduce((a, s) => a + s.block, 0)) : (g?.totals.h24.blocked ?? stats.reduce((a, s) => a + s.block, 0))
  let flow = received
  for (const s of stats) { flow = Math.max(0, flow - (s.mode === 'stop' ? s.block : 0)); s.after = received > 0 ? flow / received : 1 }
  return { stats, received, blocked, passed: Math.max(0, received - blocked), window: hist ? 'hour' : 'h24' }
}

/* — модел на мрежата — */
export interface GwCell { p: number; u: number; w: number; d: number }
export interface GwNode {
  id: string; name: string; badge: string; trust: string; kind: string; nodeStatus: string; zone: 'own' | 'external' | 'unknown'
  lastHeard: string | null; cells: Record<string, GwCell>; packets: number; unique: number; wins: number; dups: number
  /** ключове на линиите, през които е чут в момента (по ред на линиите) */ lines: string[]; silent: boolean; synthetic?: boolean
  /** симулация „Затвори линията“: спирката изчезва (чува се само през затворената линия) / сменя пътя */ lost?: boolean; rerouted?: boolean
}
export interface BrNode { key: string; name: string; direct: boolean; enabled: boolean; health: string; direction: string; role: string | null; regionFilter: string | null
  lastError: string | null; gateways: number; packets: number; only: number; received: number; blocked: number; stats: GStat[]; spikes: number; stops: number; counts: number; offs: number }
export interface NetModel {
  ready: boolean; live: boolean; at: number | null; hourIdx: number; hours: number[]; hourLabel: string
  bridges: BrNode[]; gateways: GwNode[]; flows: Flow[]; anomalies: Anom[]
  totals: { ears: number; gateways: number; active: number; blocked: number; received: number; interchange: number; unique: number; anomalies: number; denied: number }
  series: { t: number; ears: number; blocked: number; anomalies: number; /** получени на мостовете (основата на дела спрени) */ received: number }[]
  summary: { via1: number; via2: number; via3: number; directOnly: number }
}

const scaleCount = (): number => { try { return Math.min(300, Math.max(0, parseInt(new URLSearchParams(location.search).get('scale') ?? '0', 10) || 0)) } catch { return 0 } }
const rnd = (i: number) => { const x = Math.sin(i * 9301 + 49297) * 233280; return x - Math.floor(x) }

export function hourLabelOf(ms: number | null, lang: string): string {
  if (ms == null) return ''
  const d = new Date(ms)
  const day = d.toLocaleDateString(lang === 'bg' ? 'bg-BG' : 'en-GB', { weekday: 'short', day: '2-digit', month: '2-digit' })
  const h = hhmm(d)
  return `${day} ${h}`
}

export function useZoneOfGateway(): Record<string, string> {
  const rows = useMany<{ gateways: { gateway_id: string }[] }>(['/v1/zones/own/members'], 60_000)
  return useMemo(() => { const o: Record<string, string> = {}; (rows[0]?.gateways ?? []).forEach((g) => { o[g.gateway_id] = 'own' }); return o }, [rows[0]]) // eslint-disable-line react-hooks/exhaustive-deps
}

export function useNet(lang: string): NetModel {
  const sp = useSpatial()
  const br = useBridges()
  const m24 = useMatrix(24)
  const m1 = useMatrix(1)
  const tl = useTimeline()
  const an = useAnoms()
  const zoneOf = useZoneOfGateway()
  const flowsLive = useLive<{ flows: Flow[] }>('/v1/zones/flows?hours=24', { interval: 15_000 })
  const ids = (br.data ?? []).map((b) => b.id)
  const gds = useMany<GuardsData>(ids.map((id) => `/v1/bridges/${encodeURIComponent(id)}/guards`), 6000)
  const hours = useMemo(() => (tl.data?.hours ?? []).map((h) => Date.parse(h)), [tl.data])
  useEffect(() => { setHours(hours) }, [hours])
  const hourIdx = sp.at == null ? -1 : hours.indexOf(sp.at)
  const live = hourIdx < 0
  const scale = scaleCount()

  return useMemo(() => {
    const ready = !!(br.data && m24.data && tl.data)
    const bridgesRaw = br.data ?? []
    const keyOrder = [DIRECT, ...bridgesRaw.map((b) => b.id)]

    // клетки по гейт за избрания момент
    const cellsBy: Record<string, Record<string, GwCell>> = {}
    const put = (g: string, b: string, c: GwCell) => { ((cellsBy[g] ??= {})[b] ??= { p: 0, u: 0, w: 0, d: 0 }); const x = cellsBy[g][b]; x.p += c.p; x.u += c.u; x.w += c.w; x.d += c.d }
    // „сега“ = последните 24 ч (структурата и дебелините); минал час = само този час от историята
    if (live) for (const g of m24.data?.gateways ?? []) for (const [b, c] of Object.entries(g.cells)) put(g.gateway_id, b, { p: c.packets, u: c.unique_pkts, w: c.first_wins, d: c.dup_copies })
    else for (const r of tl.data?.gw ?? []) if (r[2] === hourIdx) put(r[0], r[1], { p: r[3], u: r[4], w: r[5], d: r[6] })

    const meta: Record<string, MGateway> = {}
    for (const g of m24.data?.gateways ?? []) meta[g.gateway_id] = g
    for (const g of m1.data?.gateways ?? []) meta[g.gateway_id] ??= g
    for (const id of Object.keys(cellsBy)) meta[id] ??= { gateway_id: id, name: id, badge: '?', quality: 'unknown', node_status: 'unknown', kind: 'mqtt', trust: 'observed', last_heard: null, cells: {}, total: {} as Cell, uniqueness: 0, bridges_heard: [] }

    const gateways: GwNode[] = Object.values(meta).map((m) => {
      const cells = cellsBy[m.gateway_id] ?? {}
      const lines = keyOrder.filter((k) => (cells[k]?.p ?? 0) > 0)
      let packets = 0, unique = 0, wins = 0, dups = 0
      for (const c of Object.values(cells)) { packets += c.p; unique += c.u; wins += c.w; dups += c.d }
      const zone = (zoneOf[m.gateway_id] as 'own') ?? (m.node_status === 'unknown' ? 'unknown' : 'external')
      return { id: m.gateway_id, name: peekTitle(m.gateway_id, m.name), badge: m.badge, trust: m.trust, kind: m.kind, nodeStatus: m.node_status, zone, lastHeard: m.last_heard,
        cells, packets, unique, wins, dups, lines, silent: packets === 0 }
    })

    // синтетични гейтове — само за проверка на мащаба (?scale=N)
    if (scale > 0) {
      const lineKeys = keyOrder.length ? keyOrder : [DIRECT]
      for (let i = 0; i < scale; i++) {
        const id = `!5c${(0x100000 + i).toString(16)}`
        const wave = 0.45 + 0.55 * Math.sin(((hourIdx < 0 ? 24 : hourIdx) + i) / 3.2) ** 2
        const base = Math.floor((1500 * rnd(i + 3) ** 3 + 20) * wave)
        const k1 = lineKeys[Math.floor(rnd(i + 11) * lineKeys.length)]
        const cells: Record<string, GwCell> = { [k1]: { p: base, u: Math.floor(base * rnd(i + 5) * 0.6), w: Math.floor(base * 0.6), d: Math.floor(base * 0.3) } }
        if (rnd(i + 21) > 0.62) { const k2 = lineKeys[Math.floor(rnd(i + 31) * lineKeys.length)]; if (k2 !== k1) cells[k2] = { p: Math.floor(base * 0.5), u: 0, w: 5, d: 9 } }
        if (rnd(i + 41) > 0.93) { const k3 = lineKeys[Math.floor(rnd(i + 51) * lineKeys.length)]; if (!cells[k3]) cells[k3] = { p: 40, u: 0, w: 1, d: 2 } }
        const lines = lineKeys.filter((k) => (cells[k]?.p ?? 0) > 0)
        const packets = Object.values(cells).reduce((a, c) => a + c.p, 0)
        const z: GwNode['zone'] = rnd(i + 61) > 0.8 ? 'own' : rnd(i + 71) > 0.86 ? 'unknown' : 'external'
        gateways.push({ id, name: `${['Vitosha', 'Lyulin', 'Rila', 'Pirin', 'Rodopi', 'Balkan', 'Struma', 'Maritsa'][i % 8]}-${i + 1}`, badge: z === 'unknown' ? '?' : 'G', trust: z === 'own' ? 'trusted' : 'observed',
          kind: 'mqtt', nodeStatus: z === 'unknown' ? 'unknown' : 'known', zone: z, lastHeard: null, cells, packets, unique: Math.floor(packets * 0.3), wins: 0, dups: 0, lines, silent: false, synthetic: true })
      }
    }
    gateways.sort((a, b) => b.packets - a.packets || a.id.localeCompare(b.id))

    const mb: Record<string, MBridge> = {}
    for (const b of m24.data?.bridges ?? []) mb[b.id] = b
    const bridges: BrNode[] = keyOrder.map((key) => {
      const raw = bridgesRaw.find((b) => b.id === key)
      const direct = key === DIRECT
      const g = direct ? undefined : gds[ids.indexOf(key)]
      const gs = direct ? { stats: [] as GStat[], received: 0, blocked: 0 } : guardStats(g, tl.data, key, hourIdx)
      const members = gateways.filter((x) => (x.cells[key]?.p ?? 0) > 0)
      const only = members.filter((x) => x.lines.length === 1).length
      const packets = members.reduce((a, x) => a + (x.cells[key]?.p ?? 0), 0)
      const st = gs.stats
      return { key, name: direct ? '' : raw?.name ?? mb[key]?.name ?? key.slice(0, 8), direct, enabled: direct ? true : !!raw?.enabled, health: direct ? 'up' : raw?.health ?? 'unknown',
        direction: direct ? 'inbound' : raw?.direction ?? '', role: raw?.role ?? null, regionFilter: raw?.region_filter ?? null, lastError: raw?.last_error ?? null,
        gateways: members.length, packets, only, received: direct ? packets : gs.received, blocked: gs.blocked, stats: st,
        spikes: st.filter((s) => s.spike).length, stops: st.filter((s) => s.mode === 'stop').length, counts: st.filter((s) => s.mode === 'count').length, offs: st.filter((s) => s.mode === 'off').length }
    })

    // потоци на зоните
    let flows: Flow[] = []
    if (live) flows = flowsLive.data?.flows ?? []
    else {
      const agg: Record<string, Flow> = {}
      for (const r of tl.data?.zones ?? []) {
        if (r[0] !== hourIdx) continue
        const k = `${r[1]}>${r[2]}`
        const f = (agg[k] ??= { src: r[1], dst: r[2], allow: 0, deny: 0, monitor: 0, src_label: r[1], dst_label: r[2], total: 0 })
        ;(f as any)[r[3]] += r[4]; f.total += r[4]
      }
      flows = Object.values(agg).sort((a, b) => b.total - a.total)
    }

    // аномалии, активни в избрания час
    const aAll = an.data?.anomalies ?? []
    const anomalies = live ? aAll.filter((a) => a.status === 'open') : aAll.filter((a) => Date.parse(a.first_ts) < hours[hourIdx] + 3600e3 && Date.parse(a.last_ts) >= hours[hourIdx])

    // серия по часове за времевата лента
    const series = hours.map((t0, i) => {
      let ears = 0, blocked = 0, received = 0
      for (const r of tl.data?.gw ?? []) if (r[2] === i) ears += r[3]
      for (const r of tl.data?.guards ?? []) if (r[1] === i && r[2] === '_total') { blocked += r[4]; received += r[3] + r[4] }
      const an2 = aAll.filter((a) => Date.parse(a.first_ts) < t0 + 3600e3 && Date.parse(a.last_ts) >= t0).length
      return { t: t0, ears, blocked, anomalies: an2, received }
    })

    const active = gateways.filter((g) => !g.silent)
    const sum = { via1: 0, via2: 0, via3: 0, directOnly: 0 }
    for (const g of active) {
      const n = g.lines.filter((k) => k !== DIRECT).length
      if (n === 0) sum.directOnly++; else if (n === 1) sum.via1++; else if (n === 2) sum.via2++; else sum.via3++
    }
    const nonDirect = bridges.filter((b) => !b.direct)
    const totals = {
      ears: gateways.reduce((a, g) => a + g.packets, 0), gateways: gateways.length, active: active.length,
      blocked: nonDirect.reduce((a, b) => a + b.blocked, 0), received: nonDirect.reduce((a, b) => a + b.received, 0),
      interchange: sum.via2 + sum.via3, unique: active.filter((g) => g.lines.length === 1).length,
      anomalies: anomalies.length, denied: flows.reduce((a, f) => a + f.deny, 0),
    }
    return { ready, live, at: live ? null : hours[hourIdx], hourIdx, hours, hourLabel: live ? '' : hourLabelOf(hours[hourIdx], lang), bridges, gateways, flows, anomalies, totals, series, summary: sum }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [br.data, m24.data, m1.data, tl.data, an.data, flowsLive.data, zoneOf, hourIdx, scale, lang, gds.map((g) => (g ? g.totals.h24.received + g.totals.m1.blocked + g.guards.filter((x) => x.enabled).length * 1e9 + g.guards.filter((x) => x.mode === 'enforce').length * 1e7 : -1)).join(',')])
}

/** „Затвори линията“ — какво остава от мрежата без линия `key` (без да пипа нищо истинско) */
export function closeLine(net: NetModel, key: string): NetModel {
  const gateways = net.gateways.map((g) => {
    if (!g.lines.includes(key)) return g
    if (g.lines.length === 1) return { ...g, lost: true }
    const cells = { ...g.cells }; delete cells[key]
    return { ...g, cells, lines: g.lines.filter((k) => k !== key), rerouted: true, packets: g.packets - (g.cells[key]?.p ?? 0) }
  })
  const bridges = net.bridges.map((b) => (b.key === key ? { ...b, packets: 0, received: 0 } : b))
  return { ...net, gateways, bridges }
}

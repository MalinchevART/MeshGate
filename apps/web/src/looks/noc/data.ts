/* Слой данни на облика: серии по минути от защитите на мостовете (единственият истински времеви ред в API-то),
 * събития-карфици (аномалии, одит, критични), всичко през useLive/liveStore (дедупликация и кеш). */
import { scopeQs, useScope } from '../../core/scope'
import { can } from '../../core/perms'
import { actName } from '../../core/actions'
import { getLang, t } from '../../i18n/core'
import { useEffect, useMemo, useReducer } from 'react'
import { useLive, liveStore } from '../../core/live'
import { useShell } from '../shellContext'
import { useNoc } from './store'
import type { Win } from './store'
import { cleanWhy } from '../_shared/text'
import type { ScoreInfo } from '../../components/GwScore'

export type Bridge = { id: string; name: string; enabled: boolean; direction: string; role: string | null; health: string; remote_host: string; last_error: string | null
  region_filter: string | null; rate_limit_per_min: number; counters: Record<string, number> }
export type CRow = { minute: string; guard: string; pass: number; block: number; would_block: number }
export type Counters = { hours: number; series: CRow[] }
export type Anom = { id: number; kind: string; subject: string; score: number; explain: string; first_ts: string; last_ts: string; status: string
  occurrences: number; culprit: { id: string; name: string; type: string } | null; details?: any }

/** По-малко от 12 мин → 1 мин; иначе ~90 колони */
export function bucketMs(range: number): number {
  const m = Math.round(range / 90 / 60e3) * 60e3
  return Math.max(60e3, m)
}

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

export interface Pulse {
  t0: number; t1: number; step: number; n: number
  recv: number[]; blk: number[]; would: number[]
  bridges: { id: string; name: string; recv: number[]; blk: number[]; guards: Record<string, number[]> }[]
  guards: Record<string, number[]>
  ready: boolean
}

function emptyPulse(t0: number, t1: number, step: number): Pulse {
  const n = Math.max(1, Math.ceil((t1 - t0) / step))
  return { t0, t1, step, n, recv: new Array(n).fill(0), blk: new Array(n).fill(0), would: new Array(n).fill(0), bridges: [], guards: {}, ready: false }
}

/** Серии за последния обхват (range) от всички мостове; четката само ги „приближава“ (кропва) в страниците. */
export function usePulse(): Pulse & { loading: boolean } {
  const { range, now } = useNoc()
  const br = useLive<Bridge[]>('/v1/bridges', { interval: 8000 })
  const hrs = Math.max(1, Math.ceil(range / 3600e3))
  const ids = (br.data ?? []).map((b) => b.id)
  const rows = useMany<Counters>(ids.map((id) => `/v1/bridges/${encodeURIComponent(id)}/counters?hours=${hrs}`), 10_000)
  return useMemo(() => {
    const step = bucketMs(range)
    const t1 = Math.ceil(now / step) * step
    const t0 = t1 - Math.ceil(range / step) * step
    const p = emptyPulse(t0, t1, step)
    ;(br.data ?? []).forEach((b, i) => {
      const bp = { id: b.id, name: b.name, recv: new Array(p.n).fill(0), blk: new Array(p.n).fill(0), guards: {} as Record<string, number[]> }
      for (const r of rows[i]?.series ?? []) {
        const k = Math.floor((new Date(r.minute).getTime() - t0) / step)
        if (k < 0 || k >= p.n) continue
        if (r.guard === '_total') { bp.recv[k] += r.pass + r.block; bp.blk[k] += r.block; p.recv[k] += r.pass + r.block; p.blk[k] += r.block; p.would[k] += r.would_block }
        else {
          const g = (bp.guards[r.guard] ??= new Array(p.n).fill(0)); g[k] += r.block
          const gg = (p.guards[r.guard] ??= new Array(p.n).fill(0)); gg[k] += r.block
        }
      }
      p.bridges.push(bp)
    })
    p.ready = !!br.data && rows.every((r) => r != null || ids.length === 0)
    return Object.assign(p, { loading: !p.ready })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [range, Math.floor(now / 15000), br.data, rows.map((r) => (r ? r.series.length : -1)).join(',')])
}

export type Pin = { id: string; kind: 'anomaly' | 'config' | 'event'; t: number; t2?: number; sev: 'danger' | 'warning' | 'info'; label: string; sub?: string
  link?: string; focus?: { gateway?: string; node?: string; bridge?: string } }

/** Карфици: аномалии (+ одит на промените, ако потребителят има право) */
export function usePins(): Pin[] {
  const an = useLive<{ anomalies: Anom[] }>('/v1/analytics/anomalies?limit=100', { interval: 15_000 })
  const { me } = useShell()
  // одитът е за администратори — за останалите заявката дава 403 на всяка страница, затова не се прави
  const au = useLive<{ items: { ts: string; username: string | null; action: string; entity: string; entity_id: string }[] }>(can(me.perms, 'audit') ? '/v1/admin/audit?limit=80' : null, { interval: 30_000 })
  return useMemo(() => {
    const out: Pin[] = []
    for (const a of an.data?.anomalies ?? []) {
      const sev = a.score > 100 ? 'danger' : a.score > 20 ? 'warning' : 'info'
      const isGw = a.kind.includes('gw') || a.kind.includes('gateway')
      out.push({ id: `a${a.id}`, kind: 'anomaly', t: new Date(a.first_ts).getTime(), t2: new Date(a.last_ts).getTime(), sev, label: (() => { const k = `noc.ak.${a.kind}`, v = t(k); return v === k ? a.kind : v })(),
        sub: cleanWhy(a.explain), link: '/monitor', focus: a.culprit && a.culprit.type !== 'port' ? (isGw || a.culprit.type === 'gateway' ? { gateway: a.culprit.id } : { node: a.culprit.id }) : undefined })
    }
    for (const x of au.data?.items ?? []) {
      if (x.action.startsWith('auth.')) continue
      out.push({ id: `c${x.ts}${x.action}`, kind: 'config', t: new Date(x.ts).getTime(), sev: 'info', label: actName(x.action, getLang()), sub: `${x.username ?? '—'} · ${x.entity} ${x.entity_id ?? ''}`.trim() })
    }
    return out.sort((a, b) => a.t - b.t)
  }, [an.data, au.data])
}

/** Брой/сума в прозорец [w.from, w.to] от серия на пулса */
export function sliceIdx(p: Pulse, w: Win): [number, number] {
  const a = Math.max(0, Math.floor((w.from - p.t0) / p.step))
  const b = Math.min(p.n, Math.max(a + 1, Math.ceil((w.to - p.t0) / p.step)))
  return [a, b]
}
export const sum = (v: number[], a = 0, b = v.length) => { let s = 0; for (let i = a; i < b; i++) s += v[i] || 0; return s }

/* — матрица, потоци, зони (само часови прозорци — API-то на тези панели е почасово) — */
export type Cell = { packets: number; unique_pkts: number; first_wins: number; dup_copies: number; first_win_pct: number | null }
export type MGateway = { gateway_id: string; name: string; badge: string; quality: string; node_status: string; kind: string; trust: 'trusted' | 'observed' | 'unknown' | string; last_heard: string | null
  cells: Record<string, Cell>; total: Cell; uniqueness: number; bridges_heard: string[]; score?: number | null; score_info?: ScoreInfo | null }
export type MBridge = { id: string; name: string; direct: boolean; gateways: number; only_here: number; total: Cell; score?: number | null; score_info?: ScoreInfo | null }
export type Matrix = { hours: number; bridges: MBridge[]; gateways: MGateway[]; totals: Cell; summary: { via_1: number; via_2: number; via_3plus: number; direct_only: number; gateways: number } }
export type Flow = { src: string; dst: string; allow: number; deny: number; monitor: number; src_label: string; dst_label: string; total: number }
export type Flows = { hours: number; flows: Flow[] }
export const useMatrix = (hours: number) => useLive<Matrix>(`/v1/gateways/matrix?hours=${hours}${scopeQs(useScope())}`, { interval: 15_000 })
export const useFlows = (hours: number) => useLive<Flows>(`/v1/zones/flows?hours=${hours}`, { interval: 15_000 })
export function useZoneOfGateway(): Record<string, string> {
  const rows = useMany<{ gateways: { gateway_id: string }[] }>(['/v1/zones/external/members', '/v1/zones/own/members'], 60_000)
  const out: Record<string, string> = {}
  ;['external', 'own'].forEach((z, i) => (rows[i]?.gateways ?? []).forEach((g) => { out[g.gateway_id] = z }))
  return out
}

/* — скорост и норма (пулсът показва скорост/мин и дял спряно, не натрупване) — */
export const median = (v: number[]) => { const a = v.filter((x) => Number.isFinite(x)).sort((x, y) => x - y); return a.length ? (a.length % 2 ? a[(a.length - 1) / 2] : (a[a.length / 2 - 1] + a[a.length / 2]) / 2) : 0 }
export interface Norm { share: (number | null)[]; rate: number[]; med: number; hi: number; lo: number; rateMed: number; rateHi: number; spike: boolean[]; surge: boolean[] }
/** норма за последните 24 ч (10-минутни кофи от всички мостове) — „обичайното“, с което се сравнява избраният прозорец */
export function useBaseline(): { med: number; hi: number; lo: number; rateMed: number; n: number } {
  const br = useLive<Bridge[]>('/v1/bridges', { interval: 8000 })
  const ids = (br.data ?? []).map((b) => b.id)
  const rows = useMany<Counters>(ids.map((id) => `/v1/bridges/${encodeURIComponent(id)}/counters?hours=24`), 60_000)
  return useMemo(() => {
    const B = 10 * 60e3, m = new Map<number, [number, number]>()
    rows.forEach((r) => (r?.series ?? []).forEach((x) => { if (x.guard !== '_total') return; const k = Math.floor(new Date(x.minute).getTime() / B); const c = m.get(k) ?? [0, 0]; c[0] += x.pass + x.block; c[1] += x.block; m.set(k, c) }))
    const v = [...m.values()].filter((c) => c[0] > 0)
    const sh = v.map((c) => (c[1] / c[0]) * 100)
    const med = median(sh), mad = median(sh.map((x) => Math.abs(x - med))) * 1.4826, band = Math.max(6, 3 * mad)
    return { med, hi: Math.min(100, med + band), lo: Math.max(0, med - band), rateMed: median(v.map((c) => c[0] / 10)), n: v.length }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows.map((r) => (r ? r.series.length : -1)).join(',')])
}

/** дял спряно по кофи + норма (медиана ± 3 MAD, поне ±6 пр.п.) — червено само над горната граница */
export function useNorm(p: Pulse): Norm {
  const base = useBaseline()
  return useMemo(() => {
    const stepMin = p.step / 60e3
    const rate = p.recv.map((v) => v / stepMin)
    const share = p.recv.map((v, i) => (v > 0 ? (p.blk[i] / v) * 100 : null))
    const vals = share.filter((x): x is number => x != null)
    let med = median(vals)
    const mad = median(vals.map((x) => Math.abs(x - med))) * 1.4826
    const band = Math.max(6, 3 * mad)
    let rateMed = median(rate.filter((x) => x > 0))
    let hi = Math.min(100, med + band), lo = Math.max(0, med - band)
    if (base.n >= 20) { med = base.med; hi = base.hi; lo = base.lo; rateMed = base.rateMed }
    const rateHi = rateMed * 2.2
    return { share, rate, med, hi, lo, rateMed, rateHi, spike: share.map((x) => x != null && x > hi && vals.length > 8), surge: rate.map((x) => rateMed > 0 && x > rateHi) }
  }, [p, base])
}

/** 24 часа на час (за общите графики): общо / спряно / по защита / по мост. Часовете са кръгли (начало на часа). */
export interface Day24 { t0: number; step: number; recv: number[]; blk: number[]; /** по минути (общо за всички мостове) — за сянката „преди час“ */ mins: { t: number; step: number; recv: number; blk: number }[]; guards: Record<string, number[]>; bridges: { id: string; name: string; recv: number[]; blk: number[] }[]; ready: boolean }
export function useDay24(): Day24 {
  const { now } = useNoc()
  const br = useLive<Bridge[]>('/v1/bridges', { interval: 30_000 })
  const ids = (br.data ?? []).map((b) => b.id)
  const rows = useMany<Counters>(ids.map((id) => `/v1/bridges/${encodeURIComponent(id)}/counters?hours=24`), 60_000)
  return useMemo(() => {
    const step = 3600e3, t1 = Math.ceil(now / step) * step, t0 = t1 - 24 * step
    const z = () => new Array(24).fill(0)
    const d: Day24 = { t0, step, recv: z(), blk: z(), mins: [], guards: {}, bridges: [], ready: !!br.data }
    const mm = new Map<number, { t: number; step: number; recv: number; blk: number }>()
    ;(br.data ?? []).forEach((b, i) => {
      const bp = { id: b.id, name: b.name, recv: z(), blk: z() }
      for (const r of rows[i]?.series ?? []) {
        const k = Math.floor((new Date(r.minute).getTime() - t0) / step)
        if (k < 0 || k >= 24) continue
        if (r.guard === '_total') {
          bp.recv[k] += r.pass + r.block; bp.blk[k] += r.block; d.recv[k] += r.pass + r.block; d.blk[k] += r.block
          const tm = new Date(r.minute).getTime(), q = mm.get(tm) ?? { t: tm, step: 60e3, recv: 0, blk: 0 }
          q.recv += r.pass + r.block; q.blk += r.block; mm.set(tm, q)
        }
        else (d.guards[r.guard] ??= z())[k] += r.block
      }
      d.bridges.push(bp)
    })
    d.mins = [...mm.values()]
    return d
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [Math.floor(now / 60000), br.data, rows.map((r) => (r ? r.series.length : -1)).join(',')])
}

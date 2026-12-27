/* Данни и помощници за „Мониторинг“ (обзор · време · полезност) — общи за NOC и Метро.
 * Само логика: без разметка и без цветове; облиците рисуват по свой начин. */
import { useMemo } from 'react'
import { useLive } from '../../../core/live'
import { navigate } from '../../../core/router'
import { t } from '../../../i18n'
import { SNR_STEPS, snrTone, snrVar } from '../../../core/mon'
import type { Snr } from '../../../core/mon'

export type Bucket = { hour: string; count: number }
export type Family = { family: string; count: number }
export type Battery = { node: string; battery: number; ts: string }
export type RuleStat = { name: string; enabled: boolean; matched: number; forwarded: number; errors: number; last_fired_at: string | null }
export type Overview = { buckets: Bucket[]; families: Family[]; batteries: Battery[]; rules: RuleStat[]; mesh_deduped?: number }
export type FacetType = { type: string; count: number }
export type Mark = { ts: string; kind: string; label: string }

/** едно място за всички данни на обзора; всеки поток се опреснява на 30 сек */
export function useOverview() {
  const ov = useLive<Overview>('/v1/stats/overview?hours=24', { interval: 30_000 })
  const fac = useLive<{ types: FacetType[] }>('/v1/packets/facets?hours=24', { interval: 30_000 })
  const topo = useLive<{ edges: unknown[]; nodes: number }>('/v1/devices/topology?hours=24', { interval: 60_000 })
  const an = useLive<{ events: Mark[] }>('/v1/anomalies?hours=24', { interval: 30_000 })
  return { ov: ov.data, types: fac.data?.types, topo: topo.data, marks: an.data?.events ?? [], loading: ov.loading && !ov.data }
}

/** вид на пакет → кратко име (речникът на облика; непознатият вид се показва както е) */
export function pktType(ty: string): string {
  const k = `noc.pt.${ty === 'text' ? 'plain' : ty.replace('meshtastic-', '')}`
  const v = t(k as any)
  return v === k ? ty.replace('meshtastic-', '') : v
}

/** семейство теми → четимо име: „msh/EU_868/2/e/LongFast“ → „Meshtastic EU_868 — LongFast“ */
export function familyLabel(fam: string): string {
  const toks = fam.split('/')
  if (fam.startsWith('msh/')) {
    const i = toks.findIndex((x) => x === 'e' || x === 'c' || x === 'json')
    return `Meshtastic ${toks[1] || ''} — ${i >= 0 && toks[i + 1] ? toks[i + 1] : toks[3] || ''}`
  }
  const net = toks.slice(0, 2).join('/')
  const last = toks[toks.length - 1]
  const kind = ({ up: 'ops.fam_up', pos: 'ops.fam_pos', msg: 'ops.fam_msg', priv: 'ops.fam_priv' } as Record<string, string>)[last]
  return `${net === 'mesh/emul' ? t('ops.fam_demo') : net} — ${kind ? t(kind as any) : last}`
}

/** семейство теми → филтър за Пакети (канал за Meshtastic, иначе по тема) */
export function familyQuery(fam: string): string {
  const toks = fam.split('/')
  if (fam.startsWith('msh/')) {
    const i = toks.findIndex((x) => x === 'e' || x === 'c' || x === 'json')
    if (i >= 0 && toks[i + 1]) return `channel=${encodeURIComponent(toks[i + 1])}`
  }
  return `topic=${encodeURIComponent(fam)}`
}

/** клик върху маркер на аномалия → къде водят доказателствата му */
export function markTarget(m: Mark): string {
  if (m.kind === 'deadletter') return '/packets?topic=deadletter%2F'
  if (m.kind.startsWith('notify')) return '/automation'
  if (m.kind === 'rule_publish') return '/routing'
  return '/dashboard'
}

export const batteryTone = (b: number): 'bad' | 'warn' | 'ok' => (b < 20 ? 'bad' : b < 50 ? 'warn' : 'ok')
export const toneColor = (x: 'bad' | 'warn' | 'ok' | 'none'): string => (x === 'bad' ? 'var(--status-danger)' : x === 'warn' ? 'var(--status-warning)' : x === 'ok' ? 'var(--status-success)' : 'var(--text-muted)')

/* ---------- Време: водопад + ефир-часовник ---------- */
export type WfCell = { t: string; n: number; snr: number | null; encrypted_only?: boolean }
export type WfEdge = { from: string; to: string; packets: number; cells: WfCell[] }
export type Waterfall = { hours: number; grain: 'hour' | 'day'; edges: WfEdge[] }

export function useWaterfall(hours: number) { return useLive<Waterfall>(`/v1/devices/waterfall?hours=${hours}`, { interval: 60_000 }) }

/** SNR → един от четирите цвята (core/mon.ts); праговете са от настройките, същите за Картата, Времето и Възлите. */
export function useSnrTone(): (snr: number | null | undefined) => Snr {
  const th = useLive<{ effective: Partial<typeof SNR_STEPS> }>('/v1/devices/map/thresholds')
  const steps = { ...SNR_STEPS, ...th.data?.effective }
  return (snr) => snrTone(snr, steps)
}
export const snrColor = snrVar

/** пълната ос от кофи — и празните: мълчанието е ЯВНО */
export function bucketAxis(hours: number, grain: 'hour' | 'day'): string[] {
  const out: string[] = []
  const now = new Date()
  if (grain === 'hour') {
    now.setUTCMinutes(0, 0, 0)
    for (let i = hours - 1; i >= 0; i--) out.push(new Date(now.getTime() - i * 3600_000).toISOString().slice(0, 13))
  } else {
    now.setUTCHours(0, 0, 0, 0)
    for (let i = Math.ceil(hours / 24) - 1; i >= 0; i--) out.push(new Date(now.getTime() - i * 86_400_000).toISOString().slice(0, 10))
  }
  return out
}
export const bucketMs = (k: string): number => Date.parse(k.length === 10 ? `${k}T00:00:00Z` : `${k}:00:00Z`)

export function useCellIndex(wf: Waterfall | undefined) {
  return useMemo(() => {
    const m = new Map<string, WfCell>()
    const len = wf?.grain === 'hour' ? 13 : 10
    for (const e of wf?.edges ?? []) for (const c of e.cells) m.set(`${e.from}>${e.to}@${c.t.slice(0, len)}`, c)
    return m
  }, [wf])
}

/** клик върху клетка/ред → пакетите на подателя */
export const drillNode = (node: string) => navigate(`/packets?from=${encodeURIComponent(node)}`)

/* ---------- Полезност: фунията ---------- */
export type Funnel = { hours: number; air: number; decoded: number; captured: number; delivered: number; deadletter: number }
export const FUNNEL_LEVELS = ['air', 'decoded', 'captured', 'delivered', 'deadletter'] as const
export type FunnelKey = (typeof FUNNEL_LEVELS)[number]
export const FUNNEL_GO: Record<FunnelKey, string> = { air: '/packets', decoded: '/packets?topic=msh%2F', captured: '/routing', delivered: '/routing', deadletter: '/packets?topic=deadletter%2F' }
export function useFunnel(hours: number) { return useLive<Funnel>(`/v1/stats/funnel?hours=${hours}`, { interval: 30_000 }) }

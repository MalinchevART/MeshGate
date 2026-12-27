/* „Входяща кутия на вниманието“ (идея от minimal, пренесена в стила на NOC): всяка карта е ЕДИН въпрос с едно действие.
 * Свързана е с четката на пулса — избереш ли прозорец, остават само въпросите от него. Провайдерът е в шела, затова
 * горната лента казва „N неща чакат теб“ на всяка страница. J/K — опашка, „По-късно“ крие карта за 4 ч, „Защо ми го показваш?“ е във всяка карта. */
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { api } from '../../api'
import { useToast } from '../../components/ui'
import { FilterButton } from '../../components/FilterModal'
import type { FilterContext } from '../../components/FilterModal'
import { EntityChip } from '../../components/kit'
import { entityColor } from '../../core/colors'
import { useLive } from '../../core/live'
import { navigate } from '../../core/router'
import { t, useLang } from '../../i18n'
import type { Me } from '../../core/types'
import { useGuardsMany, guardName } from './guards'
import type { Anom, Bridge } from './data'
import { span, useNoc } from './store'
import { ago, num } from './viz'
import { can } from '../../core/perms'
import { PORTS_PATH, portOf } from '../_shared/ops/incident'
import { cleanWhy, isUuid } from '../_shared/text'
import { WhyButton } from '../_shared/WhyButton'

export function Chip({ c }: { c: { kind: 'node' | 'gateway' | 'bridge'; id: string; name?: string } }) {
  const br = useLive<Bridge[]>(c.kind === 'bridge' ? '/v1/bridges' : null, { interval: 30_000 })
  if (c.kind !== 'bridge') return <EntityChip kind={c.kind} id={c.id} name={c.name} />
  const found = (br.data ?? []).find((b) => b.id === c.id)?.name
  const name = found ?? (c.name && !isUuid(c.name) ? c.name : t('noc.bridge_fallback', { id: c.id.slice(0, 4) }))
  return <button type="button" className="noc-brow__btn" title={c.id} style={{ ['--c' as any]: entityColor('bridge', c.id) }} onClick={() => navigate(`/bridges/${c.id}`)}><i />{name}</button>
}

export type Card = {
  id: string; kind: 'anomaly' | 'unknown' | 'guard' | 'spike' | 'bridge'; sev: 'danger' | 'warn' | 'info'; rank: number
  title: string; story: string; t0?: number; t1?: number; metric?: { v: string; l: string }
  chip?: { kind: 'node' | 'gateway' | 'bridge'; id: string; name?: string }
  why: string; filter?: FilterContext; to?: string; toLabel?: string; report?: number; anomId?: number; run?: { label: string; fn: () => Promise<void> }
}

/* „Внимание“ на таблото е сгънато; „N неща чакат теб“ от всяка страница го отваря. Помни се в браузъра. */
const AK = 'mg.noc.att', AE = 'mg:noc-att'
const attIs = () => { try { return localStorage.getItem(AK) === '1' } catch { return false } }
export const setAtt = (v: boolean) => { try { localStorage.setItem(AK, v ? '1' : '0') } catch { /* само за този път */ } window.dispatchEvent(new CustomEvent(AE, { detail: v })) }
export const openAtt = () => setAtt(true)
export function useAttOpen(): boolean { const [v, set] = useState(attIs); useEffect(() => { const f = (e: Event) => set((e as CustomEvent<boolean>).detail); window.addEventListener(AE, f); return () => window.removeEventListener(AE, f) }, []); return v }

const LS = 'mg_noc_snooze'
const readSn = (): Record<string, number> => { try { return JSON.parse(localStorage.getItem(LS) || '{}') } catch { return {} } }
const SN_H = 4

interface Ctx { cards: Card[]; all: Card[]; snoozed: number; snooze: (id: string) => void; unsnooze: () => void; refresh: () => void }
const C = createContext<Ctx | null>(null)
export function useAttention(): Ctx { const v = useContext(C); if (!v) throw new Error('AttentionProvider missing'); return v }

const tr = (k: string, fb: string) => { const v = t(k); return v === k ? fb : v }

export function AttentionProvider({ me, children }: { me: Me; children: ReactNode }) {
  useLang()
  const s = useNoc()
  const an = useLive<{ anomalies: Anom[] }>('/v1/analytics/anomalies?limit=100', { interval: 10_000 })
  const br = useLive<Bridge[]>('/v1/bridges', { interval: 8000 })
  const unk = useLive<{ total?: number; nodes: { node: string; packets: number; gateways: number; first_ts: string; last_ts: string }[] }>('/v1/nodes/unknown', { interval: 30_000 })
  const ids = (br.data ?? []).map((b) => b.id)
  const gd = useGuardsMany(ids, 12_000)
  const [sn, setSn] = useState(readSn)
  const [tick, setTick] = useState(0)
  const canOp = can(me.perms, 'dashboard', 'operate')
  const refresh = useCallback(() => setTick((x) => x + 1), [])
  const snooze = useCallback((id: string) => { const n = { ...readSn(), [id]: Date.now() + SN_H * 3600e3 }; try { localStorage.setItem(LS, JSON.stringify(n)) } catch { /* ok */ } setSn(n) }, [])
  const unsnooze = useCallback(() => { try { localStorage.removeItem(LS) } catch { /* ok */ } setSn({}) }, [])

  const all = useMemo(() => {
    const out: Card[] = []
    const opened = (an.data?.anomalies ?? []).filter((a) => a.status === 'open').sort((x, y) => y.score - x.score)
    const seenKind = new Map<string, number>()
    opened.forEach((a) => seenKind.set(a.kind, (seenKind.get(a.kind) ?? 0) + 1))
    const firstOf = new Set<string>()
    for (const a of opened) {
      const n = seenKind.get(a.kind) ?? 1
      if (n > 3) { if (firstOf.has(a.kind)) continue; firstOf.add(a.kind) }
      const gw = a.kind.includes('gw') || a.kind.includes('gateway') || a.culprit?.type === 'gateway'
      const isBr = a.kind === 'bridge_degraded'
      const bn = (id: string, fb?: string) => (br.data ?? []).find((b) => b.id === id || b.name === id)?.name ?? fb ?? id
      const port = portOf(a), adm = can(me.perms, 'admin')
      const ctx: FilterContext | undefined = port != null ? { portnum: port } : a.culprit ? (gw ? { gateway_id: a.culprit.id } : isBr ? undefined : { from: a.culprit.id }) : undefined
      out.push({
        id: `an${a.id}`, kind: 'anomaly', sev: a.score > 100 ? 'danger' : a.score > 20 ? 'warn' : 'info', rank: 100 + a.score,
        title: (n > 3 ? `${n}× ` : '') + tr(`noc.ak.${a.kind}`, a.kind), story: cleanWhy((n > 3 ? `${a.explain} ${t('noc.att.similar', { n: n - 1 })}` : a.explain)), t0: new Date(a.first_ts).getTime(), t1: new Date(a.last_ts).getTime(),
        metric: { v: String(Math.round(a.score)), l: t('noc.anom.score') },
        chip: a.culprit && port == null ? { kind: gw ? 'gateway' : isBr ? 'bridge' : 'node', id: a.culprit.id, name: isBr ? bn(a.culprit.id, a.culprit.name) : a.culprit.name } : undefined,
        why: t('noc.why.anomaly', { n: a.occurrences, s: Math.round(a.score) }), filter: ctx,
        // шумен възел над прага за спиране: системата е пуснала филтър В НАБЛЮДЕНИЕ — картата води към него (там е „Спира наистина“)
        to: port != null ? (adm ? PORTS_PATH : `/anomalies/${a.id}`) : a.kind === 'noisy_node' && a.details?.filter_id ? `/filters?id=${encodeURIComponent(a.details.filter_id)}` : gw ? `/gateways/${encodeURIComponent(a.subject)}` : isBr ? '/bridges' : `/nodes/${encodeURIComponent(a.subject)}`,
        toLabel: port != null ? t(adm ? 'att.port_name' : 'att.port_see') : a.kind === 'noisy_node' && a.details?.filter_id ? t('noc.att.noisy_filter') : t('noc.open_profile'),
        report: a.kind === 'misconfig_gw' ? a.id : undefined, anomId: a.id,
      })
    }
    const un = unk.data
    if (un && (un.total ?? un.nodes.length) > 0) {
      const top = [...un.nodes].sort((a, b) => b.packets - a.packets)[0]
      out.push({ id: 'unk', kind: 'unknown', sev: 'warn', rank: 60, title: t('noc.att.unknown', { n: un.total ?? un.nodes.length }), story: t('noc.att.unknown_story', { n: num(top.packets), g: top.gateways }),
        chip: { kind: 'node', id: top.node }, why: t('noc.why.unknown'), to: '/nodes', toLabel: t('noc.att.see_unknown') })
    }
    for (const b of br.data ?? []) {
      const g = gd[b.id]
      if (!g) continue
      const cand = [...g.guards].filter((x) => x.enabled && x.mode === 'monitor').sort((a, c) => c.counters.h24.would_block - a.counters.h24.would_block)[0]
      const spk = [...g.guards].filter((x) => x.enabled && x.counters.m1.block >= 20 && x.counters.m1.block > (x.counters.m15.block / 15) * 3).sort((a, c) => c.counters.m1.block - a.counters.m1.block)[0]
      for (const x of g.guards) {
        if (x === cand && x.counters.h24.would_block >= 1500)
          out.push({ id: `gd${b.id}${x.guard}`, kind: 'guard', sev: 'info', rank: 40 + Math.min(20, x.counters.h24.would_block / 400), title: t('noc.att.guard_count', { g: guardName(x.guard), b: b.name }),
            story: t('noc.att.guard_story', { n: num(x.counters.h24.would_block) }), chip: { kind: 'bridge', id: b.id, name: b.name }, metric: { v: num(x.counters.h24.would_block), l: t('noc.att.would') },
            why: t('noc.why.guard'), to: `/bridges/${encodeURIComponent(b.id)}`, toLabel: t('noc.open_bridge'),
            run: canOp ? { label: t('noc.att.enforce'), fn: async () => { await api(`/v1/bridges/${encodeURIComponent(b.id)}/guards/${x.guard}`, { method: 'PATCH', body: JSON.stringify({ mode: 'enforce' }) }); refresh() } } : undefined })
        const m1 = x.counters.m1.block, avg = x.counters.m15.block / 15
        if (x === spk)
          out.push({ id: `sp${b.id}${x.guard}`, kind: 'spike', sev: 'danger', rank: 150, title: t('noc.att.spike', { g: guardName(x.guard), b: b.name }), story: t('noc.att.spike_story', { n: m1, a: num(avg, 0) }),
            chip: { kind: 'bridge', id: b.id, name: b.name }, why: t('noc.why.spike'), to: `/bridges/${encodeURIComponent(b.id)}`, toLabel: t('noc.open_bridge') })
      }
    }
    return out.sort((a, b) => b.rank - a.rank)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [an.data, br.data, unk.data, gd, canOp, tick])

  const now = Date.now()
  const cards = useMemo(() => {
    const w = span(s)
    return all.filter((c) => !(sn[c.id] && sn[c.id] > now) && (c.t0 == null || !s.win || (c.t1! >= w.from && c.t0 <= w.to)))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [all, sn, s.win?.from, s.win?.to, Math.floor(now / 30_000)])
  const snoozed = all.filter((c) => sn[c.id] && sn[c.id] > now).length
  return <C.Provider value={{ cards, all, snoozed, snooze, unsnooze, refresh }}>{children}</C.Provider>
}

/** Карта-въпрос: едно действие, „По-късно“, „Защо ми го показваш?“ */
export function AttCard({ c, me, active, onSnooze }: { c: Card; me: Me; active?: boolean; onSnooze: () => void }) {
  const toast = useToast()
  const [why, setWhy] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  return (
    <article className={`noc-att noc-att--${c.sev}${active ? ' is-active' : ''}`} data-card={c.id}>
      <header>
        <span className={`noc-att__sev ${c.sev}`} aria-hidden>▲</span>
        <h3>{c.title}</h3>
        {c.t0 != null && <span className="noc-dim">{ago(c.t0)}</span>}
        {c.metric && <span className="noc-att__m" title={c.metric.l}><b>{c.metric.v}</b><small>{c.metric.l}</small></span>}
      </header>
      <p>{c.story}</p>
      {c.chip && <div className="noc-att__chip"><Chip c={c.chip} /></div>}
      <div className="noc-att__act">
        {c.run && <button type="button" className="noc-act noc-act--primary" disabled={busy} onClick={async () => { setBusy(true); setErr(null); try { await c.run!.fn(); toast.push('success', t('noc.att.done', { a: c.run!.label, t: c.title })) } catch (e: any) { setErr(e.message) } finally { setBusy(false) } }}>{c.run.label}</button>}
        {c.filter && <FilterButton me={me} context={c.filter} label={`⛔ ${t('noc.filter')}`} />}
        {c.report != null && <button type="button" className="noc-act" onClick={() => navigate(`/anomalies/${c.report}`)}>{t('owner.button')}</button>}
        {c.to && <button type="button" className="noc-act" onClick={() => navigate(c.to!)}>{c.toLabel} →</button>}
        {c.anomId != null && c.report == null && <button type="button" className="noc-act" onClick={() => navigate(`/anomalies/${c.anomId}`)}>{t('noc.att.anomaly_page')} →</button>}
        <button type="button" className="noc-link" onClick={onSnooze}>{t('noc.att.later')}</button>
        <WhyButton className="noc-link" open={why} onToggle={() => setWhy(!why)} />
      </div>
      {why && <div className="noc-att__why">{c.why}</div>}
      {err && <div className="noc-err">{err}</div>}
    </article>
  )
}

/** Панел за таблото (дясна колона) — и „N неща чакат теб“ чипът за шела */
export function AttentionPanel({ me, max = 4, skip }: { me: Me; max?: number; /** вече показаното горе като водеща новина */ skip?: string }) {
  useLang()
  const { cards: all, snooze, snoozed, unsnooze } = useAttention(), cards = all.filter((c) => c.id !== skip)
  const [i, setI] = useState(0)
  const s = useNoc()
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tg = e.target as HTMLElement | null
      if (tg && /^(INPUT|TEXTAREA|SELECT)$/.test(tg.tagName)) return
      if (e.ctrlKey || e.metaKey || e.altKey) return
      if (e.key === 'j' || e.key === 'J') setI((x) => Math.min(cards.length - 1, x + 1))
      else if (e.key === 'k' || e.key === 'K') setI((x) => Math.max(0, x - 1))
    }
    window.addEventListener('keydown', onKey); return () => window.removeEventListener('keydown', onKey)
  }, [cards.length])
  const start = Math.min(i, Math.max(0, cards.length - max))
  const shown = cards.slice(start, start + max)
  if (!cards.length) return (
    <div className="noc-calm"><span className="ok">✓</span><div><strong>{s.win ? t('noc.att.calm_win') : t('noc.att.calm')}</strong><div className="noc-dim">{t('noc.att.calm_sub')}</div></div>
      {snoozed > 0 && <button type="button" className="noc-link" onClick={unsnooze}>{t('noc.att.snoozed', { n: snoozed })}</button>}</div>
  )
  return (
    <div className="noc-attlist">
      {shown.map((c, k) => <AttCard key={c.id} c={c} me={me} active={start + k === i} onSnooze={() => snooze(c.id)} />)}
      <div className="noc-attlist__foot noc-dim">
        <span>{start + 1}–{start + shown.length} / {cards.length}</span>
        <button type="button" className="noc-link" onClick={() => setI(Math.max(0, i - max))} disabled={start === 0}>‹ K</button>
        <button type="button" className="noc-link" onClick={() => setI(Math.min(cards.length - 1, start + max))} disabled={start + max >= cards.length}>J ›</button>
        {snoozed > 0 && <button type="button" className="noc-link" onClick={unsnooze}>{t('noc.att.snoozed', { n: snoozed })}</button>}
      </div>
    </div>
  )
}

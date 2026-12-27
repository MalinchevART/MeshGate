/* „Какво чака теб“ — входяща кутия на вниманието (идеи 7 и 14 от арбитъра, в метро езика):
 * всеки сигнал е ВЪПРОС с едно действие, „Защо ми го показваш?“ и „По-късно (4 ч)“.
 * Източници: аномалиите, защитите в „само брои“ с попадения, скоковете, непознатите гейтове.
 * Подобните се групират („3× наводнение“). Опашката се обхожда с J/K, Enter = действието. */
import { useRef, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { api } from '../../api'
import { EntityChip, Glyph, Tip } from '../../components/kit'
import { FilterModal } from '../../components/FilterModal'
import type { FilterContext } from '../../components/FilterModal'
import { liveStore, useLive } from '../../core/live'
import { can } from '../../core/perms'
import { navigate } from '../../core/router'
import type { Me } from '../../core/types'
import { t, useLang } from '../../i18n'
import { useDo } from '../_shared/admin/common'
import { PORTS_PATH, portOf } from '../_shared/ops/incident'
import { useShell } from '../shellContext'
import type { NetModel } from './data'
import { BridgeChip, ago, num } from './kit'

export type Tone = 'bad' | 'warn' | 'info' | 'ok'
export interface ACard {
  id: string; tone: Tone; icon: string; title: string; why: string; detail?: string; score: number; ts?: string | null; group?: string
  who?: { kind: 'gateway' | 'node' | 'bridge'; id: string; name: string }
  act?: { kind: 'filter'; label: string; ctx: FilterContext } | { kind: 'guard'; label: string; bridge: string; guard: string } | { kind: 'nav'; label: string; to: string }
  open?: string
  report?: number
  anomId?: number
  count?: number
}

/** обясненията от бекенда носят UUID на моста в скоби — махаме го (имена, не ID) */
export { cleanWhy } from '../_shared/text'
import { cleanWhy } from '../_shared/text'
import { WhyButton } from '../_shared/WhyButton'

const SNOOZE_KEY = 'sp-snooze'
function readSnooze(): Record<string, number> { try { return JSON.parse(localStorage.getItem(SNOOZE_KEY) ?? '{}') } catch { return {} } }
let snoozeVer = 0
const snoozeSubs = new Set<() => void>()
export function snooze(id: string, hours = 4) {
  try { const s = readSnooze(); s[id] = Date.now() + hours * 3600e3; localStorage.setItem(SNOOZE_KEY, JSON.stringify(s)) } catch { /* без памет — само за сесията */ }
  snoozeVer++; snoozeSubs.forEach((f) => f())
}
function useSnooze(): Record<string, number> {
  const [, set] = useState(0)
  useEffect(() => { const f = () => set(snoozeVer); snoozeSubs.add(f); return () => { snoozeSubs.delete(f) } }, [])
  return readSnooze()
}

/** сглобява картите от модела на мрежата (за избрания момент) */
export function useAttention(net: NetModel): { cards: ACard[]; hidden: number } {
  useLang()
  const sn = useSnooze()
  const { me } = useShell()
  // „непознати“ — като в NOC: възли без име/ключ от /v1/nodes/unknown (един източник; едно и също число „чакат теб“ в двата облика)
  const unkN = useLive<{ total?: number; nodes: { node: string; packets: number }[] }>('/v1/nodes/unknown', { interval: 30_000 })
  const all = useMemo(() => {
    const out: ACard[] = []
    const bn = (id: string) => net.bridges.find((b) => b.key === id)?.name ?? id.slice(0, 8)
    for (const a of net.anomalies) {
      const cul = a.culprit
      const isGw = cul?.type === 'gateway' || a.kind.includes('gw') || a.kind === 'gateway_silent'
      const isBr = cul?.type === 'bridge' || a.kind === 'bridge_degraded'
      const name = cul?.name ?? a.subject
      const base = { id: `an:${a.id}`, anomId: a.id, why: cleanWhy(a.explain), score: a.score, ts: a.last_ts, group: a.kind,
        who: cul && cul.type !== 'port' ? { kind: (isBr ? 'bridge' : isGw ? 'gateway' : 'node') as 'bridge' | 'gateway' | 'node', id: cul.id, name } : undefined }
      if (a.kind === 'flood') out.push({ ...base, tone: 'bad', icon: '⚡', title: t('sp2.att.flood', { n: name }), act: cul ? { kind: 'filter', label: t('sp2.att.do_filter'), ctx: { from: cul.id } } : undefined, open: cul ? `/nodes/${encodeURIComponent(cul.id)}` : undefined })
      else if (a.kind === 'noisy_node') {
        // Е1 т.3: жълто = „погледни го“; над прага за спиране — филтър в наблюдение, „Спира наистина“ е в Филтри
        const fid = a.details?.filter_id as string | undefined
        out.push({ ...base, tone: a.details?.level === 'stop' ? 'bad' : 'warn', icon: '📢', title: t(a.details?.level === 'stop' ? 'sp2.att.noisy_stop' : 'sp2.att.noisy', { n: name }),
          act: fid ? { kind: 'nav', label: t('noc.att.noisy_filter'), to: `/filters?id=${encodeURIComponent(fid)}` } : cul ? { kind: 'filter', label: t('sp2.att.do_filter'), ctx: { from: cul.id } } : undefined,
          open: cul ? `/nodes/${encodeURIComponent(cul.id)}` : undefined })
      }
      else if (a.kind === 'gateway_silent') out.push({ ...base, tone: 'warn', icon: '🔇', title: t('sp2.att.silent', { n: name }), act: cul ? { kind: 'nav', label: t('sp2.att.do_profile'), to: `/gateways/${encodeURIComponent(cul.id)}` } : undefined })
      else if (a.kind === 'gateway_deaf') out.push({ ...base, tone: 'warn', icon: '🎧', title: t('sp2.att.deaf', { n: name }), act: cul ? { kind: 'nav', label: t('sp2.att.do_profile'), to: `/gateways/${cul.id}` } : undefined })
      else if (a.kind === 'bridge_degraded') out.push({ ...base, tone: 'bad', icon: '⛓', title: t('sp2.att.bridge', { n: cul ? bn(cul.id) : name }), act: cul ? { kind: 'nav', label: t('sp2.att.do_bridge'), to: `/bridges/${cul.id}` } : undefined })
      else if (a.kind === 'unknown_port') {
        const port = portOf(a), adm = can(me.perms, 'admin')
        out.push({ ...base, tone: 'warn', icon: '❓', title: t('sp2.att.port', { n: a.subject }),
          act: { kind: 'nav', label: t(adm ? 'att.port_name' : 'att.port_see'), to: adm ? PORTS_PATH : `/anomalies/${a.id}` }, open: port != null ? `/anomalies/${a.id}` : undefined })
      }
      else if (a.kind === 'spoof') out.push({ ...base, tone: 'bad', icon: '🎭', title: t('sp2.att.spoof', { n: name }), act: cul ? { kind: 'filter', label: t('sp2.att.do_filter'), ctx: isGw ? { gateway_id: cul.id } : { from: cul.id } } : undefined })
      else out.push({ ...base, report: a.kind === 'misconfig_gw' ? a.id : undefined, tone: 'warn', icon: '⚙', title: t('sp2.att.misconf', { n: name }), act: cul ? { kind: 'filter', label: t('sp2.att.do_filter'), ctx: isGw ? { gateway_id: cul.id } : { from: cul.id } } : undefined, open: cul ? (isGw ? `/gateways/${encodeURIComponent(cul.id)}` : `/nodes/${encodeURIComponent(cul.id)}`) : undefined })
    }
    for (const b of net.bridges) {
      if (b.direct) continue
      // като в NOC: само водещата защита „само брои“ на моста и само ако щеше да спре поне 1500; един скок на мост
      const cand = net.live ? [...b.stats].filter((x) => x.mode === 'count').sort((x, y) => y.would - x.would)[0] : undefined
      const spk1 = net.live ? b.stats.find((x) => x.spike) : undefined
      for (const s of b.stats) {
        if (s.mode === 'count' && s.would > 0 && (!net.live || (s === cand && s.would >= 1500))) out.push({ id: `cnt:${b.key}:${s.guard}`, tone: 'info', icon: '👁', group: 'count', score: Math.min(90, 10 + Math.log10(1 + s.would) * 15),
          title: t('sp2.att.count', { g: t(`noc.g.${s.guard}`), b: b.name, n: num(s.would) }), why: t('sp2.att.count_why', { g: t(`noc.g.${s.guard}`), w: t(`noc.g.${s.guard}.without`) }),
          who: { kind: 'bridge', id: b.key, name: b.name }, act: { kind: 'guard', label: t('sp2.att.do_guard'), bridge: b.key, guard: s.guard }, open: `/bridges/${b.key}?g=${s.guard}` })
        if (s.spike && (!net.live || s === spk1)) out.push({ id: `spk:${b.key}:${s.guard}`, tone: 'warn', icon: '📈', group: 'spike', score: 80, title: t('sp2.att.spike', { g: t(`noc.g.${s.guard}`), b: b.name }),
          why: t('sp2.att.spike_why'), who: { kind: 'bridge', id: b.key, name: b.name }, act: { kind: 'nav', label: t('sp2.att.do_bridge'), to: `/bridges/${b.key}?g=${s.guard}` } })
      }
    }
    const un = unkN.data, unN = un ? (un.total ?? un.nodes.length) : 0
    if (net.live && un && unN > 0) out.push({ id: 'unk:nodes', tone: 'warn', icon: '?', group: 'unknown', score: 60, title: t('noc.att.unknown', { n: unN }), why: t('noc.why.unknown'),
      act: { kind: 'nav', label: t('noc.att.see_unknown'), to: '/nodes' } })
    const unk = net.live ? [] : net.gateways.filter((g) => g.zone === 'unknown' && !g.silent && !g.synthetic)
    if (unk.length) out.push({ id: `unk:${unk.length}`, tone: 'warn', icon: '?', group: 'unknown', score: 60, title: t('sp2.att.unknown', { n: unk.length }), why: t('sp2.att.unknown_why', { l: unk.slice(0, 4).map((g) => g.name).join(', ') }),
      act: { kind: 'nav', label: t('sp2.att.do_who'), to: '/gateways?pk=unknown' } })
    out.sort((a, b) => (a.tone === 'bad' ? 0 : a.tone === 'warn' ? 1 : 2) - (b.tone === 'bad' ? 0 : b.tone === 'warn' ? 1 : 2) || b.score - a.score)
    // групиране на подобните: една карта на група + брояч
    const grouped: ACard[] = []
    const seen: Record<string, ACard> = {}
    // като в NOC: подобни аномалии се събират в една карта само когато са повече от 3 от един вид
    const kindN: Record<string, number> = {}
    for (const c of out) if (c.id.startsWith('an:') && c.group) kindN[c.group] = (kindN[c.group] ?? 0) + 1
    for (const c of out) {
      const isAn = c.id.startsWith('an:') && !!c.group
      const key = isAn ? (kindN[c.group!] > 3 ? `an-kind:${c.group}` : c.id) : c.group && c.group !== 'unknown' ? `${c.group}:${c.who?.kind === 'bridge' ? c.who.id : ''}` : c.id
      if (seen[key]) { seen[key].count = (seen[key].count ?? 1) + 1; continue }
      seen[key] = c; grouped.push(c)
    }
    void bn
    return grouped
  }, [net.anomalies, net.bridges, net.gateways, net.live, unkN.data])
  const now = Date.now()
  const cards = all.filter((c) => !(sn[c.id] > now))
  return { cards, hidden: all.length - cards.length }
}

export function ActBtn({ c, me, big }: { c: ACard; me: Me; big?: boolean }) {
  const [open, setOpen] = useState(false)
  const run = useDo()
  if (!c.act) return null
  const cls = `sp-btn sp-btn--go${big ? ' sp-btn--big' : ''}`
  if (c.act.kind === 'filter') {
    if (!can(me.perms, 'filters', 'operate')) return null
    const ctx = c.act.ctx
    return <>{<button type="button" className={cls} onClick={() => setOpen(true)}>⛔ {c.act.label}</button>}{open && <FilterModal context={ctx} me={me} onClose={() => setOpen(false)} />}</>
  }
  if (c.act.kind === 'guard') {
    const a = c.act
    if (!can(me.perms, 'bridges', 'operate')) return null
    const go = async () => { if (await run(() => api(`/v1/bridges/${encodeURIComponent(a.bridge)}/guards/${a.guard}`, { method: 'PATCH', body: JSON.stringify({ enabled: true, mode: 'enforce' }) }), t('sp.guard.saved'))) void liveStore.refresh(`/v1/bridges/${encodeURIComponent(a.bridge)}/guards`) }
    return <button type="button" className={cls} onClick={() => void go()}>✋ {a.label}</button>
  }
  const to = c.act.to
  return <button type="button" className={cls} onClick={() => navigate(to)}>{c.act.label} →</button>
}

function Who({ c }: { c: ACard }) {
  if (!c.who) return null
  return c.who.kind === 'bridge' ? <BridgeChip id={c.who.id} name={c.who.name} /> : <EntityChip kind={c.who.kind} id={c.who.id} name={c.who.name} />
}

/** водещата новина — най-тежкият въпрос, огромен; или „спокойно“ */
export function Headline({ c, me, net, calm, foot }: { c: ACard | undefined; me: Me; net: NetModel; calm: ReactNode; foot?: ReactNode }) {
  useLang()
  const [why, setWhy] = useState(false)
  if (!c) return <div className="sp-lead sp-lead--ok"><div className="sp-lead__k">✔ {t('sp2.lead.calm_k')}</div><h2>{t('sp2.lead.calm')}</h2><p>{calm}</p>{foot && <div className="sp-lead__foot">{foot}</div>}</div>
  return (
    <div className={`sp-lead sp-lead--${c.tone}`}>
      <div className="sp-lead__k"><span className="sp-lead__ico" aria-hidden="true">{c.icon}</span>{t('sp2.lead.kicker')}{c.count && c.count > 1 ? <em> · ×{c.count}</em> : null}{c.ts && <span className="sp-dim"> · {ago(c.ts)}</span>}{!net.live && <span className="sp-dim"> · {net.hourLabel}</span>}</div>
      <h2>{c.title}</h2>
      <p className="sp-lead__ev">{c.why}</p>
      <div className="sp-lead__who"><Who c={c} /></div>
      <div className="sp-lead__act">
        <ActBtn c={c} me={me} big />
        {c.report != null && <button type="button" className="sp-btn sp-btn--big" onClick={() => navigate(`/anomalies/${c.report}`)}>{t('owner.button')}</button>}
        {c.open && <button type="button" className="sp-btn sp-btn--big" onClick={() => navigate(c.open!)}>{t('sp.open')}</button>}
        <WhyButton className="sp-btn sp-btn--ghost" open={why} onToggle={() => setWhy(!why)} icon={<Glyph id="info" />} />
        <button type="button" className="sp-btn sp-btn--ghost" onClick={() => snooze(c.id)}>⏲ {t('sp2.att.later')}</button>
      </div>
      {why && <p className="sp-lead__why">{t('sp2.att.why_lead', { s: Math.round(c.score), k: t(`sp2.kind.${c.group ?? 'other'}`) })}</p>}
      {foot && <div className="sp-lead__foot">{foot}</div>}
    </div>
  )
}

/** опашката: останалите въпроси; J/K за избор, Enter отваря */
export function Inbox({ cards, me, hidden, limit = 6 }: { cards: ACard[]; me: Me; hidden: number; limit?: number }) {
  useLang()
  const [cur, setCur] = useState(0)
  const [why, setWhy] = useState<string | null>(null)
  const [n, setN] = useState(limit)
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      const tg = e.target as HTMLElement
      if (tg && (tg.tagName === 'INPUT' || tg.tagName === 'SELECT' || tg.tagName === 'TEXTAREA' || tg.isContentEditable)) return
      if (e.key === 'j' || e.key === 'J') { setCur((c) => Math.min(cards.length - 1, c + 1)); e.preventDefault() }
      if (e.key === 'k' || e.key === 'K') { setCur((c) => Math.max(0, c - 1)); e.preventDefault() }
    }
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [cards.length])
  const prevCur = useRef(cur)   // само при РЕАЛНА смяна на избраната карта (в dev StrictMode повтореният ефект иначе скролваше таблото при зареждане)
  useEffect(() => { if (prevCur.current === cur) return; prevCur.current = cur; document.querySelector(`[data-att="${cur}"]`)?.scrollIntoView({ block: 'nearest' }) }, [cur])
  if (!cards.length) return <div className="sp-empty">✔ {t('sp2.att.empty')}{hidden ? ` · ${t('sp2.att.snoozed', { n: hidden })}` : ''}</div>
  return (
    <div className="sp-inbox">
      <ol>
        {cards.slice(0, n).map((c, i) => (
          <li key={c.id} data-att={i} className={`sp-inbox__c sp-inbox__c--${c.tone}${i === cur ? ' cur' : ''}`} onClick={() => setCur(i)}>
            <div className="sp-inbox__h"><span className="sp-inbox__ico" aria-hidden="true">{c.icon}</span><b>{c.title}</b>{c.count && c.count > 1 && <em className="sp-inbox__n">×{c.count}</em>}</div>
            <div className="sp-inbox__w"><Who c={c} />{c.ts && <span className="sp-dim">{ago(c.ts)}</span>}</div>
            {why === c.id && <p className="sp-inbox__why">{c.why}</p>}
            <div className="sp-inbox__a">
              <ActBtn c={c} me={me} />
              {c.anomId != null && <button type="button" className="sp-btn sp-btn--sm sp-btn--ghost" onClick={(e) => { e.stopPropagation(); navigate(`/anomalies/${c.anomId}`) }}>{t('noc.att.anomaly_page')} →</button>}
              <Tip text={t('sp2.att.why_h')}><button type="button" className="sp-btn sp-btn--sm sp-btn--ghost" aria-expanded={why === c.id} onClick={(e) => { e.stopPropagation(); setWhy(why === c.id ? null : c.id) }}>{t('sp2.att.why')}</button></Tip>
              <button type="button" className="sp-btn sp-btn--sm sp-btn--ghost" onClick={(e) => { e.stopPropagation(); snooze(c.id) }}>⏲ {t('sp2.att.later')}</button>
            </div>
          </li>
        ))}
      </ol>
      <p className="sp-inbox__foot sp-dim">{cards.length > n && <button type="button" className="sp-btn sp-btn--sm" onClick={() => setN(n + 6)}>{t('sp.more_n', { n: cards.length - n })}</button>} <kbd>J</kbd>/<kbd>K</kbd> {t('sp2.att.keys')}{hidden ? ` · ${t('sp2.att.snoozed', { n: hidden })}` : ''}</p>
    </div>
  )
}

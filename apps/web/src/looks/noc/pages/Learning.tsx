/* Етап 7a/7b — опознаване на нова точка (навътре) и профили навън.
 * Нова точка първо само слуша; после по срока на нивото влизат общите канали (списък 1),
 * после вторичните познати (списък 2); непознат канал — само ръчно. Навън всяка точка има
 * профил: „общ“ (само списък 1), „приятели“ (1 + 2), „наш“ (всичко).
 * Всяко разширяване показва „Ще смениш X → Y“ и чака потвърждение. */
import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../../../api'
import { Tip } from '../../../components/kit'
import { useToast } from '../../../components/ui'
import { liveStore, useLive } from '../../../core/live'
import { can } from '../../../core/perms'
import { Link, navigate, useRoute } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { HelpQ } from '../../_shared/help'
import { Card, Kpi } from '../kit'
import { num } from '../viz'
import { dateHhmm } from '../../_shared/fmt'
import { KC, ZL } from './ZoneLadder'

export const LN = '/v1/learning'
type Phase = 'listen' | 'list1' | 'list2' | 'none'
type Prof = 'common' | 'friends' | 'own'
export type LPoint = {
  id: string; kind: 'gateway' | 'remote_bridge' | 'local_bridge'; ref_id: string; name: string; level: number
  phase: Phase; reason: 'auto' | 'hold' | 'released' | 'not_learning'; next_phase: Phase | null; next_at: string | null
  since: string; held: boolean; released_at: string | null; by: string | null
  profile: Prof; profile_set: Prof | null; profile_default: Prof; list2_block: string[]; factory_off: boolean; air: boolean
  unknown_24h: { channel: string; packets_24h: number }[]
}
type LLevel = { level: number; name: string; learning: boolean; h1: number | null; h2: number | null; mode: string; enabled: boolean; profile_default: Prof }
type Ch = { channel: string; source: string; packets_24h: number }
export type LData = { levels: LLevel[]; list1: Ch[]; list2: Ch[]; points: LPoint[]
  summary: { listen: number; list1: number; list2: number; held: number; released: number; learning_points: number }; now: string }

const PHASES = ['listen', 'list1', 'list2'] as const
const PROFS: Prof[] = ['common', 'friends', 'own']
const RANK: Record<Prof, number> = { common: 0, friends: 1, own: 2 }

function when(iso: string | null) {
  if (!iso) return t('ln.manual_only')
  const d = new Date(iso)
  const h = Math.max(0, (d.getTime() - Date.now()) / 3_600_000)
  return t('ln.in_h', { h: h < 1 ? '<1' : Math.round(h), at: dateHhmm(d) })
}

/** Е1ж: точка в опознаване „брои“ часовете — пръстенът се пълни от началото на фазата до следващата (опреснява се всяка минута) */
function LearnRing({ since, next, now }: { since: string; next: string | null; now: number }) {
  if (!next) return null
  const a = Date.parse(since), b = Date.parse(next)
  if (!(b > a)) return null
  const f = Math.max(0, Math.min(1, (now - a) / (b - a))), R = 10, C = 2 * Math.PI * R
  return (
    <svg width={26} height={26} className="ln-ring" role="img" aria-label={t('ln.ring', { p: Math.round(f * 100) })}>
      <title>{t('ln.ring', { p: Math.round(f * 100) })}</title>
      <circle cx={13} cy={13} r={R} className="ln-ring__bg" />
      <circle cx={13} cy={13} r={R} className="ln-ring__fg" strokeDasharray={`${(f * C).toFixed(1)} ${C.toFixed(1)}`} transform="rotate(-90 13 13)" />
    </svg>
  )
}

export function PhaseBadge({ p }: { p: Pick<LPoint, 'phase' | 'reason'> }) {
  const k = p.reason === 'hold' ? 'hold' : p.reason === 'released' ? 'released' : p.phase
  return (
    <Tip text={t(`ln.ph.${k}_h`)}>
      <span className={`ln-ph ln-ph--${p.phase}`} tabIndex={0}>{t(`ln.ph.${k}`)}</span>
    </Tip>
  )
}

type Pending = { id: string; name: string; body: Record<string, unknown>; from: string; to: string; warn: string; run?: () => Promise<void> }

/** Общото: действие върху точка с преглед „Ще смениш X → Y“ преди разширяване. */
function usePointAction(refresh: () => Promise<unknown>) {
  const toast = useToast()
  const [pending, setPending] = useState<Pending | null>(null)
  const [busy, setBusy] = useState(false)
  async function send(id: string, body: Record<string, unknown>, ok: string) {
    setBusy(true)
    try {
      await api(`${LN}/points/${encodeURIComponent(id)}`, { method: 'POST', body: JSON.stringify(body) })
      toast.push('success', ok)
      setPending(null)
      await refresh()
      await liveStore.refresh(ZL)
    } catch (e: any) { toast.push('danger', e.message) }
    finally { setBusy(false) }
  }
  async function confirm() {
    const p = pending
    if (!p) return
    if (p.run) { setBusy(true); try { await p.run() } finally { setBusy(false); setPending(null) } }
    else await send(p.id, p.body, t('ln.done.ok', { n: p.name }))
  }
  return { pending, setPending, busy, send, confirm }
}

function Confirm({ p, busy, onYes, onNo }: { p: Pending; busy: boolean; onYes: () => void; onNo: () => void }) {
  return (
    <div className="pt-preview ln-confirm" role="alertdialog" aria-label={t('ln.confirm')}>
      <b>{t('ln.will', { n: p.name, a: p.from, b: p.to })}</b>
      {p.warn && <span className="pt-warn">⚠ {p.warn}</span>}
      <div className="pt-actions">
        <button type="button" className="noc-act noc-act--primary" disabled={busy} onClick={onYes}>{t('ln.yes')}</button>
        <button type="button" className="noc-act" disabled={busy} onClick={onNo}>{t('ui.cancel')}</button>
      </div>
    </div>
  )
}

function phaseName(p: LPoint) {
  return t(`ln.ph.${p.reason === 'hold' ? 'hold' : p.reason === 'released' ? 'released' : p.phase}`)
}

/** Бутоните за една точка (и в картата на /points, и в картата на точката). */
function PointButtons({ p, isAdmin, canEdit, act }: { p: LPoint; isAdmin: boolean; canEdit: boolean; act: ReturnType<typeof usePointAction> }) {
  if (p.phase === 'none' || !canEdit) return null
  const ask = (body: Record<string, unknown>, to: string, warn = '') =>
    act.setPending({ id: p.id, name: p.name, body, from: phaseName(p), to, warn })
  return (
    <div className="ln-btns">
      {p.reason !== 'hold' && !p.factory_off && <Tip text={t('ln.b.hold_h')}><button type="button" className="noc-act" disabled={act.busy}
        onClick={() => void act.send(p.id, { action: 'hold' }, t('ln.done.hold', { n: p.name }))}>{t('ln.b.hold')}</button></Tip>}
      {isAdmin && p.reason !== 'released' && !p.factory_off && <Tip text={t('ln.b.release_h')}><button type="button" className="noc-act noc-act--primary" disabled={act.busy}
        onClick={() => ask({ action: 'release' }, t('ln.ph.released'), t('ln.warn.release'))}>{t('ln.b.release')}</button></Tip>}
      {/* махането на „Задръж“ пуска точката по сроковете — разширяване, само администратор, с преглед */}
      {p.reason === 'hold' && isAdmin && (
        <Tip text={t('ln.b.auto_h')}><button type="button" className="noc-act" disabled={act.busy}
          onClick={() => ask({ action: 'auto' }, t('ln.b.auto'), t('ln.warn.unhold'))}>{t('ln.b.auto')}</button></Tip>)}
      {p.reason === 'released' && (
        <Tip text={t('ln.b.auto_h')}><button type="button" className="noc-act" disabled={act.busy}
          onClick={() => void act.send(p.id, { action: 'auto' }, t('ln.done.auto', { n: p.name }))}>{t('ln.b.auto')}</button></Tip>)}
      {(p.reason !== 'hold' || isAdmin) && !p.factory_off && (
        <Tip text={t('ln.b.restart_h')}><button type="button" className="noc-act" disabled={act.busy}
          onClick={() => (p.reason === 'hold'
            ? ask({ action: 'restart' }, t('ln.ph.listen'), t('ln.warn.unhold'))
            : void act.send(p.id, { action: 'restart' }, t('ln.done.restart', { n: p.name })))}>{t('ln.b.restart')}</button></Tip>)}
    </div>
  )
}

function ProfileSelect({ p, isAdmin, canEdit, act }: { p: LPoint; isAdmin: boolean; canEdit: boolean; act: ReturnType<typeof usePointAction> }) {
  const out = p.kind === 'local_bridge' ? null : (p.kind === 'gateway' && !p.air ? 'noair' : 'ok')
  if (out === null) return <Tip text={t('ln.prof.lb_h')}><span className="pf-muted" tabIndex={0}>{t('ln.prof.lb')}</span></Tip>
  return (
    <div className="ln-prof">
      <select className="pf-in" value={p.profile_set ?? 'default'} disabled={!canEdit || act.busy}
        aria-label={t('ln.col.profile')}
        onChange={(e) => {
          const v = e.target.value as Prof | 'default'
          const to = v === 'default' ? p.profile_default : v
          const body = { profile: v }
          const label = `${t(`ln.prof.${to}`)}${v === 'default' ? ' · ' + t('ln.prof.by_level') : ''}`
          if (RANK[to] > RANK[p.profile]) {
            if (!isAdmin) return
            act.setPending({ id: p.id, name: p.name, body, from: t(`ln.prof.${p.profile}`), to: label, warn: t(`ln.warn.${to}`) })
          } else void act.send(p.id, body, t('ln.done.profile', { n: p.name, p: label }))
        }}>
        <option value="default" disabled={!isAdmin && RANK[p.profile_default] > RANK[p.profile]}>{t('ln.prof.default', { p: t(`ln.prof.${p.profile_default}`) })}</option>
        {PROFS.map((x) => <option key={x} value={x} disabled={!isAdmin && RANK[x] > RANK[p.profile]}>{t(`ln.prof.${x}`)}</option>)}
      </select>
      {p.factory_off && <Tip text={t('ln.prof.off_h')}><span className="pt-warn" tabIndex={0}>{t('ln.prof.off')}</span></Tip>}
      {out === 'noair' && <Tip text={t('ln.prof.noair_h')}><span className="pf-muted" tabIndex={0}>{t('ln.prof.noair')}</span></Tip>}
    </div>
  )
}

function Hours({ z, isAdmin, refresh }: { z: LLevel; isAdmin: boolean; refresh: () => Promise<unknown> }) {
  const toast = useToast()
  const [h1, setH1] = useState<string>(z.h1 == null ? '' : String(z.h1))
  const [h2, setH2] = useState<string>(z.h2 == null ? '' : String(z.h2))
  const [busy, setBusy] = useState(false)
  const v1 = h1.trim() === '' ? null : Number(h1)
  const v2 = h2.trim() === '' ? null : Number(h2)
  const changed = v1 !== z.h1 || v2 !== z.h2
  const bad = [v1, v2].some((v) => v != null && (!Number.isInteger(v) || v < 0 || v > 8760)) || (v1 != null && v2 != null && v2 < v1)
  async function save() {
    setBusy(true)
    try {
      await api(`${LN}/levels/${z.level}`, { method: 'POST', body: JSON.stringify({ h1: v1, h2: v2 }) })
      toast.push('success', t('ln.h.saved', { l: z.level }))
      await refresh()
    } catch (e: any) { toast.push('danger', e.message) }
    finally { setBusy(false) }
  }
  const fmt = (v: number | null) => v == null ? t('ln.manual_only') : t('ln.h.after', { h: v })
  return (
    <tr>
      <td><b>{z.level}</b> · {z.name}</td>
      <td>{isAdmin ? <input className="pf-in ln-h" inputMode="numeric" value={h1} placeholder={t('ln.manual_only')} onChange={(e) => setH1(e.target.value)} aria-label={t('ln.h.l1')} /> : fmt(z.h1)}</td>
      <td>{isAdmin ? <input className="pf-in ln-h" inputMode="numeric" value={h2} placeholder={t('ln.manual_only')} onChange={(e) => setH2(e.target.value)} aria-label={t('ln.h.l2')} /> : fmt(z.h2)}</td>
      <td><span className={`noc-tag ${z.mode === 'enforce' ? 'noc-tag--ok' : ''}`}>{t(z.enabled ? (z.mode === 'enforce' ? 'ln.mode.enforce' : 'ln.mode.watch') : 'ln.mode.off')}</span></td>
      <td className="r">{isAdmin && changed && (
        <span className="ln-hsave">
          <small>{t('ln.h.will', { a: `${fmt(z.h1)} / ${fmt(z.h2)}`, b: `${fmt(v1)} / ${fmt(v2)}` })}</small>
          <button type="button" className="noc-act noc-act--primary" disabled={busy || bad} onClick={() => void save()}>{t('ui.save')}</button>
        </span>)}
        {bad && <span className="pt-warn">{t('ln.h.bad')}</span>}
      </td>
    </tr>
  )
}

function Lists({ d, canEdit, isAdmin, refresh, ask }: { d: LData; canEdit: boolean; isAdmin: boolean; refresh: () => Promise<unknown>
  ask: (p: Pending) => void }) {
  const toast = useToast()
  const [add, setAdd] = useState('')
  const [to, setTo] = useState<1 | 2>(2)
  async function put(channel: string, list: 1 | 2) {
    try {
      await api(`${LN}/channels`, { method: 'POST', body: JSON.stringify({ channel, list }) })
      toast.push('success', t('ln.l.moved', { c: channel, l: list }))
      setAdd('')
      await refresh()
      await liveStore.refresh(KC)
    } catch (e: any) { toast.push('danger', e.message) }
  }
  // нов канал и 2 → 1 пускат повече трафик — само администратор, с преглед; 1 → 2 стеснява — веднага
  const widen = (channel: string, list: 1 | 2, isNew: boolean) => ask({
    id: '', name: channel, body: {}, from: isNew ? t('mv.unknown_ch') : t('mv.list', { l: 2 }), to: t('mv.list', { l: list }),
    warn: t(list === 1 ? 'ln.warn.to1' : 'ln.warn.new2'), run: () => put(channel, list),
  })
  const col = (n: 1 | 2, rows: Ch[]) => (
    <div>
      <b className="fz-sub">{t(`ln.l.t${n}`)}<HelpQ text={t(`ln.l.t${n}_h`)} /></b>
      {rows.length === 0 ? <div className="noc-empty">{t(n === 1 ? 'ln.l.empty1' : 'ln.l.empty')}</div> : (
        <div className="pf-row">{rows.map((c) => (
          <span key={c.channel} className={`fz-kc fz-kc--${c.source}`}>
            {c.channel}<small>{num(c.packets_24h)}</small>
            {canEdit && n === 1 && <Tip text={t('ln.l.to2_h')}>
              <button type="button" onClick={() => void put(c.channel, 2)} aria-label={t('ln.l.to2')}>→2</button></Tip>}
            {isAdmin && n === 2 && <Tip text={t('ln.l.to1_h')}>
              <button type="button" onClick={() => widen(c.channel, 1, false)} aria-label={t('ln.l.to1')}>→1</button></Tip>}
          </span>))}</div>
      )}
    </div>
  )
  const known = new Set([...d.list1, ...d.list2].map((c) => c.channel))
  const go = () => {
    const c = add.trim()
    if (!c) return
    if (known.has(c) && to === 2) { void put(c, 2); return }   // вече познат → в списък 2 = стеснява или не сменя нищо
    widen(c, to, !known.has(c))
  }
  return (
    <>
      <div className="fz-known">{col(1, d.list1)}{col(2, d.list2)}</div>
      {isAdmin && (
        <div className="pf-row fz-add">
          <input className="pf-in" value={add} onChange={(e) => setAdd(e.target.value)} placeholder={t('ln.l.add_ph')}
            onKeyDown={(e) => { if (e.key === 'Enter') go() }} />
          <div className="noc-seg" role="group" aria-label={t('ln.l.which')}>
            <button type="button" className={to === 1 ? 'on' : ''} onClick={() => setTo(1)}>{t('ln.l.t1s')}</button>
            <button type="button" className={to === 2 ? 'on' : ''} onClick={() => setTo(2)}>{t('ln.l.t2s')}</button>
          </div>
          <button type="button" className="noc-act" disabled={!add.trim()} onClick={go}>{t('ln.l.add')}</button>
        </div>
      )}
    </>
  )
}

/** Картата на страницата Точки (котва #learn). Фазата за филтъра е в адреса: ?learn=listen|list1|list2. */
export function LearningCard({ me }: { me: PageProps['me'] }) {
  useLang()
  const q = useLive<LData>(LN, { interval: 30_000 })
  const route = useRoute()
  const f = route.query.get('learn') as Phase | 'hold' | null
  const setF = (x: Phase | 'hold' | null) => {
    const qs = new URLSearchParams(route.query)
    if (x) qs.set('learn', x); else qs.delete('learn')
    const s = qs.toString()
    navigate(`/points${s ? '?' + s : ''}#learn`, { replace: true, keepScroll: true })
  }
  const isAdmin = can(me.perms, 'zones', 'configure')
  const canEdit = can(me.perms, 'zones', 'configure')
  const act = usePointAction(() => q.refresh())
  const [text, setText] = useState('')
  const d = q.data
  const rows = useMemo(() => {
    const s = text.trim().toLowerCase()
    return (d?.points ?? []).filter((p) => p.phase !== 'none' && (!f || (f === 'hold' ? p.reason === 'hold' : p.phase === f))
      && (!s || p.name.toLowerCase().includes(s) || p.ref_id.toLowerCase().includes(s)))
  }, [d, f, text])
  // Е1ж: точка, сменила фазата (пусната по-навътре), докато екранът е отворен — редът „влиза“ в новата си фаза (плъзгане)
  const phases = useRef<Map<string, string> | null>(null)
  const moved = useMemo(() => {
    const out = new Set<string>()
    const prev = phases.current
    if (prev) for (const p of d?.points ?? []) { const was = prev.get(p.id); if (was && was !== p.phase) out.add(p.id) }
    return out
  }, [d])
  useEffect(() => { if (d) phases.current = new Map(d.points.map((p) => [p.id, p.phase])) }, [d])
  const [nowMin, setNowMin] = useState(Date.now())   // едно „сега“ за всички пръстени (опреснява се на минута)
  useEffect(() => { const iv = setInterval(() => setNowMin(Date.now()), 60_000); return () => clearInterval(iv) }, [])
  const sm = d?.summary
  const toast = useToast()
  // непознат канал → познат (списък 2) пуска го навътре при всички точки във фаза 2 — администратор, с преглед
  const makeKnown = (ch: string) => act.setPending({
    id: '', name: ch, body: {}, from: t('mv.unknown_ch'), to: t('mv.list', { l: 2 }), warn: t('ln.warn.new2'),
    run: async () => {
      try {
        await api(`${LN}/channels`, { method: 'POST', body: JSON.stringify({ channel: ch, list: 2 }) })
        toast.push('success', t('ln.l.moved', { c: ch, l: 2 }))
        await q.refresh()
        await liveStore.refresh(KC)
      } catch (e: any) { toast.push('danger', e.message) }
    },
  })
  return (
    <Card id="learn" title={t('ln.title')} sub={t('ln.sub')} hint={t('ln.hint')}>
      <div className="noc-kpis noc-kpis--4">
        {PHASES.map((x) => (
          <Kpi key={x} label={<>{t(`ln.ph.${x}`)}{f === x ? ' ✓' : ''}</>} value={num(sm?.[x] ?? 0)} hint={t(`ln.ph.${x}_h`)}
            color={x === 'listen' ? 'var(--status-warning)' : x === 'list1' ? 'var(--status-info)' : 'var(--status-success)'}
            onClick={() => setF(f === x ? null : x)} />
        ))}
        <Kpi label={<>{t('ln.ph.hold')}{f === 'hold' ? ' ✓' : ''}</>} value={num(sm?.held ?? 0)} hint={t('ln.ph.hold_h')} color="var(--text-muted)" onClick={() => setF(f === 'hold' ? null : 'hold')} />
      </div>
      {q.error && !d && <div className="noc-empty noc-err">{q.error.message}</div>}
      {d && (
        <>
          <b className="fz-sub">{t('ln.h.title')}<HelpQ text={t('ln.h.title_h')} /></b>
          <table className="noc-table ln-hours">
            <thead><tr><th>{t('ln.h.level')}</th><th>{t('ln.h.l1')}<HelpQ text={t('ln.h.l1_h')} /></th><th>{t('ln.h.l2')}<HelpQ text={t('ln.h.l2_h')} /></th>
              <th>{t('ln.h.mode')}<HelpQ text={t('ln.h.mode_h')} /></th><th /></tr></thead>
            <tbody>{d.levels.filter((z) => z.learning).map((z) => <Hours key={`${z.level}|${z.h1}|${z.h2}`} z={z} isAdmin={isAdmin} refresh={() => q.refresh()} />)}</tbody>
          </table>
          <Lists d={d} canEdit={canEdit} isAdmin={isAdmin} refresh={() => q.refresh()} ask={act.setPending} />
          <div className="ln-head">
            <b className="fz-sub">{t('ln.p.title', { n: rows.length })}<HelpQ text={t('ln.p.title_h')} /></b>
            {f && <button type="button" className="noc-act" onClick={() => setF(null)}>✕ {t(`ln.ph.${f}`)}</button>}
            <input className="pt-search" type="search" value={text} placeholder={t('pt.search')} onChange={(e) => setText(e.target.value)} aria-label={t('pt.search')} />
          </div>
          {act.pending && <Confirm p={act.pending} busy={act.busy} onYes={() => void act.confirm()} onNo={() => act.setPending(null)} />}
          {rows.length === 0 ? <div className="noc-empty">{t('ln.p.empty')}</div> : (
            <table className="noc-table ln-table">
              <thead><tr>
                <th>{t('ln.col.point')}</th><th>{t('ln.col.phase')}<HelpQ text={t('ln.col.phase_h')} /></th>
                <th>{t('ln.col.next')}<HelpQ text={t('ln.col.next_h')} /></th><th>{t('ln.col.level')}</th>
                <th>{t('ln.col.profile')}<HelpQ text={t('ln.col.profile_h')} /></th>
                <th>{t('ln.col.unknown')}<HelpQ text={t('ln.col.unknown_h')} /></th><th>{t('ln.col.act')}</th>
              </tr></thead>
              <tbody>{rows.slice(0, 300).map((p) => (
                <tr key={`${p.id}${moved.has(p.id) ? '~' + p.phase : ''}`} className={moved.has(p.id) ? 'ln-moved' : undefined}>
                  <td><Link to={`/points/${encodeURIComponent(p.id)}`} className="noc-link"><b>{p.name}</b></Link><small className="ln-ref">{p.ref_id}</small></td>
                  <td><PhaseBadge p={p} /></td>
                  <td>{p.reason === 'auto' && p.next_phase ? <span className="ln-next"><LearnRing since={p.since} next={p.next_at} now={nowMin} />{t(`ln.ph.${p.next_phase}`)} · {when(p.next_at)}</span> : p.reason === 'auto' && p.phase !== 'list2' ? t('ln.manual_only') : '—'}</td>
                  <td>{p.level}</td>
                  <td><ProfileSelect p={p} isAdmin={isAdmin} canEdit={canEdit} act={act} /></td>
                  <td>{p.unknown_24h.length === 0 ? '—' : (
                    <div className="pf-row">{p.unknown_24h.slice(0, 4).map((u) => (
                      <span key={u.channel} className="fz-kc">{u.channel}<small>{num(u.packets_24h)}</small>
                        {isAdmin && <Tip text={t('ln.u.make_h', { c: u.channel })}><button type="button" onClick={() => makeKnown(u.channel)} aria-label={t('ln.u.make')}>+2</button></Tip>}
                      </span>))}</div>)}</td>
                  <td><PointButtons p={p} isAdmin={isAdmin} canEdit={canEdit} act={act} /></td>
                </tr>))}</tbody>
            </table>
          )}
          {rows.length > 300 && <div className="pf-muted">{t('ln.p.more', { n: rows.length - 300 })}</div>}
        </>
      )}
    </Card>
  )
}

/** Картата на една точка (/points/:id): фазата, кога е следващата стъпка, профилът и бутоните. */
export function PointLearning({ id, me }: { id: string; me: PageProps['me'] }) {
  useLang()
  const q = useLive<LData>(`${LN}?all=true`, { interval: 30_000 })
  const isAdmin = can(me.perms, 'zones', 'configure')
  const canEdit = can(me.perms, 'zones', 'configure')
  const act = usePointAction(() => q.refresh())
  const p = q.data?.points.find((x) => x.id === id)
  if (!p) return null
  return (
    <Card title={t('ln.one.title')} sub={t('ln.one.sub')} hint={t('ln.hint')}
      actions={<Link to="/points#learn" className="noc-act">{t('ln.one.all')} →</Link>}>
      <div className="ln-one">
        {p.phase !== 'none' ? (
          <>
            <div><span className="pf-muted">{t('ln.col.phase')}</span> <PhaseBadge p={p} /></div>
            <div><span className="pf-muted">{t('ln.col.next')}</span> <b>{p.reason === 'auto' && p.next_phase ? `${t(`ln.ph.${p.next_phase}`)} · ${when(p.next_at)}` : p.phase === 'list2' ? '—' : t('ln.manual_only')}</b></div>
            <div><span className="pf-muted">{t('ln.one.since')}</span> <b>{dateHhmm(p.since)}</b></div>
          </>
        ) : <div className="pf-muted">{t('ln.one.none', { l: p.level })}</div>}
        <div><span className="pf-muted">{t('ln.col.profile')}</span> <ProfileSelect p={p} isAdmin={isAdmin} canEdit={canEdit} act={act} /></div>
      </div>
      {act.pending && <Confirm p={act.pending} busy={act.busy} onYes={() => void act.confirm()} onNo={() => act.setPending(null)} />}
      <PointButtons p={p} isAdmin={isAdmin} canEdit={canEdit} act={act} />
      {p.kind !== 'local_bridge' && (q.data?.list2.length ?? 0) > 0 && (
        <div className="ln-l2">
          <b className="fz-sub">{t('ln.b2.title')}<HelpQ text={t('ln.b2.title_h')} /></b>
          <div className="pf-row">{q.data!.list2.map((c) => {
            const off = p.list2_block.includes(c.channel)
            const next = off ? p.list2_block.filter((x) => x !== c.channel) : [...p.list2_block, c.channel]
            const can2 = canEdit && (off ? isAdmin : true)
            return (
              <Tip key={c.channel} text={t(off ? 'ln.b2.off_h' : 'ln.b2.on_h', { c: c.channel })}>
                <button type="button" className={`ln-l2c${off ? ' ln-l2c--off' : ''}`} disabled={!can2 || act.busy} aria-pressed={off}
                  onClick={() => (off
                    ? act.setPending({ id: p.id, name: p.name, body: { list2_block: next }, from: t('ln.b2.off'), to: t('ln.b2.on'), warn: t('ln.warn.unblock', { c: c.channel }) })
                    : void act.send(p.id, { list2_block: next }, t('ln.b2.done', { c: c.channel, n: p.name })))}>
                  {off ? '⛔ ' : '✓ '}{c.channel}
                </button>
              </Tip>)
          })}</div>
        </div>)}
    </Card>
  )
}

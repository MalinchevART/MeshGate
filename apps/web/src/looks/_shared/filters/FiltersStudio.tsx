/* Филтри — ЕДНА страница за NOC и Метро. Основата е Неон („единственият свестен от трите, оценка 4“): визуален строител
 * гейт → мост → канал → тип → действие, предварителна сметка „колко пакета засяга“, активните филтри като вериги от блокове,
 * плочки или таблица. Добавено: изглед „по етап“ (от Метро) и редът „Ефект“. Всичко на един екран; без светещи ефекти.
 * Имената минават през резолвера (EntityChip); числата носят подсказка. Рамката идва от облика през `ui`. */
import { can } from '../../../core/perms'
import { useEffect, useState } from 'react'
import WhenSelect, { whenText } from '../../../components/WhenSelect'
import type { ComponentType, ReactNode } from 'react'
import { api } from '../../../api'
import { EffectLine } from '../../../components/Effect'
import { EntityChip, Tip, VizSwitch } from '../../../components/kit'
import { useToast } from '../../../components/ui'
import { useLive } from '../../../core/live'
import { flashWhenReady, useRoute } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import { portName } from '../../noc/pages/Gateways'
import type { PageProps } from '../../types'
import { ago, clock, num } from '../pano/util'
import './filters.css'
import { FilterBuilder, NoisePanel, TryPacket } from '../net/Filters'
import type { NoiseDraw } from '../net/Filters'
import { useNodeNames } from '../net/NodeIn'
import { useConfirm } from '../admin/common'

export interface FlUi {
  Panel: ComponentType<{ title: ReactNode; sub?: ReactNode; actions?: ReactNode; className?: string; hint?: string; children?: ReactNode }>
  Head: ComponentType<{ title: ReactNode; sub?: ReactNode; actions?: ReactNode }>
}

export type Rule = { active?: string | null; origin_context?: { factory?: unknown; noise?: unknown; auto?: string }; id: string; name: string; mode: string; stage: string; status: string; action: string; hits: number; last_hit_at: string | null; expires_at: string | null; last_hour: Record<string, number>; last_day?: Record<string, number>; order?: number | null; created_by: string | null
  match?: { gateway_ids?: string[]; bridge_ids?: string[]; channels?: string[]; portnums?: number[]; from_nodes?: number[]; dst_zones?: string[] } }
type Hits = { samples: { ts: number; verdict: string; from: string | null; gateway: string | null; channel: string | null; portnum: number | null }[] }
const stCol = (s: string) => (s === 'enforce' ? 'var(--status-danger)' : s === 'dry_run' ? 'var(--status-warning)' : 'var(--text-muted)')
const GR = ['all', 'mine', 'noise', 'level'] as const
const grp = (r: Rule) => (r.origin_context?.factory ? 'level' : r.origin_context?.noise || r.origin_context?.auto === 'noisy' ? 'noise' : 'mine')
const nodeId = (n: number) => `!${(n >>> 0).toString(16).padStart(8, '0')}`
const stages = ['edge', 'core', 'egress']

/** веригата на един филтър като блокове */
function Chain({ r, bn }: { r: Rule; bn: Record<string, string> }) {
  const names = useNodeNames()
  const m = r.match ?? {}
  const parts: { k: string; el: ReactNode }[] = []
  ;(m.from_nodes ?? []).slice(0, 3).forEach((n) => parts.push({ k: 'src', el: <EntityChip kind="node" id={nodeId(n)} name={names(nodeId(n))} /> }))
  ;(m.gateway_ids ?? []).slice(0, 2).forEach((g) => parts.push({ k: 'src', el: <EntityChip kind="gateway" id={g} /> }))
  ;(m.bridge_ids ?? []).slice(0, 2).forEach((b) => parts.push({ k: 'flt', el: b === 'direct' ? <span className="flt-pill">{t('noc.direct')}</span> : <EntityChip kind="bridge" id={b} name={bn[b]} /> }))
  ;(m.channels ?? []).slice(0, 2).forEach((c) => parts.push({ k: 'pay', el: <EntityChip kind="channel" id={c} name={`#${c}`} /> }))
  ;(m.portnums ?? []).slice(0, 2).forEach((p) => parts.push({ k: 'trf', el: <span className="flt-pill">{portName(p)}</span> }))
  ;(m.dst_zones ?? []).slice(0, 2).forEach((z) => parts.push({ k: 'dst', el: <span className="flt-pill">→ {z === 'air' || z.startsWith('air:') ? t('nt.fb.air') : z.startsWith('bridge:') ? bn[z.slice(7)] ?? t('sp.zones.any_bridge') : t(`noc.zone.${z}`)}</span> }))
  if (!parts.length) parts.push({ k: 'src', el: <span className="flt-pill">{t('flt2.custom')}</span> })
  const lbl = r.status === 'enforce' ? t('noc.flt.st_enforce') : r.status === 'dry_run' ? t('noc.flt.dry') : t(`noc.flt.${r.status === 'expired' ? 'expired' : 'off'}`)
  return (
    <div className="flt-chain">
      {parts.map((p, i) => <span key={i} className={`flt-chain__b flt-chain__b--${p.k}`}>{p.el}</span>)}
      <span className="flt-chain__arrow" style={{ ['--c' as any]: stCol(r.status) }} />
      <span className="flt-chain__b flt-chain__b--dst" style={{ ['--c' as any]: stCol(r.status) }}>{r.action === 'allow' ? '▶' : r.action === 'rate' ? '◔' : r.status === 'enforce' ? '⛔' : '◔'} {r.action === 'allow' ? t('nt.fb.allow') : r.action === 'rate' ? t('nt.fb.rate') : lbl}</span>
    </div>
  )
}

/** Рисунките на облика: филтрите по пътя на пакета и „Кой шуми“. Без тях са вериги и таблица. */
export interface FlDraw { Line: ComponentType<{ rules: Rule[]; day: (r: Rule) => number; sel: string | null; onSel: (id: string | null) => void; detail: (r: Rule) => ReactNode }>; Noise?: NoiseDraw; /** ключът на името на изгледа */ label: string }
export default function FiltersStudio({ me, ui, variant, draw }: PageProps & { ui: FlUi; variant: 'noc' | 'sp'; draw?: FlDraw }) {
  useLang()
  const { Panel, Head } = ui
  const toast = useToast()
  const { ask, dialog } = useConfirm()
  const rules = useLive<Rule[]>('/v1/filters', { interval: 5000 })
  const br = useLive<{ id: string; name: string }[]>('/v1/bridges', { interval: 60_000 })
  const bn = Object.fromEntries((br.data ?? []).map((b) => [b.id, b.name]))
  const [gr, setGr] = useState<(typeof GR)[number]>('all')
  const [open, setOpen] = useState<string | null>(null)
  // /filters?id=<филтър> — от точка, от чип на филтър, от съветника: отваря примерите и осветява точно него
  const { query } = useRoute()
  const qid = query.get('id')
  useEffect(() => { if (qid) { setOpen(qid); setPickR(qid); flashWhenReady(`flt-${qid}`) } }, [qid])
  const [pickR, setPickR] = useState<string | null>(qid)
  const [when, setWhen] = useState<string | null>(null)   // №19: „Кога важи“ и за вече създаден филтър
  const hits = useLive<Hits>(open ? `/v1/filters/${open}/hits?hours=24&samples=10` : null)
  const L = rules.data ?? []
  const day = (r: Rule) => (r.last_day?.deny ?? 0) + (r.last_day?.would_deny ?? 0)
  const V = gr === 'all' ? L : L.filter((r) => grp(r) === gr)
  const active = L.filter((r) => r.status === 'enforce' || r.status === 'dry_run')
  const admin = can(me.perms, 'filters', 'configure')
  async function undo(r: Rule, quiet = false) { if (!quiet && !(await ask(t('noc.flt.confirm_undo', { n: r.name })))) return; try { await api(`/v1/filters/${r.id}/undo`, { method: 'POST' }); await rules.refresh() } catch (e: any) { toast.push('danger', e.message) } }
  // „проба“ → „спирай“ и „изтекло/изключено“ → пак в проба: правилото се управлява от списъка, не само се гледа
  async function setMode(r: Rule, mode: 'enforce' | 'dry_run') {
    if (mode === 'enforce' && !(await ask(t('flt3.confirm_enforce', { n: r.name })))) return
    try {
      await api(`/v1/filters/${r.id}/activate`, { method: 'POST', body: JSON.stringify({ mode, ttl_hours: null }) })
      await rules.refresh(); window.dispatchEvent(new Event('mg-filters-changed'))
      toast.push('success', t(mode === 'enforce' ? 'flt3.now_enforce' : 'flt3.now_dry', { n: r.name }), { action: { label: t('nact.undo'), onClick: () => void (mode === 'enforce' ? setMode(r, 'dry_run') : undo(r, true)) } })
    } catch (e: any) { toast.push('danger', e.message) }
  }
  async function del(r: Rule) { if (!(await ask(t('noc.flt.confirm_del', { n: r.name })))) return; try { await api(`/v1/filters/${r.id}`, { method: 'DELETE' }); await rules.refresh() } catch (e: any) { toast.push('danger', e.message) } }
  async function saveWhen(r: Rule, active: string) {
    try { await api(`/v1/filters/${r.id}`, { method: 'PATCH', body: JSON.stringify({ active }) }); setWhen(null); await rules.refresh(); toast.push('success', t('zw.saved', { n: r.name })) } catch (e: any) { toast.push('danger', e.message) }
  }
  const st = (r: Rule) => ({ enforce: t('noc.flt.st_enforce'), dry_run: t('noc.flt.dry'), expired: t('noc.flt.expired'), off: t('noc.flt.off') } as Record<string, string>)[r.status] ?? r.status
  const canUndo = (r: Rule) => admin || (can(me.perms, 'filters', 'operate') && r.status !== 'enforce')
  const acts = (r: Rule) => (
    <div className="flt-btns">
      <button type="button" className="flt-btn flt-btn--sm" onClick={() => setOpen(open === r.id ? null : r.id)}>{t('noc.flt.samples')}</button>
      {canUndo(r) && !r.origin_context?.factory && <button type="button" className="flt-btn flt-btn--sm" title={whenText(r.active)} aria-expanded={when === r.id} onClick={() => setWhen(when === r.id ? null : r.id)}>🕒 {t('fm.when_label')}</button>}
      {admin && r.status === 'dry_run' && <button type="button" className="flt-btn flt-btn--sm" title={t('flt3.promote_h')} onClick={() => void setMode(r, 'enforce')}>▶ {t('flt3.promote')}</button>}
      {admin && (r.status === 'expired' || r.status === 'off') && <button type="button" className="flt-btn flt-btn--sm" title={t('flt3.redo_h')} onClick={() => void setMode(r, 'dry_run')}>↻ {t('flt3.redo')}</button>}
      {(r.status === 'enforce' || r.status === 'dry_run') && canUndo(r) && <button type="button" className="flt-btn flt-btn--sm" onClick={() => void undo(r)}>{t('noc.flt.undo')}</button>}
      {admin && r.status !== 'enforce' && r.status !== 'dry_run' && <button type="button" className="flt-btn flt-btn--sm" onClick={() => void del(r)} aria-label={t('ui.delete')}>✕</button>}
    </div>)
  const dryTotal = L.filter((r) => r.status === 'dry_run').reduce((a, r) => a + day(r), 0), enfTotal = L.filter((r) => r.status === 'enforce').reduce((a, r) => a + day(r), 0)
  const mxH = Math.max(1, ...L.map(day))

  return (
    <div className={`flt flt--${variant}`}>
      <Head title={t('nav.filters')} sub={t('noc.flt.sub')} />
      <Panel title={t('nt.ns.title')} sub={t('nt.ns.sub')} hint={t('nt.ns.h')}><NoisePanel me={me} onDone={() => void rules.refresh()} Draw={draw?.Noise} /></Panel>
      {can(me.perms, 'filters', 'operate') && <Panel title={t('noc.flt.build')} sub={t('nt.fb.sub')} hint={t('noc.flt.build_hint')}><FilterBuilder me={me} onDone={() => void rules.refresh()} /></Panel>}
      <Panel title={t('noc.flt.list')} sub={t('nt.fl.sub', { a: active.length, n: L.length, e: num(enfTotal), d: num(dryTotal) })} hint={t('nt.fl.h')} actions={<div className="nt-row" role="group">{GR.map((x) => <button key={x} type="button" className={`nt-btn${gr === x ? ' on' : ''}`} aria-pressed={gr === x} onClick={() => setGr(x)}>{t(`nt.fl.g.${x}`)} · {x === 'all' ? L.length : L.filter((r) => grp(r) === x).length}</button>)}</div>}>
        {!L.length ? <div className="flt-empty">{t('noc.flt.empty')}</div> : (
          <VizSwitch id={draw ? `${variant}-flt` : 'flt-view'} views={[
            ...(draw ? [{ id: 'line', label: t(draw.label), render: () => <draw.Line rules={V} day={day} sel={pickR} onSel={setPickR} detail={(r) => <div className="flt-card" style={{ ['--c' as any]: stCol(r.status) }}><div className="flt-card__h"><strong>{r.name}</strong><span className="flt-dim">{r.created_by ?? ''}{r.active ? ` · 🕒 ${whenText(r.active)}` : ''}</span><span className="flt-sp" />{acts(r)}</div><Chain r={r} bn={bn} /><EffectLine kind="filter" subject={r.id} /></div>} /> }] : []),
            { id: 'chains', label: t('flt2.v_chains'), render: () => (
              <div className="flt-chains">{V.map((r) => (
                <div key={r.id} id={`flt-${r.id}`} className={`flt-card${open === r.id ? ' sel' : ''}`} style={{ ['--c' as any]: stCol(r.status) }}>
                  <div className="flt-card__h">{r.order != null && <Tip text={t('nt.fl.order_h')}><span className="nt-tag" tabIndex={0}>{r.order}</span></Tip>}<strong>{r.name}</strong><span className="flt-pill" style={{ ['--c' as any]: stCol(r.status) }}>{st(r)}</span>
                    <span className="flt-dim">{t(`noc.flt.stage.${r.stage}`)}{r.created_by ? ` · ${r.created_by}` : ''}{r.active ? ` · 🕒 ${whenText(r.active)}` : ''}</span><span className="flt-sp" />{acts(r)}</div>
                  <Chain r={r} bn={bn} />
                  <div className="flt-card__n"><Tip text={t('flt2.hits_h')}><b tabIndex={0}>{num(day(r))}</b></Tip> {t('noc.flt.hits')} <span className="flt-dim">{r.last_hit_at ? ago(r.last_hit_at) : '—'}</span></div>
                  <EffectLine kind="filter" subject={r.id} />
                </div>))}</div>) },
            { id: 'table', label: t('noc.viz.table'), render: () => (
              <div className="flt-scroll"><table className="flt-table"><thead><tr><th>{t('noc.flt.name')}</th><th>{t('noc.state')}</th><th>{t('noc.flt.stage')}</th><th className="r">{t('noc.flt.hits')}</th><th>1 {t('noc.h')}</th><th>{t('noc.flt.last')}</th><th /></tr></thead>
                <tbody>{V.map((r) => <tr key={r.id} id={`flt-${r.id}`} className={open === r.id ? 'sel' : ''}><td><b>{r.name}</b>{r.created_by && <div className="flt-dim">{r.created_by}</div>}<EffectLine kind="filter" subject={r.id} /></td><td><span className="flt-pill" style={{ ['--c' as any]: stCol(r.status) }}>{st(r)}</span></td><td>{t(`noc.flt.stage.${r.stage}`)}</td><td className="r">{num(day(r))}</td><td>{num((r.last_hour?.deny ?? 0) + (r.last_hour?.would_deny ?? 0))}</td><td>{r.last_hit_at ? ago(r.last_hit_at) : '—'}</td><td className="r">{acts(r)}</td></tr>)}</tbody></table></div>) },
            { id: 'stage', label: t('flt2.v_stage'), render: () => (
              <div className="flt-stages">{stages.map((s) => { const rs = V.filter((r) => r.stage === s); return (
                <article key={s} className="flt-stg"><h3><b title={t('flt3.stage_n_h')}>{rs.length}</b>{t(`noc.flt.stage.${s}`)}</h3>
                  {rs.length === 0 ? <p className="flt-dim">—</p> : rs.map((r) => <div key={r.id} className="flt-stg__ln flt-stg__ln--go" role="button" tabIndex={0} title={t('noc.flt.samples')} onClick={() => setOpen(open === r.id ? null : r.id)}><span>{r.name}</span><i style={{ width: `${Math.max(3, (day(r) / mxH) * 100)}%`, background: stCol(r.status) }} /><b>{num(day(r))}</b></div>)}
                </article>) })}</div>) },
          ]} />)}
      </Panel>
      {when && L.some((r) => r.id === when) && (
        <Panel title={t('fm.when_label')} sub={L.find((r) => r.id === when)?.name}>
          <WhenSelect key={when} value={L.find((r) => r.id === when)?.active ?? null} onSave={(v) => void saveWhen(L.find((r) => r.id === when)!, v)} onClose={() => setWhen(null)} />
        </Panel>)}
      {open && (
        <Panel title={t('noc.flt.samples')} sub={L.find((r) => r.id === open)?.name}>
          {!hits.data?.samples.length ? <div className="flt-empty">{t('noc.flt.no_samples')}</div> : (
            <div className="flt-scroll"><table className="flt-table"><thead><tr><th>{t('noc.time')}</th><th>{t('noc.node')}</th><th>{t('noc.gateway')}</th><th>{t('noc.channel')}</th><th>{t('noc.pk.type')}</th></tr></thead>
              <tbody>{hits.data.samples.map((x, i) => <tr key={i}><td>{clock(x.ts * (x.ts < 1e12 ? 1000 : 1))}</td><td>{x.from ? <EntityChip kind="node" id={x.from} /> : '—'}</td><td>{x.gateway ? <EntityChip kind="gateway" id={x.gateway} /> : '—'}</td><td>{x.channel ? `#${x.channel}` : '—'}</td><td>{x.portnum != null ? portName(x.portnum) : '—'}</td></tr>)}</tbody></table></div>)}
        </Panel>)}
      <Panel title={t('nt.try.title')} sub={t('nt.try.sub')}><TryPacket /></Panel>
      {dialog}
    </div>
  )
}

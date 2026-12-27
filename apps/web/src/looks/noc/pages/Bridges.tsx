/* Мостове: списък (хоризонт / мрежа спарклайни / плочки / таблица) и карта на моста — защитите на видно в 3 изгледа
 * (хоризонт по защита · плочки с режим · таблица), „какво губим“, изход към ефира, последни решения. */
import { useEffect, useMemo, useState } from 'react'
import { EntityChip, Glyph, Tip, VizSwitch } from '../../../components/kit'
import { FilterButton } from '../../../components/FilterModal'
import { useToast } from '../../../components/ui'
import { useConfirm } from '../../_shared/admin/common'
import { api } from '../../../api'
import { entityColor } from '../../../core/colors'
import { useLive } from '../../../core/live'
import { Link, navigate, useRoute } from '../../../core/router'
import { can } from '../../../core/perms'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import BridgeViz, { GuardStrip } from '../BridgeViz'
import { Card, Kpi, PageTitle } from '../kit'
import { sliceIdx, sum, usePulse } from '../data'
import type { Bridge, Pulse } from '../data'
import { GuardEffects } from '../../../components/Effect'
import { GUARD_IDS, guardName, guardWithout, isSpike, modeGlyph, modeOf, useGuards } from '../guards'
import type { Guard, Mode } from '../guards'
import { span, useNoc } from '../store'
import Pipeline from '../Pipeline'
import { Horizon, Spark, ago, clock, num, pct, short, useSize } from '../viz'
import BridgeCreate from '../../../components/BridgeCreate'
import Compare from '../Compare'
import { BridgeEdit, BridgeTable, GuardTable, Outages, TopicTest, useBridges } from '../../_shared/net/Bridges'
import SampleSlider from '../../../components/SampleSlider'
import { flashTo } from '../../../core/flash'
import { HelpQ } from '../../_shared/help'

const healthGlyph = (h: string) => (h === 'up' ? 'online' : h === 'down' ? 'offline' : 'unknown')
const MODES: { v: Mode; body: object }[] = [{ v: 'stop', body: { enabled: true, mode: 'enforce' } }, { v: 'count', body: { enabled: true, mode: 'monitor' } }, { v: 'off', body: { enabled: false } }]

export function ModeSwitch({ g, ok, onSet }: { g: Guard; ok: boolean; onSet: (b: object) => void }) {
  const m = modeOf(g)
  return (
    <div className="noc-seg noc-mode" role="group" aria-label={t('noc.guards.mode')}>
      {MODES.map((o) => (
        <Tip key={o.v} text={t(`noc.mode.${o.v}.hint`)}>
          <button type="button" className={`noc-mode__${o.v}${m === o.v ? ' on' : ''}`} disabled={!ok} aria-pressed={m === o.v} onClick={(e) => { e.stopPropagation(); if (m !== o.v) onSet(o.body) }}>
            <Glyph id={modeGlyph[o.v]} /> {t(`noc.mode.${o.v}.short`)}
          </button>
        </Tip>
      ))}
    </div>
  )
}

export function NocBridges({ me }: PageProps) {
  useLang()
  const p = usePulse()
  const br = useLive<Bridge[]>('/v1/bridges', { interval: 5000 })
  const ob = useLive<{ outbound_off: boolean }>('/v1/net/outbound')
  const bridges = br.data ?? []
  const add = useRoute().query.get('add') === '1'
  const [addOpen, setAddOpen] = useState(add)
  useEffect(() => { if (add) setAddOpen(true) }, [add])
  const canAdd = can(me.perms, 'bridges', 'configure')
  const startOpen = br.data != null && bridges.length === 0      // без мостове формата е отворена сама
  // Нов мост се добавяше само от първия старт — бутонът трябва да е и тук (решение 15.11)
  return (
    <div className="noc-col">
      <PageTitle title={t('noc.bridges')} sub={t('noc.bridges.page_sub')}
                 actions={canAdd && <button type="button" className="noc-act" onClick={() => setAddOpen((v) => !v)}>{addOpen ? t('br.add_close') : `+ ${t('br.add')}`}</button>} />
      {(addOpen || startOpen) && canAdd
        && <Card title={t('br.add')} sub={t('brc.sub')} hint={t('brc.hint')}><BridgeCreate onCreated={() => setAddOpen(true)} /></Card>}
      <Card title={t('nt.br.list')} sub={t('nt.br.sub')} hint={t('noc.bridges.hint')}>
        {ob.data?.outbound_off && <div className="nt-box nt-box--warn"><b>{t('nt.br.out_off')}</b><span>{t('nt.br.out_off_d')}</span></div>}
        <BridgeTable me={me} />
      </Card>
      {bridges.length > 0 && <Card title={t('nt.br.day')} sub={t('noc.bridges.sub')}><BridgeViz p={p} bridges={bridges} id="noc-bridges" grid /></Card>}
      {bridges.length > 1 && <Card title={t('noc.cmp.title')} sub={t('noc.cmp.sub')} hint={t('noc.cmp.hint')}><Compare me={me} /></Card>}
    </div>
  )
}

type Impact = { totals: { packets: number; via_this_bridge: number; gateways: number; nodes: number }; lose: { packets: number; packets_pct: number; gateways: number; nodes: number; channels: number } }
type BEvent = { ts: string; decision: string; topic: string; reason: string | null }

function GuardHorizon({ g, series, w, ia, ib, max }: { g: Guard; series: number[]; w: number; ia: number; ib: number; max: number }) {
  return <Horizon values={series.slice(ia, ib).length ? series.slice(ia, ib) : [0]} w={w} h={30} max={max} color={modeOf(g) === 'off' ? 'var(--text-muted)' : 'var(--status-danger)'} />
}

export function NocBridge({ me, params }: PageProps) {
  useLang()
  const id = params.id
  const toast = useToast()
  const s = useNoc()
  const p = usePulse()
  const list = useLive<Bridge[]>('/v1/bridges', { interval: 5000 })
  const { ask, dialog } = useConfirm()
  const b = list.data?.find((x) => x.id === id)
  const guards = useGuards(id, 2500)
  const impact = useLive<Impact>(`/v1/analytics/bridge-impact/${encodeURIComponent(id)}?hours=24`, { interval: 45_000 })
  const events = useLive<BEvent[]>(`/v1/bridges/${encodeURIComponent(id)}/events?limit=14`, { interval: 5000 })
  const policy = useLive<{ cells: { src_zone: string; dst_zone: string; action: string }[] }>('/v1/zones/policy', { interval: 60_000 })
  const [sel, setSel] = useState<string | null>(null)
  const [edit, setEdit] = useState(false)
  const full = useBridges().data?.find((x) => x.id === id)
  const [ref, sz] = useSize<HTMLDivElement>(120)
  const ok = can(me.perms, 'bridges', 'operate')
  const d = guards.data
  const [ia, ib] = sliceIdx(p, span(s))
  const bp = p.bridges.find((x) => x.id === id)
  const selected = d?.guards.find((g) => g.guard === (sel ?? [...d.guards].sort((a, c) => c.counters.h24.block - a.counters.h24.block)[0]?.guard))
  const maxG = useMemo(() => Math.max(3, ...GUARD_IDS.map((g) => Math.max(0, ...((bp?.guards[g] ?? []).slice(ia, ib))))), [bp, ia, ib])
  const air = (policy.data?.cells ?? []).find((c) => c.dst_zone === 'air' && (c.src_zone === 'bridge:*' || c.src_zone === `bridge:${id}`))
  async function setGuard(g: string, body: object) { try { await api(`/v1/bridges/${encodeURIComponent(id)}/guards/${g}`, { method: 'PATCH', body: JSON.stringify(body) }); await guards.refresh() } catch (e: any) { toast.push('danger', e.message) } }
  async function toggleBridge() {
    if (!b) return
    if (!b.enabled && (b.direction === 'inbound' || b.direction === 'bidirectional') && !(await ask(t('bridge.risky_ask')))) return
    try { await api(`/v1/bridges/${b.id}/${b.enabled ? 'disable' : 'enable'}`, { method: 'POST', body: b.enabled ? undefined : JSON.stringify({ confirm_risky: true }) }); await list.refresh() } catch (e: any) { toast.push('danger', e.message) } }
  if (list.data && !b) return <div className="noc-empty">{t('noc.bridge.notfound')} <Link to="/bridges">{t('nav.bridges')}</Link></div>
  const color = entityColor('bridge', id)
  const tot = d?.totals
  const sb = sum(bp?.blk ?? [], ia, ib), sr = sum(bp?.recv ?? [], ia, ib)
  const stop = d?.guards.filter((g) => modeOf(g) === 'stop').length ?? 0, cnt = d?.guards.filter((g) => modeOf(g) === 'count').length ?? 0

  const views = [
    { id: 'groups', label: t('nt.gd.view'), render: () => <GuardTable id={id} me={me} /> },
    { id: 'pipe', label: t('noc.viz.pipe'), render: () => (d ? <Pipeline d={d} ok={ok} onSet={setGuard} sel={selected?.guard} onSel={setSel} bridge={id} /> : null) },
    { id: 'horizon', label: t('noc.viz.horizon'), render: () => (
      <div ref={ref} className="noc-ghz">
        {d?.guards.map((g) => {
          const m = modeOf(g); const tt = sum(bp?.guards[g.guard] ?? [], ia, ib)
          return (
            <div key={g.guard} className={`noc-ghz__row${selected?.guard === g.guard ? ' sel' : ''}`} onClick={() => setSel(g.guard)}>
              <Tip content={<><strong>{guardName(g.guard)}</strong><div className="kit-tip__detail">{t('noc.guards.without')}: {guardWithout(g.guard)}</div></>}><span className="noc-ghz__n" tabIndex={0}><Glyph id={modeGlyph[m]} /> {guardName(g.guard)}{isSpike(g) && <b className="noc-tag noc-tag--danger"> {t('noc.guards.spike')}</b>}</span></Tip>
              <div className="noc-ghz__h"><GuardHorizon g={g} series={bp?.guards[g.guard] ?? []} w={Math.max(60, sz.w - 420)} ia={ia} ib={ib} max={maxG} /></div>
              <b className={tt ? 'danger' : 'noc-dim'}>{short(tt)}</b>
              <ModeSwitch g={g} ok={ok} onSet={(body) => setGuard(g.guard, body)} />
            </div>)
        })}
      </div>) },
    { id: 'tiles', label: t('noc.viz.tiles'), render: () => (
      <div className="noc-tiles noc-tiles--g">
        {d?.guards.map((g) => {
          const m = modeOf(g)
          return (
            <div key={g.guard} className={`noc-tile noc-tile--${m}${selected?.guard === g.guard ? ' sel' : ''}`} onClick={() => setSel(g.guard)} style={{ ['--c' as any]: modeVarOf(m) }}>
              <div className="noc-tile__top"><Glyph id={modeGlyph[m]} /><strong>{guardName(g.guard)}</strong>{isSpike(g) && <span className="noc-tag noc-tag--danger">{t('noc.guards.spike')}</span>}</div>
              <div className="noc-tile__big"><b className={g.counters.h24.block ? 'danger' : ''}>{short(g.counters.h24.block)}</b><span>{t('noc.guards.blocked_24h')}</span></div>
              <Spark values={(bp?.guards[g.guard] ?? []).slice(ia, ib).length ? (bp?.guards[g.guard] ?? []).slice(ia, ib) : [0]} w={200} h={30} color="var(--status-danger)" />
              <div className="noc-dim">{g.counters.m1.block}/{t('noc.min')} · {g.last_hit_ts ? t('noc.guards.last_hit', { t: ago(g.last_hit_ts) }) : t('noc.guards.no_hit')}</div>
              <ModeSwitch g={g} ok={ok} onSet={(body) => setGuard(g.guard, body)} />
            </div>)
        })}
      </div>) },
    { id: 'table', label: t('noc.viz.table'), render: () => (
      <div className="noc-scroll noc-scroll--tall"><table className="noc-table">
        <thead><tr><th>#</th><th>{t('noc.guards.guard')}</th><th>{t('noc.guards.mode')}<HelpQ text={t('h.bridge.mode')} /></th><th className="r">1 {t('noc.min')}<HelpQ text={t('h.bridge.win')} /></th><th className="r">15 {t('noc.min')}</th><th className="r">24 {t('noc.h')}</th><th className="r">{t('noc.guards.would')}<HelpQ text={t('h.bridge.would')} /></th><th>{t('noc.guards.last')}<HelpQ text={t('h.bridge.last')} /></th></tr></thead>
        <tbody>{d?.guards.map((g, i) => (
          <tr key={g.guard} className={selected?.guard === g.guard ? 'sel' : ''} onClick={() => setSel(g.guard)}>
            <td className="noc-dim">{i + 1}</td><td><b>{guardName(g.guard)}</b>{isSpike(g) && <> <span className="noc-tag noc-tag--danger">{t('noc.guards.spike')}</span></>}</td>
            <td><ModeSwitch g={g} ok={ok} onSet={(body) => setGuard(g.guard, body)} /></td>
            <td className="r">{num(g.counters.m1.block)}</td><td className="r">{num(g.counters.m15.block)}</td><td className="r"><b>{num(g.counters.h24.block)}</b></td><td className="r">{num(g.counters.h24.would_block)}</td><td>{g.last_hit_ts ? ago(g.last_hit_ts) : '—'}</td>
          </tr>))}</tbody></table></div>) },
  ]
  return (
    <div className="noc-col">
      <div className="noc-bhead" style={{ ['--c' as any]: color }}>
        <Link to="/bridges" className="noc-link">← {t('nav.bridges')}</Link>
        <h1><i />{b?.name ?? '…'}</h1>
        {b && <><span><Glyph id={healthGlyph(b.health)} /> {t(`noc.health.${b.health}`)}</span><span className="noc-tag">{b.role ? t(`noc.role.${b.role}`) : '—'}</span><span className="noc-tag">{t(`noc.dir.${b.direction}`)}</span><span className="noc-mono noc-dim">{b.remote_host}</span></>}
        <span className="noc-sp" />
        {b && can(me.perms, 'bridges', 'configure') && <button type="button" className="noc-act" onClick={() => setEdit(!edit)} aria-expanded={edit}>{t('nt.edit')}</button>}
        {b && can(me.perms, 'bridges', 'configure') && <button type="button" className="noc-act" onClick={toggleBridge}>{b.enabled ? t('noc.bridge.disable') : t('noc.bridge.enable')}</button>}
      </div>
      {edit && full && <Card title={t('nt.edit')}><BridgeEdit b={full} onClose={() => setEdit(false)} /></Card>}
      <div className="noc-kpis noc-kpis--4">
        <Kpi label={t('noc.kpi.recv')} value={short(sr)} note={`24 ${t('noc.h')}: ${short(tot?.h24.received)}`} spark={<Spark values={(bp?.recv ?? []).slice(ia, ib)} w={220} h={34} />} hint={t('noc.kpi.recv_hint')} onClick={() => flashTo('noc-br-guards', { behavior: 'smooth' })} />
        <Kpi label={t('noc.kpi.blocked')} value={short(sb)} color="var(--status-danger)" note={`${pct(sr ? (sb / sr) * 100 : null, 1)} · 24 ${t('noc.h')}: ${short(tot?.h24.blocked)}`} spark={<Spark values={(bp?.blk ?? []).slice(ia, ib)} w={220} h={34} color="var(--status-danger)" />} hint={t('noc.kpi.blocked_hint')} onClick={() => flashTo('noc-br-guards', { behavior: 'smooth' })} />
        <Kpi label={t('noc.bridge.lose')} value={impact.data ? short(impact.data.lose.packets) : '—'} color="var(--status-warning)" note={impact.data ? t('noc.bridge.lose_note', { g: impact.data.lose.gateways, n: impact.data.lose.nodes, p: Math.round(impact.data.lose.packets_pct ?? 0) }) : ''} hint={t('noc.bridge.lose_hint')} to="/gateways" />
        <Kpi label={t('noc.bridge.air')} value={air ? t(`noc.act.${air.action}`) : '—'} color={air?.action === 'allow' ? 'var(--status-danger)' : 'var(--status-success)'} note={t('noc.bridge.air_note')} hint={t('noc.bridge.air_hint')} to="/zones" />
      </div>
      <Card id="noc-br-guards" title={t('noc.guards')} sub={t('noc.bridge.guards_sub', { stop, cnt })} hint={t('noc.bridges.hint')} actions={d && <GuardStrip data={d} size={16} />}>
        {d ? <VizSwitch id="noc-bridge-guards2" views={views} /> : <div className="noc-empty">{t('noc.loading')}</div>}
        <GuardEffects bridgeId={id} />
        <SampleSlider bridgeId={id} canOperate={ok} />
      </Card>
      <div className="noc-grid noc-g2">
        <Card title={selected ? guardName(selected.guard) : t('noc.guards.samples')} sub={selected && `${t('noc.guards.without')}: ${guardWithout(selected.guard)}`} hint={t('h.bridge.samples')}>
          {!selected?.samples.length ? <div className="noc-empty">{t('noc.guards.no_samples')}</div> : (
            <div className="noc-scroll"><table className="noc-table"><thead><tr><th>{t('noc.time')}</th><th>{t('noc.node')}</th><th>{t('noc.gateway')}</th><th>{t('noc.reason')}<HelpQ text={t('h.bridge.reason')} /></th><th /></tr></thead>
              <tbody>{selected.samples.map((x, i) => <tr key={i}><td>{clock(new Date(x.ts).getTime(), true)}</td><td>{x.from ? <EntityChip kind="node" id={x.from} /> : '—'}</td><td>{x.gateway ? <EntityChip kind="gateway" id={x.gateway} /> : '—'}</td><td className="noc-dim">{x.reason}</td><td className="r">{(x.from || x.gateway) && <FilterButton context={{ bridge_id: id, ...(x.from ? { from: x.from } : { gateway_id: x.gateway! }) }} me={me} label={`⛔ ${t('noc.filter')}`} small />}</td></tr>)}</tbody></table></div>)}
        </Card>
        <Card title={t('noc.bridge.events')} sub={t('noc.bridge.events_sub')} hint={t('h.bridge.events')}>
          {!events.data?.length ? <div className="noc-empty">{t('noc.empty')}</div> : (
            <div className="noc-scroll"><table className="noc-table"><thead><tr><th>{t('noc.time')}</th><th>{t('noc.decision')}<HelpQ text={t('h.bridge.decision')} /></th><th>{t('noc.topic')}</th></tr></thead>
              <tbody>{events.data.map((x, i) => <tr key={i}><td>{clock(new Date(x.ts).getTime(), true)}</td><td><span className="noc-tag">{x.decision}</span> <span className="noc-dim">{x.reason}</span></td><td className="noc-mono">{x.topic}</td></tr>)}</tbody></table></div>)}
        </Card>
      </div>
      <Card title={t('nt.out.title')} sub={t('nt.out.sub')}><Outages id={id} /></Card>
      {b && can(me.perms, 'bridges', 'configure') && <Card title={t('brc.test')} sub={t('nt.br.test_sub')}><TopicTest id={b.id} name={b.name} onDelete /></Card>}
      {dialog}
    </div>
  )
}
const modeVarOf = (m: Mode) => (m === 'stop' ? 'var(--status-info)' : m === 'count' ? 'var(--status-warning)' : 'var(--text-muted)')

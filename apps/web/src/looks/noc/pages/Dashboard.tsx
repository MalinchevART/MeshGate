/* Табло NOC (кръг 2): водеща новина → пулс (скорост, норма, четка) → числа-линкове → мостове (4 изгледа) · топлинна карта с групи по доверие ·
 * Sankey на зоните · дясна колона „Внимание“ (въпроси от прозореца на четката) + жива лента. */
import { ServicesProblem } from '../../_shared/mon/Services'
import { useLive } from '../../../core/live'
import { navigate } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { AttentionPanel, setAtt, useAttOpen, useAttention } from '../attention'
import BridgeViz from '../BridgeViz'
import { Card, HoursBadge, Kpi } from '../kit'
import Heat from '../Heat'
import Lead from '../Lead'
import Pulse from '../Pulse'
import Sankey from '../Sankey'
import { HorizonBand, RadialHours, StackedFlow } from '../../_shared/charts'
import { entityColor } from '../../../core/colors'
import { Panorama } from '../../_shared/pano'
import DashGrid from '../../_shared/dash/DashGrid'
import LiveNum from '../../../core/motion/LiveNum'
import type { DashCard } from '../../_shared/dash/DashGrid'
import { History, MyNet, NewGateways, Stopped, Trio } from '../../_shared/dash/blocks'
import HistBars, { WeekBars } from '../HistBars'
import { inGroup } from '../../../core/mon'
import type { MonNet } from '../../../core/mon'
import { useScope } from '../../../core/scope'
import { nocSetWin } from '../store'
import { AdvicePanel, useAdviceCount } from '../../../components/Advisor'
import { guardName, useGuardsMany } from '../guards'
import { ghostShare } from '../../../core/motion/ghost'
import { sliceIdx, sum, useDay24, useMatrix, usePulse } from '../data'
import type { Bridge } from '../data'
import { hoursFor, span, useNoc } from '../store'
import { Spark, clock, num, pct, short } from '../viz'

type Dash = { kpi: { nodes: { active: number; total: number }; packets: { total: number; per_hour: number; last_hour: number }; rf: { links: number; stable: number; nodes: number }; alarms: { open: number } } }

export default function NocDashboard({ me }: PageProps) {
  useLang()
  const s = useNoc()
  const attOpen = useAttOpen()
  const advN = useAdviceCount()
  const p = usePulse()
  const { cards: cards0 } = useAttention()
  const br = useLive<Bridge[]>('/v1/bridges', { interval: 8000 })
  const dash = useLive<Dash>('/v1/dashboard?hours=24', { interval: 20_000 })
  // числата в плочките са ВИНАГИ за 24 ч и от същите източници като другите екрани (възли: /v1/devices, гейтове: 24 ч) — не зависят от четката
  const mx24 = useMatrix(24)
  const scope = useScope(), mon = useLive<MonNet>('/v1/monitoring/network', { interval: 15_000 })
  const nodes = (() => { const L = mon.data?.nodes; if (!L) return null; const by = new Map(L.map((n) => [n.id, n])), N = L.filter((n) => inGroup(n, scope, new Set(), by)); return { on: N.filter((n) => n.state === 'online').length, all: N.length } })()
  const lead = cards0.find((c) => c.kind === 'anomaly' || c.kind === 'spike')
  const bridges = br.data ?? []
  const [ia, ib] = sliceIdx(p, span(s))
  const recv = p.recv.slice(ia, ib), blk = p.blk.slice(ia, ib)
  const mins = Math.max(1, ((ib - ia) * p.step) / 60e3)
  const up = bridges.filter((b) => b.health === 'up').length
  const d = dash.data
  const day = useDay24()
  // общите за 24 ч („минали / спрени“, дял) — от защитите на API-то (същото число като в Метро); часовите кофи служат само за графиките
  const gd = useGuardsMany(bridges.map((b) => b.id), 12_000)
  const gl = bridges.map((b) => gd[b.id]?.totals.h24)
  const canon = bridges.length && gl.every(Boolean) ? { recv: gl.reduce((a, x) => a + x!.received, 0), blk: gl.reduce((a, x) => a + x!.blocked, 0) } : undefined
  const wlabel = s.win ? `${clock(s.win.from)}–${clock(s.win.to)}` : t('noc.range_last', { r: s.range < 3600e3 ? `${s.range / 60e3} ${t('noc.min')}` : `${s.range / 3600e3} ${t('noc.h')}` })
  const sr = sum(recv), sb = sum(blk)
  const cards: DashCard[] = [
    { id: 'kpis', title: t('dash.c.kpis'), size: 'f', render: () => (
      <div className="noc-kpis noc-kpis--4">
        <Kpi label={t('noc.kpi.bridges')} value={<><LiveNum v={up} /><small>/ {bridges.length}</small></>} color={up === bridges.length ? 'var(--status-success)' : 'var(--status-warning)'} note={bridges.filter((b) => !b.enabled).length ? `${bridges.filter((b) => !b.enabled).length} ${t('noc.off')}` : t('noc.kpi.all_on')} to="/bridges" hint={t('noc.kpi.bridges_hint')} />
        <Kpi label={t('noc.kpi.gateways')} value={<LiveNum v={mx24.data?.summary.gateways} />} color="var(--status-info)" note={mx24.data ? `${mx24.data.summary.via_2 + mx24.data.summary.via_3plus} ${t('noc.kpi.multi')} · ${pct(mx24.data.totals.first_win_pct)} ${t('noc.heat.first')}` : ''} to="/gateways" hint={t('noc.kpi.gateways_hint')} />
        <Kpi label={t('noc.kpi.nodes')} value={nodes ? <><LiveNum v={nodes.on} /><small>/ {nodes.all}</small></> : '—'} color="var(--status-success)" note={d ? `${num(d.kpi.rf.stable)} / ${num(d.kpi.rf.links)} ${t('noc.kpi.links')}` : ''} to="/nodes" hint={t('noc.kpi.nodes_hint')} />
        <Kpi label={t('noc.kpi.waiting')} value={<LiveNum v={cards0.length} />} color={cards0.length ? 'var(--status-danger)' : 'var(--status-success)'} note={cards0.length ? t('noc.kpi.anoms_open') : t('noc.kpi.anoms_none')} onClick={() => setAtt(true)} hint={t('noc.kpi.anoms_hint')} />
      </div>) },
    { id: 'pano', title: t('pano.title'), size: 'f', render: () => <section className="noc-card noc-panocard"><Panorama me={me} /></section> },
    { id: 'rhythm', title: t('dash.c.rhythm'), size: 'h', render: () => <DaySection part="rhythm" day={day} canon={canon} /> },
    { id: 'guards', title: t('dash.c.stopped'), size: 'h', render: () => <DaySection part="guards" day={day} canon={canon} /> },
    { id: 'history', title: t('dash.c.history'), size: 'f', render: () => <Card title={t('hist.title')} sub={t('db.hist_sub')} hint={t('hist.hint')}><History Draw={HistBars} Week={WeekBars} onDay={(from, to) => { nocSetWin({ from, to }); navigate('/packets') }} /></Card> },
    { id: 'advice', title: t('dash.c.advice'), size: 'h', render: () => <Card title={t('adv.title', { n: advN })} sub={t('adv.sub')} hint={t('adv.hint')}><AdvicePanel me={me} max={6} compact /></Card> },
    { id: 'newgw', title: t('dash.c.newgw'), size: 'h', render: () => <Card title={t('db.new')} sub={t('db.new_sub')} hint={t('db.new_h')} actions={<button type="button" className="noc-link" onClick={() => navigate('/points')}>{t('nav.points')} →</button>}><NewGateways me={me} /></Card> },
    { id: 'pulse', title: t('dash.c.pulse'), size: 'f', render: () => <section className="noc-hero noc-hero--card"><Pulse kind="dash" /></section> },
    { id: 'bridges', title: t('dash.c.bridges'), size: 'h', render: () => (
      <Card title={t('noc.bridges')} sub={t('noc.bridges.sub')} hint={t('noc.bridges.hint')}
        actions={<button type="button" className="noc-link" onClick={() => navigate('/bridges')}>{t('noc.open_all')} →</button>}>
        {br.data ? <BridgeViz p={p} bridges={bridges} id="noc-dash-bridges" /> : <div className="noc-empty">{t('noc.loading')}</div>}
      </Card>) },
    { id: 'zones', title: t('dash.c.zones'), size: 'h', render: () => (
      <Card title={t('noc.zones.title')} sub={t('noc.zones.sub')} hint={t('noc.zones.hint')} actions={<><HoursBadge /><button type="button" className="noc-link" onClick={() => navigate('/zones')}>{t('noc.open_all')} →</button></>}>
        <Sankey height={340} limit={10} />
      </Card>) },
    { id: 'mynet', title: t('sc.net'), size: 'f', render: () => <Card title={t('sc.net')} sub={t('db.my_sub')} hint={t('sc.h')}><MyNet /></Card> },
    { id: 'heat', title: t('dash.c.heat'), size: 'f', render: () => (
      <Card title={t('noc.heat.title')} sub={t('noc.heat.sub')} hint={t('noc.heat.hint')} actions={<><HoursBadge /><button type="button" className="noc-link" onClick={() => navigate('/gateways')}>{t('noc.open_all')} →</button></>}>
        <Heat rows={6} compact />
      </Card>) },
  ]
  const more = cards0.filter((c) => c.id !== lead?.id).length
  const head = (
    <div className="noc-now">
      <button type="button" className={`noc-bang${cards0.length ? '' : ' ok'}${attOpen ? ' on' : ''}`} aria-expanded={attOpen} aria-controls="att" onClick={() => setAtt(!attOpen)}><b aria-hidden="true">{cards0.length ? '!' : '✓'}</b><span>{t('noc.att.title')}<small>{cards0.length ? t(attOpen ? 'db.att_hide' : 'db.att_show', { n: more }) : t('noc.kpi.anoms_none')}</small></span></button>
      <Lead me={me} />
    </div>)
  return <><ServicesProblem slim /><DashGrid look="noc" me={me} cards={cards} head={head} under={attOpen ? <div id="att" className="noc-attwide"><AttentionPanel me={me} max={3} skip={lead?.id} /></div> : null} /></>
}

function DaySection({ part, day, canon }: { part: 'rhythm' | 'guards'; day: ReturnType<typeof useDay24>; canon?: { recv: number; blk: number } }) {
  useLang()
  const tot = canon?.recv ?? sum(day.recv), blk = canon?.blk ?? sum(day.blk), share = tot ? (blk / tot) * 100 : null
  const ghost = ghostShare(day.mins, Date.now(), share)      // къде е била стрелката преди час
  const byHour = day.recv, peak = byHour.indexOf(Math.max(...byHour, 0)), peakH = new Date(day.t0 + peak * day.step).getHours(), hot = Math.max(1, Math.round(Math.max(0, ...byHour) * 0.8))
  const gtot = Object.entries(day.guards).map(([k, v]) => ({ k, v: sum(v) })).sort((a, b) => b.v - a.v), topG = gtot.slice(0, 5)
  const stops = [...topG.map((g) => ({ key: g.k, label: guardName(g.k), color: entityColor('zone', g.k), values: day.guards[g.k] }))]
  const rest = day.blk.map((v, i) => Math.max(0, v - topG.reduce((a, g) => a + (day.guards[g.k][i] ?? 0), 0)))
  if (sum(rest) > 0) stops.push({ key: 'rest', label: t('chart.other'), color: 'var(--text-muted)', values: rest })
  const pass = { key: 'pass', label: t('chart.passed'), color: 'var(--status-success)', values: day.recv.map((v, i) => Math.max(0, v - day.blk[i])) }, all = { key: 'blk', label: t('chart.stopped'), color: 'var(--status-warning)', values: day.blk }
  const radial = Array.from({ length: 24 }, (_, h) => byHour[(h - new Date(day.t0).getHours() + 24) % 24] ?? 0), say = t('noc.d.rhythm.say', { h: peakH, n: short(byHour[peak]) })
  if (part === 'rhythm') return (
    <Card title={t('noc.d.rhythm.title')} sub={t('db.day_sub')} hint={t('h.dashboard.rhythm')}>
      {!day.ready ? <div className="noc-empty">{t('noc.loading')}</div> : !tot ? <div className="noc-empty">{t('db.day0')}</div> : <Trio id="noc-rhythm" views={[
        { id: 'horizon', label: t('noc.d.horizon'), big: () => <HorizonBand title="" sentence={say} values={byHour} t0={day.t0} step={day.step} hotAbove={hot} now={Date.now()} unit="" height={150} />, small: () => <HorizonBand title="" sentence="" values={byHour} t0={day.t0} step={day.step} hotAbove={hot} unit="" height={56} /> },
        { id: 'radial', label: t('noc.d.radial'), big: () => <RadialHours title="" sentence={say} values={radial} nowHour={new Date().getHours()} size={270} />, small: () => <RadialHours title="" sentence="" values={radial} nowHour={new Date().getHours()} size={130} /> },
        { id: 'line', label: t('noc.d.line'), big: () => <StackedFlow title="" sentence={t('noc.d.flow.say', { p: short(tot - blk), s: short(blk) })} layers={[pass, all]} t0={day.t0} step={day.step} height={170} />, small: () => <StackedFlow title="" sentence="" layers={[pass, all]} t0={day.t0} step={day.step} height={80} /> },
      ]} />}
    </Card>)
  return (
    <Card title={t('db.stop')} sub={t('db.stop_sub')} hint={t('h.dashboard.guards')}>
      {!day.ready ? <div className="noc-empty">{t('noc.loading')}</div> : <Stopped share={share} ghost={ghost} total={blk} slices={gtot.map((g) => ({ key: g.k, label: guardName(g.k), value: g.v, color: entityColor('zone', g.k) }))} onOpen={() => navigate('/bridges')}
        chart={blk > 0 ? <StackedFlow title="" sentence="" layers={stops} t0={day.t0} step={day.step} height={150} onPick={() => navigate('/bridges')} /> : undefined} />}
    </Card>)
}

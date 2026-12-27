/* Табло: (1) водеща новина + „Какво чака теб“ (въпроси с едно действие), (2) числата — всяко е линк към историята си,
 * (3) метро картата като герой (или радар / списък), (4) защитите по линии и потоците между зоните с имена и цветове.
 * Всичко следва Машината на времето (лентата отгоре). */
import { useState } from 'react'
import { ServicesProblem } from '../../_shared/mon/Services'
import { Panorama } from '../../_shared/pano'
import { HelpQ } from '../../_shared/help'
import DashGrid from '../../_shared/dash/DashGrid'
import { History, MyNet, NewGateways, Stopped } from '../../_shared/dash/blocks'
import { Barriers, DayLine, MonthLine, WeekStops } from '../DayLines'
import '../net.css'
import type { DashCard } from '../../_shared/dash/DashGrid'
import { AdvicePanel, useAdviceCount } from '../../../components/Advisor'
import { ghostShare } from '../../../core/motion/ghost'
import { entityColor } from '../../../core/colors'
import { navigate } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { useNetCtx } from '../net'
import MetroMap from '../MetroMap'
import TimeBar from '../TimeBar'
import Radar from '../Radar'
import RadarWall from '../RadarWall'
import { BridgeStrip, FlowList, LiveTicker, MetroLegend } from '../parts'
import { Fig, Kpi, PageHead, SpPanel, num, pct } from '../kit'
import { toggleRadar, useSpatial } from '../store'
import { ActBtn, Inbox, useAttention } from '../attention'

const VIEWS = ['pano', 'metro', 'radar', 'table']

export default function SpDashboard({ me }: PageProps) {
  useLang()
  const net = useNetCtx()
  const advN = useAdviceCount()
  const sp = useSpatial()
  const tt = net.totals
  const bridges = net.bridges.filter((b) => !b.direct)
  const worst = [...bridges].sort((a, b) => b.blocked - a.blocked)
  const sEars = net.series.map((s) => s.ears), sBlk = net.series.map((s) => s.blocked), sAn = net.series.map((s) => s.anomalies)
  const rate = tt.received ? tt.blocked / tt.received : 0
  const { cards: cards0, hidden } = useAttention(net)
  const names = Object.fromEntries(bridges.map((b) => [b.key, b.name]))
  const win = net.live ? t('sp2.win24') : t('sp.kpi.that_hour')
  const calm = t('sp2.lead.calm_d', { b: num(tt.blocked), n: bridges.length, g: tt.active })
  const top = cards0[0], rest = cards0.slice(1)
  const [view, setView] = useState(() => { try { const v = localStorage.getItem('mg.sp.pano') ?? ''; return VIEWS.includes(v) ? v : 'pano' } catch { return 'pano' } })
  const [all, setAll] = useState(false)
  const tabs = <span className="pn-seg" role="tablist">{VIEWS.map((v) => <button key={v} type="button" role="tab" aria-selected={v === view} className={v === view ? 'on' : ''} onClick={() => { setView(v); try { localStorage.setItem('mg.sp.pano', v) } catch { /* само за този път */ } }}>{t(v === 'pano' ? 'pano.viz' : v === 'table' ? 'sp.viz.list' : `sp.viz.${v}`)}</button>)}</span>
  const head = (
    <div className="sp-now">
      <section className={`sp-now__a sp-now--${top ? top.tone : 'ok'}`}>
        <span className="sp-now__k">{top ? `${top.icon} ${t('sp2.lead.kicker')}` : `✔ ${t('sp2.lead.calm_k')}`}{!net.live && ` · ${net.hourLabel}`}</span>
        <b>{top ? top.title : t('sp2.lead.calm')}</b><p>{top ? top.why : calm}</p>
        {top ? <ActBtn c={top} me={me} /> : <button type="button" className="sp-btn sp-btn--sm" onClick={() => toggleRadar(true)}>◎ {t('sp2.wall.open')}</button>}
      </section>
      <section className="sp-now__b" id="sp-att">
        <span className="sp-now__k">{t('sp2.att.title', { n: rest.length })} <HelpQ text={t('sp2.att.hint')} />{rest.length > 0 && <button type="button" className="sp-btn sp-btn--sm" aria-expanded={all} onClick={() => setAll(!all)}>{all ? t('db.att_hide') : t('db.att_all')} {all ? '▴' : '▾'}</button>}</span>
        {rest.length ? rest.slice(0, 2).map((c) => <div key={c.id} className={`sp-now__r sp-now--${c.tone}`}><i aria-hidden="true">{c.icon}</i><span title={c.why}>{c.title}</span><ActBtn c={c} me={me} /></div>) : <p>{t('dash.att_none')}</p>}
      </section>
    </div>)
  const cards: DashCard[] = [
    { id: 'pano', title: t('dash.c.map'), size: 'f', render: () => (
      <section className="sp-panocard">
        {view === 'pano' ? <Panorama me={me} externalAt={sp.at} roots="stop" tabs={tabs} /> : <><div className="pn-head"><h2>{t('dash.c.map')}</h2>{tabs}</div>
          {view === 'metro' && <><MetroMap net={net} /><MetroLegend /></>}
          {view === 'radar' && <div className="sp-radarrow"><Radar net={net} /><div className="sp-radarrow__side"><h3>{t('sp.radar.read')}</h3><p>{t('sp.radar.read_d')}</p><ul>{net.bridges.map((b) => <li key={b.key}><BridgeStrip b={b} /></li>)}</ul></div></div>}
          {view === 'table' && <div className="sp-bridgelist">{net.bridges.map((b) => <BridgeStrip key={b.key} b={b} />)}</div>}</>}
      </section>) },
    { id: 'time', title: t('sp.time.title'), size: 'f', render: () => <TimeBar net={net} compact /> },
    { id: 'rhythm', title: t('dash.c.rhythm'), size: 'h', render: () => <Day net={net} part="rhythm" /> },
    { id: 'guards', title: t('dash.c.stopped'), size: 'h', render: () => <Day net={net} part="guards" /> },
    { id: 'history', title: t('dash.c.history'), size: 'f', render: () => <SpPanel title={t('hist.title')} sub={t('db.hist_sub')} hint={t('hist.hint')}><History Draw={MonthLine} Week={WeekStops} onDay={(_a, to) => navigate(`/packets?before=${encodeURIComponent(new Date(to).toISOString())}`)} /></SpPanel> },
    { id: 'advice', title: t('dash.c.advice'), size: 'h', render: () => <SpPanel title={t('adv.title', { n: advN })} hint={t('adv.hint')}><AdvicePanel me={me} max={6} compact /></SpPanel> },
    { id: 'newgw', title: t('dash.c.newgw'), size: 'h', render: () => <SpPanel title={t('db.new')} hint={t('db.new_h')} actions={<button type="button" className="sp-btn sp-btn--sm" onClick={() => navigate('/points')}>{t('nav.points')} →</button>}><NewGateways me={me} /></SpPanel> },
    { id: 'brguards', title: t('dash.c.brguards'), size: 'h', render: () => (
      <SpPanel title={t('sp.guards.title')} sub={t('sp2.guards.sub', { w: win, n: Math.max(...bridges.map((b) => b.stats.length), 0) })} hint={t('sp.guards.hint')}>
        {worst.length ? <div className="sp-bridgelist">{worst.map((b) => <BridgeStrip key={b.key} b={b} />)}</div> : <p className="sp-dim">{t('sp.bridges.none')}</p>}
      </SpPanel>) },
    { id: 'flows', title: t('dash.c.zones'), size: 'h', render: () => (
      <SpPanel title={t('sp.flows.title')} sub={t('sp2.flows.sub')} hint={t('h.dashboard.flows')} actions={<button type="button" className="sp-btn sp-btn--sm" onClick={() => navigate('/zones')}>{t('nav.zones')} →</button>}><FlowList flows={net.flows} names={names} limit={6} /></SpPanel>) },
    { id: 'mynet', title: t('sc.net'), size: 'f', render: () => <SpPanel title={t('sc.net')} sub={t('db.my_sub')} hint={t('sc.h')}><MyNet /></SpPanel> },
    { id: 'ticker', title: t('dash.c.ticker'), size: 'f', render: () => (
      <SpPanel title={t('sp.ticker.title')} sub={net.live ? t('sp.ticker.sub') : t('sp.ticker.sub_past')} hint={t('h.dashboard.ticker')}><LiveTicker live={net.live} n={8} /></SpPanel>) },
  ]
  return (
    <div className="sp-page"><ServicesProblem slim />
      <DashGrid look="spatial" me={me} cards={cards} head={head} under={all && rest.length ? <SpPanel title={t('sp2.att.title', { n: rest.length })}><Inbox cards={rest} me={me} hidden={hidden} /></SpPanel> : null} />
      {sp.radar && <RadarWall net={net} />}
    </div>
  )
}

function Day({ net, part }: { net: ReturnType<typeof useNetCtx>; part: 'rhythm' | 'guards' }) {
  useLang()
  const ser = net.series, t0 = ser[0]?.t ?? 0, step = ser.length > 1 ? ser[1].t - ser[0].t : 3600e3
  // същата единица като в NOC: пакетите, получени през bridges
  const recv = ser.map((x) => x.received), sum = (a: number[]) => a.reduce((x, y) => x + y, 0), tot = net.totals.received || sum(recv), stop = net.totals.blocked, share = tot ? (stop / tot) * 100 : null
  const peak = recv.indexOf(Math.max(...recv, 0)), ghost = net.live ? ghostShare(ser.map((x) => ({ t: x.t, step, recv: x.received, blk: x.blocked })), Date.now(), share) : null
  const g: Record<string, number> = {}
  net.bridges.forEach((b) => b.stats.forEach((x) => { g[x.guard] = (g[x.guard] ?? 0) + x.block }))
  const slices = Object.entries(g).filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1]).map(([k, v]) => ({ key: k, label: t(`noc.g.${k}`), value: v, color: entityColor('zone', k) })), rest = net.live ? Math.max(0, stop - sum(slices.map((x) => x.value))) : 0
  if (rest > 0) slices.push({ key: 'rest', label: t('chart.other'), value: rest, color: 'var(--text-muted)' })
  if (part === 'rhythm') return (
    <SpPanel title={t('noc.d.rhythm.title')} sub={t('db.day_line')} hint={t('h.dashboard.rhythm')}>
      {!sum(recv) ? <p className="sp-dim">{t('db.day0')}</p> : <><p className="sp-dim" style={{ margin: 0 }}>{t('db.peak', { h: new Date(t0 + peak * step).getHours(), n: num(recv[peak]) })}</p><DayLine vals={recv} t0={t0} step={step} hot={Math.max(...recv) * .8} /></>}
    </SpPanel>)
  return (
    <SpPanel title={t('db.stop')} sub={t('db.bar')} hint={t('h.dashboard.guards')}>
      <Stopped share={share} ghost={ghost} total={stop} slices={slices} onOpen={() => navigate('/bridges')} chart={tot ? <Barriers slices={slices} total={tot} passed={tot - stop} onOpen={() => navigate('/bridges')} /> : undefined} />
    </SpPanel>)
}

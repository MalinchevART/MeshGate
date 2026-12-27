/* Мониторинг в три раздела (една метро линия, три спирки):
 *  Сигнали — всички въпроси от кутията + времева линия на аномалиите (отворени/затворени) с виновник;
 *  Време — денонощието на мрежата: топлинна карта час × гейт от историята (същата като Машината на времето);
 *  Полезност — фунията ефир → декодирани → уловени → доставени + колко пропуска всяка линия. */
import { useMemo, useState } from 'react'
import { EntityChip, Tip, VizSwitch, NodeText } from '../../../components/kit'
import { useLive } from '../../../core/live'
import { Link, navigate } from '../../../core/router'
import { fmtDateTime, t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import type { Anom } from '../data'
import { useNetCtx } from '../net'
import { Inbox, cleanWhy, useAttention } from '../attention'
import { BridgeChip, Empty, Kpi, PageHead, SpPanel, ago, hhmm, lineColor, num, pct, shortName } from '../kit'
import { setAt } from '../store'
import { HeatBar, heatAt, heatColor } from '../../_shared/heat'
import type { HeatBy } from '../../_shared/heat'
import { HelpQ } from '../../_shared/help'
import SpAir from '../AirLines'
import EventsRow from '../../_shared/mon/EventsRow'
import TimeUtility from '../../_shared/mon/TimeUtility'

function Signals({ me }: PageProps) {
  const net = useNetCtx()
  const an = useLive<{ anomalies: Anom[] }>('/v1/analytics/anomalies?limit=100&status=all', { interval: 15_000 })
  const { cards, hidden } = useAttention(net)
  const every = an.data?.anomalies ?? []
  // числата горе са филтри към списъка отдолу: отворени / затворени / вид
  const [stF, setStF] = useState<'all' | 'open' | 'closed'>('all')
  const [kindF, setKindF] = useState<string | null>(null)
  const all = every.filter((a) => (stF === 'all' || (stF === 'open') === (a.status === 'open')) && (!kindF || a.kind === kindF))
  const open = every.filter((a) => a.status === 'open')
  const byKind = Object.entries(every.reduce<Record<string, number>>((a, x) => ({ ...a, [x.kind]: (a[x.kind] ?? 0) + 1 }), {})).sort((a, b) => b[1] - a[1])
  const mxK = Math.max(1, ...byKind.map((x) => x[1]))
  const who = (a: Anom) => a.culprit?.type === 'port' ? <b>{t('att.port_n', { n: a.subject })}</b> : a.culprit ? (a.culprit.type === 'bridge' ? <BridgeChip id={a.culprit.id} name={a.culprit.name} /> : <EntityChip kind={a.culprit.type === 'gateway' || a.kind.includes('gw') || a.kind === 'gateway_silent' ? 'gateway' : 'node'} id={a.culprit.id} name={a.culprit.name} />) : <NodeText text={a.subject} />
  return (
    <>
      <div className="sp-kpis sp-kpis--4">
        <Kpi label={t('sp2.mon.waiting')} value={cards.length} color={cards.some((c) => c.tone === 'bad') ? 'var(--status-danger)' : 'var(--status-warning)'} note={t('sp2.mon.waiting_n')} to="/dashboard" hint={t('h.monitor.waiting')} />
        <Kpi label={t('sp2.mon.open')} value={open.length} color="var(--status-danger)" active={stF === 'open'} hint={t('sp2.mon.filter_h')} onClick={() => { setStF(stF === 'open' ? 'all' : 'open'); setKindF(null) }} />
        <Kpi label={t('sp2.mon.closed')} value={every.length - open.length} color="var(--status-success)" active={stF === 'closed'} hint={t('sp2.mon.filter_h')} onClick={() => { setStF(stF === 'closed' ? 'all' : 'closed'); setKindF(null) }} />
        <Kpi label={t('sp2.mon.kinds')} value={byKind.length} color="var(--cat-3)" note={byKind.slice(0, 2).map(([k]) => t(`sp2.kind.${k}`)).join(' · ')} active={!!kindF} hint={t('sp2.mon.kinds_h')} onClick={() => { setKindF(null); setStF('all') }} />
      </div>
      <div className="sp-cols">
        <SpPanel title={t('sp2.att.title', { n: cards.length })} sub={t('sp2.att.sub')} hint={t('sp2.att.hint')} className="sp-c5"><Inbox cards={cards} me={me} hidden={hidden} limit={8} /></SpPanel>
        <SpPanel title={t('sp2.mon.history')} sub={t('sp2.mon.history_sub')} hint={t('h.monitor.history')} className="sp-c7">
          {!all.length ? <Empty>{t('sp.anom.none')}</Empty> : (
            <VizSwitch id="sp-mon" defaultView="tl" views={[
              { id: 'tl', label: t('sp2.mon.v_tl'), render: () => (
                <ol className="sp-tl2">{all.slice(0, 12).map((a) => (
                  <li key={a.id} className={a.status !== 'open' ? 'res' : a.score < 100 ? 'warn' : ''}>
                    <div className="sp-tl2__h"><Link to={`/anomalies/${a.id}`} className="sp-link"><b>{t(`sp2.kind.${a.kind}`)}</b></Link>{who(a)}<span className="sp-dim">{fmtDateTime(a.first_ts)} → {ago(a.last_ts)}</span>{a.status !== 'open' && <span className="sp-pill sp-pill--ok">✔ {t('sp2.mon.resolved')}</span>}</div>
                    <span>{cleanWhy(a.explain)}</span>
                    <div className="sp-chips"><button type="button" className="sp-btn sp-btn--sm" onClick={() => { setAt(Math.floor(Date.parse(a.first_ts) / 3600e3) * 3600e3); navigate('/dashboard') }}>⏱ {t('sp2.mon.goto_time')}</button></div>
                  </li>))}{all.length > 12 && <li className="res"><span className="sp-dim">{t('sp.more_n', { n: all.length - 12 })} → {t('sp.viz.table')}</span></li>}</ol>) },
              { id: 'kinds', label: t('sp2.mon.v_kinds'), render: () => <div className="sp-hbars">{byKind.map(([k, n]) => <button type="button" key={k} className={`sp-hbar-btn${kindF === k ? ' on' : ''}`} title={t('sp2.mon.kinds_h')} onClick={() => { setKindF(kindF === k ? null : k); setStF('all') }}><span>{t(`sp2.kind.${k}`)}</span><i style={{ width: `${(n / mxK) * 100}%`, ['--c' as any]: 'var(--status-danger)' }} /><b>{n}</b></button>)}</div> },
              { id: 'table', label: t('sp.viz.table'), render: () => (
                <div className="sp-scroll sp-scroll--tall"><table className="sp-table"><thead><tr><th>{t('sp2.mon.kind')}</th><th>{t('sp2.mon.who')}<HelpQ text={t('h.monitor.who')} /></th><th className="r">{t('sp2.mon.score')}<HelpQ text={t('h.monitor.score')} /></th><th>{t('sp2.mon.when')}</th><th>{t('sp2.mon.state')}<HelpQ text={t('h.monitor.state')} /></th></tr></thead>
                  <tbody>{all.map((a) => <tr key={a.id}><td><Link to={`/anomalies/${a.id}`} className="sp-link">{t(`sp2.kind.${a.kind}`)}</Link></td><td>{who(a)}</td><td className="r">{num(Math.round(a.score))}</td><td>{fmtDateTime(a.first_ts)}</td><td>{a.status}</td></tr>)}</tbody></table></div>) },
            ]} />
          )}
        </SpPanel>
      </div>
    </>
  )
}

function DayHeat() {
  const net = useNetCtx()
  const tl = useLive<{ hours: string[]; gw: [string, string, number, number, number, number, number][] }>('/v1/timeline?hours=24', { interval: 60_000 })
  const hours = (tl.data?.hours ?? []).map((h) => Date.parse(h))
  const rows = useMemo(() => {
    const m: Record<string, number[]> = {}
    for (const r of tl.data?.gw ?? []) { (m[r[0]] ??= new Array(hours.length).fill(0))[r[2]] += r[3] }
    return Object.entries(m).map(([id, v]) => ({ id, v, sum: v.reduce((a, b) => a + b, 0), name: net.gateways.find((g) => g.id === id)?.name ?? id })).sort((a, b) => b.sum - a.sum).slice(0, 28)
  }, [tl.data, net.gateways, hours.length])
  const [by, setBy] = useState<HeatBy>('all'), top = Math.max(1, ...rows.flatMap((r) => r.v))
  const tot = hours.map((_h, i) => rows.reduce((a, r) => a + r.v[i], 0)); const mxT = Math.max(1, ...tot)
  if (!tl.data) return <Empty>{t('sp.time.loading')}</Empty>
  return (
    <SpPanel title={t('sp2.mon.day')} sub={t('sp2.mon.day_sub2')} hint={t('sp2.mon.day_h')}>
      <VizSwitch id="sp-day" defaultView="heat" views={[
        { id: 'heat', label: t('sp.viz.heat'), render: () => (<><HeatBar max={top} by={by} onBy={setBy} num={num} />
          <div className="sp-scroll"><table className="sp-table sp-dayheat"><thead><tr><th>{t('sp.gw.gateway')}</th>{hours.map((h, i) => <th key={h} className="r">{i % 3 === 0 ? new Date(h).getHours() : ''}</th>)}<th className="r">{t('sp2.u.h24')}<HelpQ text={t('h.monitor-time.sum24')} /></th></tr></thead>
            <tbody>{rows.map((r) => <tr key={r.id}><td><EntityChip kind="gateway" id={r.id} name={shortName(r.name, 22)} /></td>{r.v.map((v, i) => { const rm = Math.max(1, ...r.v); return <td key={i} className="sp-dayheat__c" style={{ background: v ? heatColor(heatAt(v, rm, top, by)) : undefined }} onClick={() => { setAt(hours[i]); navigate('/dashboard') }}><Tip text={`${r.name} · ${hhmm(hours[i])} · ${num(v)}`}><span tabIndex={0}>&nbsp;</span></Tip></td> })}<td className="r">{num(r.sum)}</td></tr>)}</tbody></table></div></>) },
        { id: 'curve', label: t('sp2.mon.v_curve'), render: () => (
          <div className="sp-bars sp-bars--big">{tot.map((v, i) => <Tip key={i} text={`${hhmm(hours[i])} · ${num(v)}`}><i style={{ height: `${Math.max(2, (v / mxT) * 100)}%` }} tabIndex={0} onClick={() => { setAt(hours[i]); navigate('/dashboard') }} /></Tip>)}</div>) },
      ]} />
    </SpPanel>
  )
}

function Utility() {
  const net = useNetCtx()
  const brs = net.bridges.filter((b) => !b.direct)
  return (
      <SpPanel title={t('sp2.mon.lines')} sub={t('sp2.mon.lines_sub')} hint={t('h.monitor-utility.lines')}>
        <div className="sp-hbars">{brs.map((b) => <div key={b.key} style={{ ['--c' as any]: lineColor(b.key) }}><span><BridgeChip id={b.key} name={b.name} /></span><i style={{ width: `${b.received ? (1 - b.blocked / b.received) * 100 : 0}%` }} /><b>{b.received ? pct(1 - b.blocked / b.received) : '—'}</b></div>)}</div>
        <p className="sp-dim">{t('sp2.mon.lines_n')}</p>
      </SpPanel>
  )
}

const NoHead = () => null
export default function SpMonitor(p: PageProps) {
  useLang()
  const id = p.route.id
  return (
    <div className="sp-page">
      {id === 'monitor-time' ? <><PageHead kicker={t('sp2.mon.kicker')} title={t('nav.monitor_time')} sub={t('mo.q.sub')} /><DayHeat /><TimeUtility {...p} ui={{ Panel: SpPanel, Head: NoHead }} /><Utility /></> : id === 'monitor-air' ? <SpAir /> : <><PageHead kicker={t('sp2.mon.kicker')} title={t('nav.monitor')} sub={t('sp2.mon.sub_signals')} /><Signals {...p} /><EventsRow me={p.me} /></>}
    </div>
  )
}

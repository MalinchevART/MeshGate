/* „Обзор“ (NOC): съобщенията за 24 ч (площ ⇄ колони ⇄ хоризонт, с маркери) и числата под тях; най-долу редът „Събития“.
 * „Време и полезност“ и „Кой пречи“ са общи с Метро (looks/_shared/mon). */
import { Tip, VizSwitch } from '../../../components/kit'
import { navigate } from '../../../core/router'
import { useNodeTitle } from '../../../names'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { Donut } from '../../_shared/charts'
import { hhmm, dateHhmm } from '../../_shared/fmt'
import { batteryTone, familyLabel, familyQuery, markTarget, pktType, toneColor, useOverview } from '../../_shared/ops/monitor'
import type { Mark } from '../../_shared/ops/monitor'
import AnomalyLanes from '../AnomalyLanes'
import DayGrid from '../DayGrid'
import { Card, Kpi, PageTitle } from '../kit'
import { HelpQ } from '../../_shared/help'
import AirBoard from '../../_shared/mon/AirBoard'
import EventsRow from '../../_shared/mon/EventsRow'
import TimeUtility from '../../_shared/mon/TimeUtility'
import { Horizon, ago, num, short, useSize } from '../viz'

/* ---------- Обзор ---------- */
function Traffic({ buckets, marks, mode }: { buckets: { hour: string; count: number }[]; marks: Mark[]; mode: 'area' | 'bars' | 'horizon' }) {
  const [ref, { w }] = useSize<HTMLDivElement>(200)
  const h = 150, L = 38, B = 20, n = buckets.length
  if (!n) return <div className="noc-empty">{t('ops.mon.no_traffic')}</div>
  const vals = buckets.map((b) => b.count), mx = Math.max(1, ...vals)
  const t0 = Date.parse(buckets[0].hour), t1 = Date.parse(buckets[n - 1].hour) + 3600e3
  const pw = Math.max(40, w - L - 6), x = (i: number) => L + (n === 1 ? 0 : (i / (n - 1)) * pw), y = (v: number) => h - B - (v / mx) * (h - B - 8)
  const xt = (ms: number) => L + ((ms - t0) / (t1 - t0)) * pw
  const line = vals.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join('')
  const mk = marks.filter((m) => { const ms = Date.parse(m.ts); return ms >= t0 && ms <= t1 })
  return (
    <div ref={ref} className="mon-chart">
      {w > 0 && mode === 'horizon' && <div style={{ paddingLeft: L }}><Horizon values={vals} w={pw} h={56} bands={4} color="var(--accent-primary)" /></div>}
      {w > 0 && mode !== 'horizon' && (
        <svg width={w} height={h} role="img" aria-label={t('ops.mon.traffic')}>
          {[0, 0.5, 1].map((f) => <g key={f}><line x1={L} x2={w - 6} y1={y(mx * f)} y2={y(mx * f)} className="mon-grid" /><text x={L - 6} y={y(mx * f) + 4} textAnchor="end" className="mon-ax">{short(mx * f)}</text></g>)}
          {mode === 'area' && <><path d={`${line}L${x(n - 1)},${h - B}L${x(0)},${h - B}Z`} fill="var(--accent-primary)" opacity={0.16} /><path d={line} fill="none" stroke="var(--accent-primary)" strokeWidth={2} /></>}
          {mode === 'bars' && vals.map((v, i) => <rect key={i} x={x(i) - pw / n / 2 + 1} width={Math.max(2, pw / n - 2)} y={y(v)} height={h - B - y(v)} fill="var(--accent-primary)" opacity={0.85}><title>{`${hhmm(Date.parse(buckets[i].hour))} · ${num(v)}`}</title></rect>)}
          {buckets.filter((_b, i) => i % Math.max(1, Math.ceil(n / Math.max(2, Math.floor(pw / 70)))) === 0).map((b) => <text key={b.hour} x={x(buckets.indexOf(b))} y={h - 5} textAnchor="middle" className="mon-ax">{hhmm(Date.parse(b.hour))}</text>)}
          {mk.map((m, i) => (
            <g key={i} className="mon-mark" tabIndex={0} role="link" onClick={() => navigate(markTarget(m))} onKeyDown={(e) => { if (e.key === 'Enter') navigate(markTarget(m)) }}>
              <title>{`${dateHhmm(Date.parse(m.ts))} · ${m.label} — ${t('ops.mon.mark_go')}`}</title>
              <line x1={xt(Date.parse(m.ts))} x2={xt(Date.parse(m.ts))} y1={6} y2={h - B} stroke={m.kind === 'deadletter' || m.kind === 'notify_failed' ? 'var(--status-danger)' : 'var(--status-warning)'} strokeDasharray="3 3" strokeWidth={2} />
              <circle cx={xt(Date.parse(m.ts))} cy={8} r={4} fill={m.kind === 'deadletter' || m.kind === 'notify_failed' ? 'var(--status-danger)' : 'var(--status-warning)'} />
            </g>))}
        </svg>)}
    </div>
  )
}

function Overview() {
  const { ov, types, topo, marks } = useOverview()
  const nameOf = useNodeTitle()
  const b = ov?.buckets ?? []
  const total = b.reduce((s, x) => s + x.count, 0)
  const peak = b.reduce((m, x) => (x.count > m.count ? x : m), { hour: '', count: -1 })
  const last = b.length ? b[b.length - 1].count : 0
  const dead = marks.filter((m) => m.kind === 'deadletter').length
  const rulesOn = ov ? ov.rules.filter((r) => r.enabled).length : 0
  const tmax = Math.max(1, ...(types ?? []).map((x) => x.count))
  const fam = ov?.families ?? [], fmax = Math.max(1, ...fam.map((f) => f.count))
  const sliceColor = (i: number) => `var(--cat-${(i % 12) + 1})`
  return (
    <>
      <section className="noc-card mon-lead">
        <div className="mon-lead__n">
          <Tip text={t('ops.mon.lead_h')} more="/packets"><button type="button" className="mon-lead__v" onClick={() => navigate('/packets')}>{ov ? num(total) : '…'}</button></Tip>
          <span className="mon-lead__l">{t('ops.mon.lead_l')}</span>
          <span className="noc-dim">{peak.count >= 0 && t('ops.mon.peak', { h: hhmm(Date.parse(peak.hour)), n: num(peak.count) })}</span>
          <span className="noc-dim">{t('ops.mon.last_h', { n: num(last) })}</span>
          {marks.length > 0 && <Tip text={t('ops.mon.marks_h')}><button type="button" className="noc-chip" onClick={() => navigate(markTarget(marks[0]))}>{t('ops.mon.marks', { n: marks.length })}{dead ? ` · ${t('ops.mon.dead', { n: dead })}` : ''}</button></Tip>}
        </div>
        <div className="mon-lead__c">
          <VizSwitch id="noc-mon-traffic" defaultView="area" views={[
            { id: 'area', label: t('ops.viz.area'), render: () => <Traffic buckets={b} marks={marks} mode="area" /> },
            { id: 'bars', label: t('ops.viz.bars'), render: () => <Traffic buckets={b} marks={marks} mode="bars" /> },
            { id: 'horizon', label: t('noc.viz.horizon'), render: () => <Traffic buckets={b} marks={marks} mode="horizon" /> },
          ]} />
        </div>
      </section>
      <div className="noc-kpis noc-kpis--5 mon-kpis">
        <Kpi label={t('ops.mon.k_channels')} value={ov ? fam.length : '…'} hint={t('ops.mon.k_channels_h')} to="/packets" />
        <Kpi label={t('ops.mon.k_nodes')} value={ov ? ov.batteries.length : '…'} color="var(--status-info)" hint={t('ops.mon.k_nodes_h')} to="/nodes" />
        <Kpi label={t('ops.mon.k_rules')} value={ov ? `${rulesOn} / ${ov.rules.length}` : '…'} color="var(--cat-3)" hint={t('ops.mon.k_rules_h')} to="/routing" />
        <Kpi label={t('ops.mon.k_dedup')} value={num(ov?.mesh_deduped ?? 0)} color="var(--cat-4)" hint={t('ops.mon.k_dedup_h')} to="/packets" />
        <Kpi label={t('ops.mon.k_links')} value={topo ? num(topo.edges.length) : '…'} color="var(--status-success)" note={topo ? t('ops.mon.k_links_n', { n: topo.nodes }) : undefined} hint={t('ops.mon.k_links_h')} to="/map" />
      </div>
      <div className="noc-grid noc-g2">
        <Card title={t('ops.mon.types')} sub={t('ops.mon.types_sub')} hint={t('ops.mon.types_h')}>
          {!types?.length ? <div className="noc-empty">{t('ops.mon.no_types')}</div> : (
            <VizSwitch id="noc-mon-types" defaultView="bars" views={[
              { id: 'bars', label: t('ops.viz.bars'), render: () => <div className="noc-bars">{types.slice(0, 8).map((x) => <button type="button" key={x.type} className="noc-bars__row mon-row" title={t('ops.mon.types_go')} onClick={() => navigate(`/packets?type=${encodeURIComponent(x.type)}`)}><span>{pktType(x.type)}</span><div><i style={{ width: `${Math.max(2, (x.count / tmax) * 100)}%` }} /></div><b>{num(x.count)}</b></button>)}</div> },
              { id: 'donut', label: t('ops.viz.donut'), render: () => <Donut title={t('ops.mon.types')} sentence={t('ops.mon.types_h')} size={220} slices={types.slice(0, 8).map((x, i) => ({ key: x.type, label: pktType(x.type), value: x.count, color: sliceColor(i) }))} onPick={(k) => navigate(`/packets?type=${encodeURIComponent(k)}`)} /> },
            ]} />)}
        </Card>
        <Card title={t('ops.mon.batt')} sub={t('ops.mon.batt_sub')} hint={t('ops.mon.batt_h')}>
          {!ov?.batteries.length ? <div className="noc-empty">{t('ops.mon.no_batt')}</div> : (
            <VizSwitch id="noc-mon-batt" defaultView="bars" views={[
              { id: 'bars', label: t('ops.viz.bars'), render: () => <div className="noc-bars">{[...ov.batteries].sort((a, c) => a.battery - c.battery).slice(0, 10).map((x) => <button type="button" key={x.node} className="noc-bars__row mon-row" title={`${t('ops.mon.batt_go')} · ${ago(x.ts)}`} onClick={() => navigate(`/nodes/${encodeURIComponent(x.node)}`)}><span>{nameOf(x.node)}</span><div><i style={{ width: `${Math.max(2, x.battery)}%`, background: toneColor(batteryTone(x.battery)) }} /></div><b>{Math.round(x.battery)}%</b></button>)}</div> },
              { id: 'chips', label: t('ops.viz.chips'), render: () => <div className="mon-chips">{ov.batteries.slice(0, 24).map((x) => <button type="button" key={x.node} className="noc-chip" style={{ borderColor: toneColor(batteryTone(x.battery)) }} title={`${t('ops.mon.batt_go')} · ${ago(x.ts)}`} onClick={() => navigate(`/nodes/${encodeURIComponent(x.node)}`)}>{nameOf(x.node)}<b>{Math.round(x.battery)}%</b></button>)}</div> },
            ]} />)}
          <p className="noc-dim">{t('ops.mon.batt_legend')}</p>
        </Card>
        <Card title={t('ops.mon.chan')} sub={t('ops.mon.chan_sub')} hint={t('ops.mon.chan_h')}>
          {!fam.length ? <div className="noc-empty">{t('ops.mon.no_traffic')}</div> : <div className="noc-bars">{fam.slice(0, 8).map((f) => <button type="button" key={f.family} className="noc-bars__row mon-row" title={`${f.family} — ${t('ops.mon.chan_go')}`} onClick={() => navigate(`/packets?${familyQuery(f.family)}`)}><span>{familyLabel(f.family)}</span><div><i style={{ width: `${(f.count / fmax) * 100}%` }} /></div><b>{num(f.count)}</b></button>)}</div>}
        </Card>
        <Card title={t('ops.mon.rules')} sub={t('ops.mon.rules_sub')} hint={t('ops.mon.rules_h')} flush>
          {!ov?.rules.length ? <div className="noc-empty">{t('ops.mon.no_rules')}</div> : (
            <div className="noc-scroll"><table className="noc-table"><thead><tr><th>{t('ops.mon.rule')}</th><th className="r">{t('ops.mon.matched')}<HelpQ text={t('h.monitor.matched')} /></th><th className="r">{t('ops.mon.fwd')}<HelpQ text={t('h.monitor.fwd')} /></th><th className="r">{t('ops.mon.err')}<HelpQ text={t('h.monitor.err')} /></th><th>{t('ops.mon.last')}<HelpQ text={t('h.monitor.last')} /></th></tr></thead>
              <tbody>{ov.rules.map((r) => <tr key={r.name} className="mon-tr" onClick={() => navigate(`/routing?rule=${encodeURIComponent(r.name)}`)} title={t('ops.mon.rules_go')}><td>{!r.enabled && <span className="noc-dim">⏸ </span>}{r.name}</td><td className="r">{num(r.matched)}</td><td className="r">{num(r.forwarded)}</td><td className="r" style={{ color: r.errors ? 'var(--status-danger)' : undefined }}>{r.errors || '·'}</td><td>{r.last_fired_at ? ago(r.last_fired_at) : '—'}</td></tr>)}</tbody></table></div>)}
        </Card>
      </div>
    </>
  )
}

const ui = { Panel: Card, Head: PageTitle }
export default function NocMonitor(p: PageProps) {
  useLang()
  const id = p.route.id
  return (
    <div className="mon">
      {id === 'monitor-time' ? <TimeUtility {...p} ui={ui} lead={<DayGrid />} /> : id === 'monitor-air' ? <AirBoard {...p} ui={ui} /> : <><PageTitle title={t('nav.monitor')} sub={t('ops.mon.sub_over')} /><Overview /><AnomalyLanes /><EventsRow me={p.me} /></>}
    </div>
  )
}

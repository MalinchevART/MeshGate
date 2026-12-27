/* „Време и полезност“ — един раздел: горе колко от чутото стига до полза (с обяснение до всяко число), после кога се чува
 * най-добре (дни × часове по местния час, четири цвята, избор на устройства), накрая водопадът на връзките. */
import { useMemo, useState } from 'react'
import { useLive } from '../../../core/live'
import { snrTone, snrVar } from '../../../core/mon'
import { navigate } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import { useNodeTitle } from '../../../names'
import type { PageProps } from '../../types'
import { HelpQ } from '../help'
import { dateHhmm, dayMon } from '../fmt'
import { FUNNEL_GO, FUNNEL_LEVELS, bucketAxis, bucketMs, drillNode, snrColor, useCellIndex, useFunnel, useSnrTone, useWaterfall } from '../ops/monitor'
import { GroupPick, SnrLegend, db, nf, useGroup, useNetwork } from './common'
import type { MonUi } from './common'

interface Quality { cells: { dow: number; h: number; snr: number; n: number }[]; days: number; tz: string; now: { dow: number; h: number }; devices: number | null
  verdict: { action: 'now' | 'later' | 'flat' | 'no_data'; median?: number; now?: number | null; hour?: number; snr?: number; tomorrow?: boolean; short_history?: boolean } }
const DOW = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'] as const
const COLORS: Record<string, string> = { air: 'var(--cat-1)', decoded: 'var(--cat-4)', captured: 'var(--cat-3)', delivered: 'var(--status-success)', deadletter: 'var(--status-danger)' }
const hh = (h: number) => `${String(h).padStart(2, '0')}:00`

function Usefulness() {
  const [period, setPeriod] = useState(24)
  const d = useFunnel(period).data
  const air = Math.max(1, d?.air ?? 1)
  return (
    <>
      <div className="ui-tabs" role="group">{[24, 168, 720].map((p) => <button key={p} type="button" className={period === p ? 'on' : ''} aria-pressed={period === p} onClick={() => setPeriod(p)}>{t(`mo.u.p${p}`)}</button>)}</div>
      {!d ? <p className="mo-dim">{t('ui.loading')}</p> : <div className="mo-fun">{FUNNEL_LEVELS.map((k) => (
        <button key={k} type="button" className="mo-fun__r" onClick={() => navigate(FUNNEL_GO[k])}>
          <b>{nf(d[k])}</b><strong>{t(`mo.u.${k}`)}</strong><i><u style={{ width: `${Math.min(100, d[k] ? Math.max(1.5, (d[k] / air) * 100) : 0)}%`, background: COLORS[k] }} /></i><span>{t(`mo.u.${k}_t`)}</span></button>))}</div>}
    </>)
}

function Best() {
  const G = useGroup()
  const { net } = useNetwork()
  const [mode, setMode] = useState<'week' | 'hours'>('week')
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || 'Europe/Sofia'
  const ids = G.g === 'pick' ? [...G.picked].sort().join(',') : ''
  const q = useLive<Quality>(G.g === 'pick' && !ids ? null : `/v1/monitoring/quality?group=${G.g === 'pick' ? 'all' : G.g}&ids=${encodeURIComponent(ids)}&tz=${encodeURIComponent(tz)}`, { interval: 120_000 })
  const d = q.data, v = d?.verdict
  const at = useMemo(() => new Map((d?.cells ?? []).map((c) => [`${c.dow}|${c.h}`, c])), [d])
  const hours = useMemo(() => Array.from({ length: 24 }, (_x, h) => { const L = (d?.cells ?? []).filter((c) => c.h === h); const n = L.reduce((a, c) => a + c.n, 0); return n ? { snr: L.reduce((a, c) => a + c.snr * c.n, 0) / n, n } : null }), [d])
  const hv = hours.filter(Boolean).map((x) => x!.snr), lo = Math.min(...hv) - 1, hi = Math.max(...hv)
  const say = !v ? null : v.action === 'now' ? t('mo.q.now', { a: db(v.now), b: db(v.median) }) : v.action === 'later' ? t(v.tomorrow ? 'mo.q.later_t' : 'mo.q.later', { h: hh(v.hour!), a: db(v.snr), b: db(v.now) }) : v.action === 'flat' ? t('mo.q.flat') : t('mo.q.none')
  return (
    <>
      <GroupPick {...G} net={net} />
      {G.g === 'pick' && !ids ? <p className="mo-note">{t('mo.q.pick')}</p> : q.error && !d ? <p className="mo-err">{String(q.error.message ?? q.error)}</p> : !d ? <p className="mo-dim">{t('ui.loading')}</p> : <>
        <p className={`mo-say mo-say--${v!.action}`}>{say}{v!.short_history && <small>{t('mo.q.short', { n: d.days })}</small>}</p>
        {d.cells.length > 0 && <>
          <div className="ui-tabs" role="group">{(['week', 'hours'] as const).map((k) => <button key={k} type="button" className={mode === k ? 'on' : ''} aria-pressed={mode === k} onClick={() => setMode(k)}>{t(`mo.q.v_${k}`)}</button>)}</div>
          {mode === 'week' ? (
            <div className="mo-week" role="img" aria-label={t('mo.q.title')}>
              <div><span />{Array.from({ length: 24 }, (_x, h) => <em key={h}>{h % 3 === 0 ? h : ''}</em>)}</div>
              {DOW.map((k, i) => <div key={k}><span>{t(`ops.dow.${k}` as any)}</span>{Array.from({ length: 24 }, (_x, h) => { const c = at.get(`${i + 1}|${h}`); return <i key={h} className={d.now.dow === i + 1 && d.now.h === h ? 'now' : ''} style={c ? { background: snrVar(snrTone(c.snr)) } : undefined} title={`${t(`ops.dow.${k}` as any)} ${hh(h)} · ${c ? `${db(c.snr)} · ${t('mo.pk', { n: nf(c.n) })}` : t('ops.time.no_data')}`} /> })}</div>)}
            </div>) : (
            <div className="mo-hours">{hours.map((x, h) => <div key={h} className={d.now.h === h ? 'now' : ''} title={x ? `${hh(h)} · ${db(x.snr)} · ${t('mo.pk', { n: nf(x.n) })}` : `${hh(h)} · ${t('ops.time.no_data')}`}><i style={{ height: x ? `${Math.max(6, ((x.snr - lo) / Math.max(1, hi - lo)) * 100)}%` : 2, background: x ? snrVar(snrTone(x.snr)) : 'var(--border-default)' }} /><em>{h % 3 === 0 ? h : ''}</em></div>)}</div>)}
          <SnrLegend /></>}
        <p className="mo-dim">{t('mo.q.note', { tz: d.tz, n: d.days })}{d.devices != null && ` ${t('mo.q.devices', { n: d.devices })}`}</p>
      </>}
    </>)
}

function Waterfall() {
  const [period, setPeriod] = useState(168)
  const wf = useWaterfall(period).data
  const tone = useSnrTone(), nameOf = useNodeTitle(), idx = useCellIndex(wf)
  const axis = useMemo(() => bucketAxis(wf?.hours ?? period, wf?.grain ?? 'day'), [wf?.hours, wf?.grain, period])
  const edges = wf?.edges ?? []
  return (
    <>
      <div className="ui-tabs" role="group">{[24, 168].map((p) => <button key={p} type="button" className={period === p ? 'on' : ''} aria-pressed={period === p} onClick={() => setPeriod(p)}>{t(`mo.u.p${p}`)}</button>)}</div>
      {!wf ? <p className="mo-dim">{t('ui.loading')}</p> : !edges.length ? <p className="mo-dim">{t('mo.w.none')}</p> : (
        <div className="mo-wf" style={{ ['--cols' as any]: axis.length }}>
          <div className="mo-wf__r"><span />{axis.map((k, i) => <em key={k}>{axis.length <= 8 || i % 4 === 0 ? (wf.grain === 'day' ? dayMon(bucketMs(k)) : new Date(bucketMs(k)).getHours()) : ''}</em>)}</div>
          {edges.map((e) => <div key={`${e.from}>${e.to}`} className="mo-wf__r"><button type="button" className="mo-lnk" onClick={() => drillNode(e.from)} title={t('mo.w.go')}>{nameOf(e.to)} → {nameOf(e.from)}</button>
            {axis.map((k) => { const x = idx.get(`${e.from}>${e.to}@${k}`); return <i key={k} style={x && x.snr != null ? { background: snrColor(tone(x.snr)) } : undefined} title={x ? `${dateHhmm(bucketMs(k))} · ${db(x.snr)} · ${t('mo.w.reports', { n: x.n })}` : `${dateHhmm(bucketMs(k))} · ${t('mo.w.silence')}`}>{x?.snr != null && axis.length <= 8 ? Math.round(x.snr) : ''}</i> })}</div>)}
        </div>)}
      <SnrLegend />
    </>)
}

export default function TimeUtility({ ui, lead }: PageProps & { ui: MonUi; /** първата карта на облика */ lead?: React.ReactNode }) {
  useLang()
  const { Panel, Head } = ui
  return (
    <>
      <Head title={t('nav.monitor_time')} sub={t('mo.q.sub')} />
      {lead}
      <Panel title={<>{t('mo.u.title')}<HelpQ text={t('mo.u.h')} /></>} sub={t('mo.u.sub')} id="utility"><Usefulness /></Panel>
      <Panel title={<>{t('mo.q.title')}<HelpQ text={t('mo.q.h')} /></>} sub={t('mo.q.sub2')} id="best"><Best /></Panel>
      <Panel title={<>{t('mo.w.title')}<HelpQ text={t('mo.w.h')} /></>} sub={t('mo.w.sub')} id="waterfall"><Waterfall /></Panel>
    </>)
}

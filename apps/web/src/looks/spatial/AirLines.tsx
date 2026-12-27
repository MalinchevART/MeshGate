/* Метро: „Кой пречи“ — всяко устройство е линия, причините са спирки по нея; клик на спирка отваря подробностите. */
import { useState } from 'react'
import { AIR_SHELVES } from '../../core/airboard'
import { idsOf } from '../../core/airboard'
import type { AirSubject } from '../../core/airboard'
import { inGroup } from '../../core/mon'
import { Link } from '../../core/router'
import { fmtDateTime, t, useLang } from '../../i18n'
import { Detail, say, titleOf, useBoard } from '../_shared/mon/AirBoard'
import { GroupPick, useGroup, useNetwork } from '../_shared/mon/common'
import { CapturePanel, HopsPanel } from '../_shared/measure'
import { Empty, Kpi, PageHead, SpPanel } from './kit'
import './net.css'

const COL: Record<string, string> = { hurts: 'var(--status-danger)', jam: 'var(--status-danger)', key: 'var(--status-info)', helps: 'var(--status-success)', check: 'var(--status-warning)', silent: 'var(--text-muted)', few: 'var(--text-muted)' }
function Line({ s }: { s: AirSubject }) {
  const [on, setOn] = useState<number | null>(null)
  const { by } = useNetwork(), name = s.node ? by.get(s.node)?.name ?? s.title : titleOf(s)
  return (
    <div className="al" style={{ ['--c' as any]: COL[s.shelf] }}>
      <div className="al-h">{s.node ? <Link to={`/${s.gw ? 'gateways' : 'nodes'}/${encodeURIComponent(s.node)}`}>{name}</Link> : name}</div>
      <div className="al-l">{s.reasons.map((r, i) => <button key={i} type="button" className={on === i ? 'on' : ''} aria-expanded={on === i} onClick={() => setOn(on === i ? null : i)}><i /><span>{say(r)}</span></button>)}</div>
      {on != null && <div className="ms air al-d"><Detail r={s.reasons[on]} /></div>}
    </div>)
}

export default function SpAir() {
  useLang()
  const { board, ready, at, error } = useBoard(), { net, by } = useNetwork(), G = useGroup()
  const [open, setOpen] = useState<Record<string, boolean>>({})
  const keep = (s: AirSubject) => G.g === 'all' || idsOf(s).some((id) => { const n = by.get(id); return !!n && inGroup(n, G.g, G.picked, by) })
  const L = AIR_SHELVES.map((k) => ({ k, l: board[k].filter(keep) })), first = L.find((x) => x.k !== 'few' && x.l.length)?.k
  const show = (k: string) => open[k] ?? k === first
  return (
    <>
      <PageHead kicker={t('sp2.mon.kicker')} title={t('nav.monitor_air')} sub={at ? t('mo.air.at', { t: fmtDateTime(at) }) : t('mo.air.sub')} />
      <GroupPick {...G} net={net} />
      {error && <p className="danger">{String((error as any).message ?? error)}</p>}
      <div className="sp-kpis sp-kpis--5">{L.filter((x) => x.k !== 'few' && x.k !== 'silent').map((x) => <Kpi key={x.k} label={t(`mo.air.g_${x.k}`)} value={x.l.length} color={COL[x.k]} hint={t(`mo.air.g_${x.k}_t`)} active={show(x.k)} onClick={() => setOpen({ ...open, [x.k]: !show(x.k) })} />)}</div>
      {!ready ? <Empty>{t('sp.time.loading')}</Empty> : L.map(({ k, l }) => (
        <SpPanel key={k} id={`air-${k}`} title={`${t(`mo.air.g_${k}`)} · ${l.length}`} sub={t(`mo.air.g_${k}_t`)} actions={<button type="button" className="sp-btn sp-btn--sm" aria-expanded={show(k)} onClick={() => setOpen({ ...open, [k]: !show(k) })}>{t(show(k) ? 'nt.hide' : 'nt.show')}</button>}>
          {show(k) && (!l.length ? <p className="sp-dim">{t(`mo.air.g_${k}_0`)}</p> : l.map((s) => <Line key={s.id} s={s} />))}</SpPanel>))}
      <SpPanel title={t('ms.hops.title')} sub={t('ms.hops.sub')}><HopsPanel /></SpPanel>
      <SpPanel title={t('ms.capture.title')} sub={t('ms.capture.sub')}><CapturePanel /></SpPanel>
    </>)
}

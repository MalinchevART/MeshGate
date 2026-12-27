/* Общи блокове за Табло/Мостове: лента на защитите, аномалии, потоци, жив поток, легенда на метрото. */
import { words } from '../_shared/mon/PacketsScreen'
import type { PkSay } from '../_shared/mon/PacketsScreen'
import type { MonNet } from '../../core/mon'
import { portOf } from '../_shared/ops/incident'
import { typeLabel } from '../noc/Tape'
import { useEffect, useState } from 'react'
import { EntityChip, Glyph, Tip, NodeText } from '../../components/kit'
import { FilterButton } from '../../components/FilterModal'
import { usePacketStream } from '../../components/ui'
import { navigate } from '../../core/router'
import { useLive } from '../../core/live'
import { t, useLang } from '../../i18n'
import type { Anom, BrNode, Flow, GStat } from './data'
import { Empty, lineColor, lineName, num, pct, zoneColor, zoneName } from './kit'
import { setFocus } from './store'
import type { Me } from '../../core/types'
import { hhmmss } from '../_shared/fmt'

/** 15 мини-клетки: режимът е запълване, червено = спира, СКОК = рамка */
export function Barcode({ stats, color, h = 18 }: { stats: GStat[]; color: string; h?: number }) {
  return (
    <span className="sp-barcode" style={{ ['--c' as any]: color, height: h }} aria-hidden="true">
      {stats.map((s) => (
        <Tip key={s.guard} content={<><b>{t(`noc.g.${s.guard}`)}</b><div>{t(`sp.mode.${s.mode}`)} · ✋ {num(s.block)}</div></>}>
          <i className={`m-${s.mode}${s.block > 0 && s.mode === 'stop' ? ' hit' : ''}${s.spike ? ' spike' : ''}`} />
        </Tip>
      ))}
    </span>
  )
}

/** ред на мост: линията, здраве, 15 пункта, колко минава */
export function BridgeStrip({ b, onClick }: { b: BrNode; onClick?: () => void }) {
  useLang()
  const col = lineColor(b.key)
  const flow = b.stats.length ? b.stats[b.stats.length - 1].after : 1
  return (
    <button type="button" className="sp-bstrip" style={{ ['--c' as any]: col }} onClick={onClick ?? (() => navigate(b.direct ? '/gateways?bridge=direct' : `/bridges/${b.key}`))}
      onMouseEnter={() => setFocus({ kind: 'bridge', id: b.key })} onMouseLeave={() => setFocus(null)}>
      <span className="sp-bstrip__name"><i className="sp-bstrip__dot" /><b>{lineName(b)}</b>{!b.direct && <em className={`sp-health sp-health--${b.health}`}>{t(`sp.health.${b.health}`)}</em>}</span>
      {b.direct ? <span className="sp-dim">{t('sp.direct_hint')}</span> : <Barcode stats={b.stats} color={col} />}
      <span className="sp-bstrip__num">
        <b>{num(b.received)}</b> <small>{t('sp.bridge.in')}</small>
        {!b.direct && <><span className="sp-flowbar"><i style={{ width: `${Math.max(2, flow * 100)}%` }} /></span><b className={b.blocked ? 'danger' : ''}>✋ {num(b.blocked)}</b></>}
      </span>
      {b.spikes > 0 && <em className="sp-spiket">{t('sp.guard.spike')} ×{b.spikes}</em>}
    </button>
  )
}

const KIND_ICON: Record<string, string> = { flood: '⚡', misconfig_gw: '⚙', spoof: '🎭', gateway_silent: '🔇', gateway_deaf: '🎧', bridge_degraded: '⛓', unknown_port: '❓', noisy_node: '📢' }
export function AnomalyList({ items, me, limit = 5 }: { items: Anom[]; me: Me; limit?: number }) {
  useLang()
  if (!items.length) return <Empty>{t('sp.anom.none')}</Empty>
  return (
    <ul className="sp-anoms">
      {items.slice(0, limit).map((a) => {
        const isGw = a.culprit?.type === 'gateway' || a.kind.includes('gw')
        return (
          <li key={a.id} className={a.score > 100 ? 'hi' : ''}>
            <span className="sp-anoms__k" title={a.kind}>{KIND_ICON[a.kind] ?? '⚡'} {t(`sp.anom.k.${a.kind}`)}</span>
            <span className="sp-anoms__w">{a.culprit && a.culprit.type !== 'port' ? <EntityChip kind={isGw ? 'gateway' : 'node'} id={a.culprit.id} name={a.culprit.name} /> : <NodeText text={a.subject} />}</span>
            <span className="sp-anoms__x">{a.explain}</span>
            <span className="sp-anoms__a">
              {a.culprit && <FilterButton me={me} small label={`⛔ ${t('sp.filter')}`} context={portOf(a) != null ? { portnum: portOf(a)! } : isGw ? { gateway_id: a.culprit.id } : { from: a.culprit.id }} />}
              <button type="button" className="sp-btn sp-btn--sm" onClick={() => navigate(portOf(a) != null ? `/anomalies/${a.id}` : a.culprit ? (isGw ? `/gateways/${encodeURIComponent(a.culprit.id)}` : `/nodes/${encodeURIComponent(a.culprit.id)}`) : '/monitor')}>{t('sp.open')}</button>
            </span>
          </li>
        )
      })}
      {items.length > limit && <li className="sp-more-li"><button type="button" className="sp-btn sp-btn--sm" onClick={() => navigate('/monitor')}>{t('sp.more_n', { n: items.length - limit })}</button></li>}
    </ul>
  )
}

export function FlowList({ flows, limit = 6, names = {} }: { flows: Flow[]; limit?: number; names?: Record<string, string> }) {
  useLang()
  const nm = (z: string) => <span className="sp-zn-chip" style={{ ['--c' as any]: zoneColor(z) }}><i />{zoneName(z, names)}</span>
  const rows = flows.slice(0, limit)
  if (!rows.length) return <Empty>{t('sp.flows.none')}</Empty>
  const mx = Math.max(1, ...rows.map((f) => f.total))
  return (
    <ul className="sp-flows">
      {rows.map((f) => (
        <li key={`${f.src}>${f.dst}`} onClick={() => navigate('/zones')} tabIndex={0} role="link" onKeyDown={(e) => { if (e.key === 'Enter') navigate('/zones') }}>
          <span className="sp-flows__n">{nm(f.src)} <b>→</b> {nm(f.dst)}</span>
          <span className="sp-flows__bar"><i className="a" style={{ width: `${(f.allow / mx) * 100}%`, background: zoneColor(f.src) }} /><i className="m" style={{ width: `${(f.monitor / mx) * 100}%` }} /><i className="d" style={{ width: `${(f.deny / mx) * 100}%` }} /></span>
          <span className="sp-flows__v">{num(f.total)}{f.deny > 0 && <b className="danger"> ✋{num(f.deny)}</b>}</span>
        </li>
      ))}
    </ul>
  )
}

type Pkt = { id: string; ts: string; topic: string; packet_type: string; node?: string | null }
type TkPkt = PkSay & { id: string; ts: string; channel?: string | null; node?: string | null; from?: string | null }
/** Кой какво каза и през кой гейт дойде. */
export function LiveTicker({ live, n = 7 }: { live: boolean; n?: number }) {
  useLang()
  const q = useLive<TkPkt[]>(live ? `/v1/packets?limit=${n}&full=1` : null, { interval: 5_000 }), net = useLive<MonNet>(live ? '/v1/monitoring/network' : null, { interval: 30_000 })
  if (!live) return <Empty>{t('sp.ticker.past')}</Empty>
  const by = new Map((net.data?.nodes ?? []).map((x) => [x.id, x.name])), nm = (x?: string | null) => (x ? by.get(x.toLowerCase()) ?? x : null)
  if (!q.data?.length) return <Empty>{t('sp.ticker.wait')}</Empty>
  return <ul className="sp-tk" aria-live="off">{q.data.map((p) => <li key={p.id} onClick={() => navigate(p.from ? `/packets?from=${encodeURIComponent(p.from)}` : '/packets')}><span className="mono">{hhmmss(p.ts)}</span><b>{words(p)}</b><span className="sp-dim">{nm(p.from) ?? p.topic}{p.node && p.node !== p.from ? ` · ${t('db.via', { g: nm(p.node)! })}` : ''}{p.channel ? ` · #${p.channel}` : ''}</span></li>)}</ul>
}

/** какво означава всеки знак на метро картата — сгъваема легенда */
export function MetroLegend() {
  useLang()
  const items: [string, string][] = [
    ['sp.leg.line', 'sp.leg.line_d'], ['sp.leg.station', 'sp.leg.station_d'], ['sp.leg.interchange', 'sp.leg.interchange_d'], ['sp.leg.guard', 'sp.leg.guard_d'],
    ['sp.leg.thin', 'sp.leg.thin_d'], ['sp.leg.district', 'sp.leg.district_d'], ['sp.leg.unknown', 'sp.leg.unknown_d'], ['sp.leg.more', 'sp.leg.more_d'],
  ]
  return (
    <details className="sp-legend">
      <summary><Glyph id="info" /> {t('sp.leg.title')}</summary>
      <dl>{items.map(([k, d]) => <div key={k}><dt>{t(k)}</dt><dd>{t(d)}</dd></div>)}</dl>
    </details>
  )
}
export { pct }

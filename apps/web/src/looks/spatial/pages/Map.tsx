/* Карта в Метро: същата географска карта като в NOC (looks/_shared/mon/MapScreen), нарисувана като метро — гейтът е спирка, линиите са тънки и
 * показват само състоянието, тихите в избрания от Машината на времето час са бледи. Под нея: линиите и спирките им, плътността, таблицата. */
import { useMemo } from 'react'
import { EntityChip, VizSwitch } from '../../../components/kit'
import { healthTone } from '../../../core/mon'
import type { MonNode } from '../../../core/mon'
import { navigate } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { HelpQ } from '../../_shared/help'
import MapScreen from '../../_shared/mon/MapScreen'
import { useNetwork } from '../../_shared/mon/common'
import { DIRECT } from '../data'
import { BridgeChip, Empty, PageHead, SpPanel, ago, lineColor, num } from '../kit'
import { useNetCtx } from '../net'
import { TimeSlot } from '../TimeBar'
import '../points.css'
import { useWidth } from '../useSize'

// контур на България (lat, lng) за „Плътност“ — ориентир, не точна граница
const OUT: [number, number][] = [[44.22, 22.68], [43.98, 22.86], [43.82, 23.23], [43.73, 23.97], [43.70, 24.9], [43.62, 25.35], [43.85, 25.95], [44.05, 26.6], [44.12, 27.26], [44.2, 27.9], [43.68, 28.6], [43.2, 27.95], [42.5, 27.47],
  [41.98, 28.0], [41.77, 26.2], [41.52, 26.1], [41.35, 25.5], [41.4, 24.7], [41.3, 24.0], [41.57, 23.73], [41.4, 23.2], [41.6, 22.85], [42.28, 22.7], [42.35, 22.35], [43.0, 22.9], [43.8, 22.4]]
const B = { la0: 41.1, la1: 44.4, lo0: 22.2, lo1: 28.8 }
const ui = { Panel: SpPanel, Head: (p: Parameters<typeof PageHead>[0]) => <PageHead kicker={t('sp2.map.kicker')} {...p} /> }

function Density({ L }: { L: MonNode[] }) {
  const [ref, W0] = useWidth<HTMLDivElement>(360)
  const W = Math.min(1500, Math.max(360, W0)), k = (W - 40) / (B.lo1 - B.lo0) / 1.38, H = Math.round((B.la1 - B.la0) * k + 30)
  const px = (lng: number) => (lng - B.lo0) * k * 1.38 + 20, py = (lat: number) => (B.la1 - lat) * k + 14
  const grid = useMemo(() => { const m = new Map<string, number>(); for (const n of L) { const key = `${Math.floor((n.lat! - B.la0) / 0.25)}|${Math.floor((n.lng! - B.lo0) / 0.35)}`; m.set(key, (m.get(key) ?? 0) + (n.g?.packets || n.n24)) } return m }, [L])
  const mx = Math.max(1, ...grid.values())
  return <div ref={ref} className="sp-map"><svg width={W} height={H} role="img" aria-label={t('sp2.map.v_density')}><polygon points={OUT.map(([la, lo]) => `${px(lo).toFixed(1)},${py(la).toFixed(1)}`).join(' ')} className="sp-map__land" />
    {[...grid.entries()].map(([key, v]) => { const [i, j] = key.split('|').map(Number); return <rect key={key} x={px(B.lo0 + j * 0.35)} y={py(B.la0 + (i + 1) * 0.25)} width={0.35 * k * 1.38} height={0.25 * k} rx={4} fill="var(--accent-primary)" opacity={0.15 + 0.8 * Math.sqrt(v / mx)}><title>{num(v)}</title></rect> })}</svg></div>
}

export default function SpMap(p: PageProps) {
  useLang()
  const net = useNetCtx(), { net: mon } = useNetwork()
  const quiet = useMemo(() => (net.live ? undefined : new Set(net.gateways.filter((g) => g.silent).map((g) => g.id))), [net.live, net.gateways])
  const metro = useMemo(() => ({ line: (id: string) => lineColor(id === 'direct' ? DIRECT : id), quiet }), [quiet])
  const L = useMemo(() => (mon?.nodes ?? []).filter((n) => n.lat != null && n.lng != null), [mon]), gw = L.filter((n) => n.g && n.g.health !== 'gone').sort((a, b) => b.g!.packets - a.g!.packets)
  const linesOf = (n: MonNode) => [...n.g!.bridges, ...(n.g!.direct || !n.g!.bridges.length ? [DIRECT] : [])]
  const go = (id: string) => navigate(`/map?node=${encodeURIComponent(id)}`, { replace: true })
  return (
    <div className="sp-page">
      <MapScreen {...p} ui={ui} metro={metro} after={<><TimeSlot />
        <SpPanel title={t('spm.title')} sub={t('spm.sub')} hint={t('spm.h')}>
          {!mon ? <Empty>{t('sp.time.loading')}</Empty> : <VizSwitch id="sp-map2" defaultView="lines" views={[
            { id: 'lines', label: t('spm.v_lines'), render: () => <div className="spm">{net.bridges.map((b) => { const G = gw.filter((n) => linesOf(n).includes(b.key)); return !G.length ? null : (
              <div key={b.key} className="spm-l" style={{ ['--c' as any]: lineColor(b.key) }}><BridgeChip id={b.key} name={b.direct ? t('sp.direct') : b.name} /><div>{G.slice(0, 10).map((n) => <button key={n.id} type="button" className="spm-s" onClick={() => go(n.id)} title={num(n.g!.packets)}><i className={`mo-b--${healthTone[n.g!.health]}`} />{n.name}</button>)}{G.length > 10 && <span className="sp-dim">{t('sp.more_n', { n: G.length - 10 })}</span>}</div></div>) })}</div> },
            { id: 'density', label: t('sp2.map.v_density'), render: () => <Density L={L} /> },
            { id: 'table', label: t('sp.viz.table'), render: () => (
              <div className="sp-scroll sp-scroll--tall"><table className="sp-table"><thead><tr><th>{t('sp.gw.gateway')}</th><th>{t('sp.gw.paths')}<HelpQ text={t('h.map.paths')} /></th><th className="r">{t('sp.time.ears')}<HelpQ text={t('h.map.ears')} /></th><th>{t('sp.gw.heard')}<HelpQ text={t('h.map.seen')} /></th></tr></thead>
                <tbody>{gw.map((n) => <tr key={n.id} className="sp-go" onClick={() => go(n.id)}><td><EntityChip kind="gateway" id={n.id} name={n.name} noLink /></td><td>{linesOf(n).map((l) => <i key={l} className="sp-pdot" style={{ background: lineColor(l) }} />)}</td><td className="r">{num(n.g!.packets)}</td><td>{ago(n.last)}</td></tr>)}</tbody></table></div>) },
          ]} />}
        </SpPanel></>} />
    </div>)
}

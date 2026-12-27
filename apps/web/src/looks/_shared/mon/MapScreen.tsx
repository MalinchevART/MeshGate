/* „Карта“ — стена за наблюдение: гейтовете по GPS позицията им върху лека географска карта, цветът е състоянието, числото е
 * колко възела стоят зад гейта, мига само паднал наш обект. Клик на гейт разтваря възлите му, оцветени по сигнала.
 * Плочките идват през MeshGate (/v1/monitoring/tiles) и се пазят; без интернет остава контурът на държавите. */
import { useScope } from '../../../core/scope'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { createPortal } from 'react-dom'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { behind, blinks, bridgeTone, cluster, counts, healthTone, isGone, problems, snrTone, snrVar, wallGateways, watched, worst } from '../../../core/mon'
import type { MonNet, MonNode, Problem, WallTone, WallView } from '../../../core/mon'
import { can } from '../../../core/perms'
import { getPrefs, setPref, usePrefs } from '../../../core/prefs'
import { Link, useRoute } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { HelpQ } from '../help'
import { PathLine, SnrBar, SnrLegend, Star, Who, behindTxt, db, dur, pk24, useNetwork } from './common'
import type { MonUi } from './common'
import Schema from './Schema'

const BG: L.LatLngBoundsExpression = [[41.2, 22.3], [44.25, 28.65]]
const TILES = '/api/v1/monitoring/tiles'
const BASES = ['dark', 'street', 'topo', 'satellite'] as const
type Base = (typeof BASES)[number]
const ATTR: Record<Base, string> = { dark: '© Esri, HERE, Garmin, © OpenStreetMap contributors', street: '© Esri, HERE, Garmin, © OpenStreetMap contributors', topo: '© Esri, HERE, Garmin, USGS, NGA', satellite: '© Esri, Maxar, Earthstar Geographics' }
const CELL = 50, FAN = 14
const toneVar: Record<WallTone, string> = { ok: 'var(--status-success)', warn: 'var(--mo-orange)', bad: 'var(--status-danger)', off: 'var(--text-muted)' }
const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!)

type Land = { n: string; p: [number, number][][] }
let borders: Promise<Land[]> | null = null
const loadBorders = (): Promise<Land[]> => (borders ??= fetch('/geo/borders.json').then((r) => r.json() as Promise<Land[]>).catch(() => { borders = null; return [] }))

interface Ray { x1: number; y1: number; x2: number; y2: number; color: string; w: number; kind: 'core' | 'node' | 'fan'; dash?: boolean; title?: string }

/** Характерът на Метро: гейтовете са спирки (пръстен), bridge-ът долу носи цвета на линията си, тихите в избрания час са бледи. */
export interface MapMetro { line: (bridge: string) => string; quiet?: ReadonlySet<string> }

function Wall({ net, by, view, sel, pick, base, layers, fit, wide, metro }: { metro?: MapMetro; net: MonNet; by: Map<string, MonNode>; view: WallView; sel: string | null; pick: (id: string | null) => void; base: Base; layers: { nodes: boolean; lines: boolean }; fit: number; wide: boolean }) {
  const box = useRef<HTMLDivElement | null>(null)
  const map = useRef<L.Map | null>(null)
  const marks = useRef<L.LayerGroup | null>(null), dots = useRef<L.LayerGroup | null>(null), tile = useRef<L.TileLayer | null>(null)
  const [rays, setRays] = useState<Ray[]>([])
  const [size, setSize] = useState({ w: 0, h: 0, x: 0, y: 0 })
  const [pane, setPane] = useState<HTMLElement | null>(null)
  const [moving, setMoving] = useState(false)
  const pickRef = useRef(pick); pickRef.current = pick

  const draw = useCallback(() => {
    const m = map.current
    if (!m || !marks.current || !dots.current) return
    const S = m.getSize(), core = { x: S.x / 2, y: S.y - 30 }
    const off = L.DomUtil.getPosition(m.getPanes().mapPane); setSize({ w: S.x, h: S.y, x: -off.x, y: -off.y })
    marks.current.clearLayers(); dots.current.clearLayers()
    const gws = wallGateways(net.nodes, view).filter((n) => n.lat != null && n.lng != null).map((n) => { const p = m.latLngToContainerPoint([n.lat!, n.lng!]); return { n, x: p.x, y: p.y } })
    const chosen = sel ? by.get(sel) : undefined
    const out: Ray[] = []
    const inView = (p: { x: number; y: number }) => p.x > -80 && p.y > -80 && p.x < S.x + 80 && p.y < S.y + 80
    // избраният гейт никога не е в купчина
    const groups = [...cluster(gws.filter((g) => g.n.id !== sel), m.getZoom() >= 12 ? 6 : CELL), ...gws.filter((g) => g.n.id === sel).map((g) => [g])]
    for (const c of groups) {
      const x = c.reduce((a, g) => a + g.x, 0) / c.length, y = c.reduce((a, g) => a + g.y, 0) / c.length
      if (!inView({ x, y })) continue
      const at = m.containerPointToLatLng([x, y]), tones = c.map((g) => healthTone[g.n.g!.health])
      const pk = c.reduce((a, g) => a + g.n.g!.packets, 0), tone = worst(tones)
      const color = toneVar[c.length === 1 ? tones[0] : tones.includes('ok') ? 'ok' : tone]
      if (layers.lines) out.push({ x1: x, y1: y, x2: core.x, y2: core.y, color, w: Math.min(6, 1 + Math.sqrt(pk) / 9), kind: 'core', dash: !tones.includes('ok') })
      if (c.length === 1) {
        const n = c[0].n, on = n.id === sel
        const ic = L.divIcon({ className: '', iconSize: [36, 36], html: `<div class="mo-m mo-m--${tones[0]}${on ? ' on' : ''}${blinks(n) ? ' blink' : ''}${n.approx ? ' approx' : ''}${metro?.quiet?.has(n.id) ? ' quiet' : ''}">${n.g!.behind}</div>${on || m.getZoom() >= 10 ? `<span class="mo-m__l">${esc(n.name)}</span>` : ''}` })
        L.marker(at, { icon: ic, keyboard: true, title: `${t('mo.gateway')} ${n.name} · ${t(`mo.h.${n.g!.health}`)} · ${behindTxt(n.g!)}`, zIndexOffset: on ? 1000 : watched(n) ? 500 : 0 }).on('click', () => pickRef.current(on ? null : n.id)).addTo(marks.current)
      } else {
        const k = (z: WallTone) => (tones.filter((q) => q === z).length / tones.length) * 360
        const a = k('ok'), b = a + k('warn')
        const ic = L.divIcon({ className: '', iconSize: [48, 48], html: `<div class="mo-c${c.some((g) => blinks(g.n)) ? ' blink' : ''}" style="background:conic-gradient(${toneVar.ok} 0 ${a}deg, ${toneVar.warn} ${a}deg ${b}deg, ${toneVar.bad} ${b}deg 360deg)"><b>${c.length}</b></div>` })
        const bounds = L.latLngBounds(c.map((g) => [g.n.lat!, g.n.lng!] as [number, number]))
        L.marker(at, { icon: ic, title: t('mo.map.pile', { n: c.length, a: tones.filter((q) => q === 'ok').length, b: tones.filter((q) => q === 'bad').length }) }).on('click', () => m.fitBounds(bounds.pad(0.3), { maxZoom: Math.min(14, m.getZoom() + 4) })).addTo(marks.current)
      }
    }
    if (layers.nodes) for (const n of net.nodes) {
      if (n.g || n.lat == null || n.lng == null || isGone(n, Date.parse(net.ts))) continue
      if (view === 'bad' || (view === 'mine' && !watched(n))) continue
      const css = getComputedStyle(document.documentElement), col = css.getPropertyValue(n.state === 'online' ? '--status-success' : n.state === 'idle' ? '--mo-orange' : '--text-muted').trim()
      L.circleMarker([n.lat, n.lng], { radius: n.id === sel ? 9 : 5, weight: n.id === sel ? 3 : 1.5, color: '#07131f', fillColor: col, fillOpacity: n.approx ? 0.45 : 0.95, pane: 'dots' })
        .bindTooltip(`${esc(n.name)} · ${esc(t(`mo.st.${n.state}`))}${n.approx ? ` · ${esc(t('mo.map.approx'))}` : ''}`).on('click', () => pickRef.current(n.id === sel ? null : n.id)).addTo(dots.current!)
    }
    if (chosen && chosen.lat != null && chosen.lng != null) {
      const c = m.latLngToContainerPoint([chosen.lat, chosen.lng])
      const L2 = chosen.g ? behind(chosen.id, net.nodes) : (chosen.via ?? []).map((v) => ({ n: by.get(v.gw)!, v })).filter((x) => x.n)
      const lost = L2.filter((x) => x.n.lat == null)
      for (const { n, v } of L2) if (n.lat != null) { const p = m.latLngToContainerPoint([n.lat!, n.lng!]); out.push({ x1: c.x, y1: c.y, x2: p.x, y2: p.y, color: snrVar(snrTone(v.snr)), w: 3, kind: 'node', dash: v.snr == null, title: `${n.name} · ${db(v.snr)}` }) }
      // без позиция: подредени в кръг около гейта, за да се виждат и те
      lost.slice(0, FAN).forEach(({ n, v }, i) => { const a = (i / Math.min(FAN, lost.length)) * 2 * Math.PI - Math.PI / 2, r = 62 + (i % 2) * 18; out.push({ x1: c.x, y1: c.y, x2: c.x + Math.cos(a) * r, y2: c.y + Math.sin(a) * r, color: snrVar(snrTone(v.snr)), w: 2, kind: 'fan', dash: v.snr == null, title: n.name }) })
    }
    setRays(out)
  }, [net, by, view, sel, layers.nodes, layers.lines, metro])
  const drawRef = useRef(draw); drawRef.current = draw

  useEffect(() => {
    const m = map.current = L.map(box.current!, { zoomControl: false, minZoom: 5, maxZoom: 18, zoomSnap: 0.5, wheelPxPerZoomLevel: 90, attributionControl: true }).fitBounds(BG)
    m.attributionControl.setPrefix(false)
    L.control.zoom({ position: 'topright', zoomInTitle: t('mo.map.in'), zoomOutTitle: t('mo.map.out') }).addTo(m)
    m.createPane('land').style.zIndex = '150'; m.createPane('edge').style.zIndex = '350'; m.createPane('dots').style.zIndex = '450'
    const rp = m.createPane('rays'); rp.style.zIndex = '440'; setPane(rp)   // линиите са под знаците, затова живеят в самата карта
    ;(m.getPane('land')!).style.pointerEvents = 'none'; (m.getPane('edge')!).style.pointerEvents = 'none'
    void loadBorders().then((list) => {
      if (map.current !== m) return
      for (const c of list) {
        const ll = c.p.map((r) => r.map(([x, y]) => [y, x] as [number, number]))
        L.polygon(ll, { pane: 'land', stroke: true, weight: 1, interactive: false, className: 'mo-land' }).addTo(m)
        if (c.n === 'Bulgaria') L.polygon(ll, { pane: 'edge', fill: false, interactive: false, className: 'mo-edge' }).addTo(m)
      }
    })
    marks.current = L.layerGroup().addTo(m); dots.current = L.layerGroup().addTo(m)
    const go = () => { setMoving(false); drawRef.current() }
    m.on('movestart zoomstart', () => setMoving(true)); m.on('moveend zoomend resize', go)
    m.on('click', () => pickRef.current(null))
    const ro = new ResizeObserver(() => m.invalidateSize({ animate: false })); ro.observe(box.current!)
    drawRef.current()
    return () => { ro.disconnect(); map.current = null; m.remove() }
  }, [])
  useEffect(() => { draw() }, [draw])
  useEffect(() => {
    const m = map.current; if (!m) return
    tile.current?.remove()
    tile.current = L.tileLayer(`${TILES}/${base === 'dark' ? 'street' : base}/{z}/{x}/{y}`, { maxZoom: 18, attribution: ATTR[base], className: base === 'dark' ? 'mo-tiles--dark' : '' }).addTo(m)
  }, [base])
  useEffect(() => { if (fit) map.current?.flyToBounds(BG, { duration: 0.6 }) }, [fit])
  // избор отвън (списъка с проблемите, връзка от профил) → картата отива при обекта
  useEffect(() => {
    const m = map.current, n = sel ? by.get(sel) : undefined
    if (!m || !n || n.lat == null) return
    const p = m.latLngToContainerPoint([n.lat, n.lng!]), S = m.getSize()
    if (p.x < 60 || p.y < 60 || p.x > S.x - 60 || p.y > S.y - 90 || m.getZoom() < 8) m.flyTo([n.lat, n.lng!], Math.max(9, m.getZoom()), { duration: 0.6 })
  }, [sel, by.size > 0])
  const c = counts(net), tone = net.bridges.some((b) => b.enabled && b.health === 'down') ? 'warn' : 'ok'
  return (
    <div className={`mo-map${wide ? ' mo-map--wide' : ''}${metro ? ' mo-map--metro' : ''}`}>
      <div ref={box} className="mo-map__in" role="application" aria-label={t('mo.map.aria', { a: c.up, b: c.warn, c: c.down })} />
      {pane && createPortal(<svg className={`mo-rays${moving ? ' off' : ''}`} width={size.w} height={size.h} style={{ transform: `translate(${size.x}px, ${size.y}px)` }} aria-hidden>
        {rays.map((r, i) => <g key={i}><line x1={r.x1} y1={r.y1} x2={r.x2} y2={r.y2} style={{ stroke: r.color }} strokeWidth={r.w} className={`mo-ray mo-ray--${r.kind}${r.dash ? ' dash' : ''}`} />{r.kind === 'fan' && <circle cx={r.x2} cy={r.y2} r={6} style={{ fill: r.color }}><title>{r.title}</title></circle>}</g>)}
      </svg>, pane)}
      <div className={`mo-core mo-core--${tone}`}><b>MeshGate</b><span>UP</span>{net.bridges.filter((b) => b.enabled).map((b) => <Link key={b.id} to={`/bridges/${b.id}`} className={`mo-core__b mo-core__b--${bridgeTone[b.health]}`} style={metro ? { borderLeftColor: metro.line(b.id) } : undefined} title={`${t('mo.bridge')} ${b.name} · ${t(`mo.b.${b.health}`)}`}>{b.name}</Link>)}</div>
    </div>)
}

function Info({ n, net, by, me, refresh }: { n: MonNode; net: MonNet; by: Map<string, MonNode>; me: PageProps['me']; refresh: () => Promise<void> }) {
  const g = n.g, L2 = g ? behind(n.id, net.nodes) : []
  const [all, setAll] = useState(false)
  return (
    <div className="mo-info" aria-live="polite">
      <h3><Who n={n} id={n.id} /> <Star n={n} can={can(me.perms, 'nodes', 'operate')} onDone={refresh} /></h3>
      <p><b className={`mo-t--${g ? healthTone[g.health] : n.state === 'online' ? 'ok' : n.state === 'idle' ? 'warn' : 'off'}`}>{t(g ? `mo.h.${g.health}` : `mo.st.${n.state}`)}</b> · {t('mo.heard', { t: dur(n.last) })}
        {g && <> · {behindTxt(g)}{g.only > 0 && <> · <b>{t('mo.only', { n: g.only })}</b></>} · {pk24(g.packets)}</>}</p>
      {g && g.health === 'deaf' && <p>{t('mo.deaf_t', { a: g.recent, b: g.usual })}</p>}
      <p className="mo-dim">{[n.hw, n.role, n.batt != null ? (n.batt > 100 ? t('mo.say.power') : t('mo.say.batt', { n: Math.round(n.batt) })) : null, n.ch ? `#${n.ch}` : null].filter(Boolean).join(' · ')}</p>
      <p className="mo-dim">{n.lat == null ? t('mo.map.nopos') : `${n.lat.toFixed(4)}, ${n.lng!.toFixed(4)}${n.approx ? ` · ${t('mo.map.approx')}` : ''}`}</p>
      {!g && (n.via ?? []).slice(0, 4).map((v) => <PathLine key={v.gw} node={n} via={v} net={net} by={by} />)}
      {g && <><h4>{t('mo.behind_h')} <SnrLegend /></h4>
        {!L2.length ? <p className="mo-dim">{t('mo.behind_0')}</p> : <ul className="mo-behind">{(all ? L2 : L2.slice(0, 12)).map(({ n: x, v }) => <li key={x.id}><Who n={x} id={x.id} gw={false} /><SnrBar v={v.snr} /><span className="mo-dim">{pk24(v.n)}</span></li>)}</ul>}
        {L2.length > 12 && <button type="button" className="ui-btn ui-btn--sm" onClick={() => setAll(!all)}>{t(all ? 'mo.less' : 'mo.more', { n: L2.length - 12 })}</button>}</>}
      <div className="mo-btns"><Link to={`/${g ? 'gateways' : 'nodes'}/${encodeURIComponent(n.id)}`} className="ui-btn ui-btn--go">{t(g ? 'mo.gw_profile' : 'mo.profile')} →</Link><Link to={g ? `/packets?node=${encodeURIComponent(n.id)}` : `/packets?from=${encodeURIComponent(n.id)}`} className="ui-btn">{t('nav.packets')} →</Link></div>
    </div>)
}

function ProblemRow({ p, on, pick, pos }: { p: Problem; on: boolean; pick: () => void; pos: boolean }) {
  const text = p.kind === 'bridge' ? (p.error ? t('mo.p.bridge_e', { e: p.error }) : t('mo.p.bridge')) : p.kind === 'gw_deaf' ? t('mo.deaf_t', { a: p.g!.recent, b: p.g!.usual }) : p.only ? t('mo.p.lost', { n: p.behind, k: p.only }) : p.behind ? t('mo.p.behind', { n: p.behind }) : ''
  const body = <><b className={`mo-t--${p.tone}`}>{t(`mo.p.k_${p.kind}`)}</b><strong>{p.kind === 'bridge' ? `${t('mo.bridge')} ${p.name}` : `${t('mo.gateway')} ${p.name}`}</strong><span>{p.since ? t('mo.since', { t: dur(p.since) }) : ''}</span><span>{text}</span>{!pos && p.kind !== 'bridge' && <em>{t('mo.map.nopos')}</em>}</>
  return p.kind === 'bridge' ? <Link to={`/bridges/${p.id}`} className="mo-prob">{body}</Link> : <button type="button" className={`mo-prob${on ? ' on' : ''}`} aria-pressed={on} onClick={pick}>{body}</button>
}

export default function MapScreen({ me, ui, metro, after }: PageProps & { ui: MonUi; metro?: MapMetro; after?: ReactNode }) {
  useLang()
  const { Panel, Head } = ui
  const { net, by, error, refresh } = useNetwork()
  const nq = useRoute().query.get('node')?.toLowerCase() ?? null
  const [sel, setSel] = useState<string | null>(nq)
  useEffect(() => { if (nq) setSel(nq) }, [nq])
  const { viz } = usePrefs()
  const save = (k: string, v: string) => void setPref({ viz: { ...getPrefs().viz, [k]: v } })
  const base = (BASES as readonly string[]).includes(viz?.['mo-base']) ? (viz['mo-base'] as Base) : 'dark'
  const mode = viz?.['mo-map'] === 'schema' ? 'schema' : 'map'
  const scope = useScope(), [view, setView] = useState<WallView>(scope === 'net' ? 'mine' : 'all')
  useEffect(() => { setView(scope === 'net' ? 'mine' : 'all') }, [scope])
  const [layers, setLayers] = useState({ nodes: true, lines: true })
  const [fit, setFit] = useState(0), [wide, setWide] = useState(false)
  const probs = useMemo(() => (net ? problems(net) : []), [net])
  const ours = probs.filter((p) => p.ours), theirs = probs.filter((p) => !p.ours)
  const c = net ? counts(net) : { up: 0, warn: 0, down: 0 }
  const live = useMemo(() => (net ? net.nodes.filter((n) => !isGone(n, Date.parse(net.ts))) : []), [net])
  const noPos = live.filter((n) => n.g && n.lat == null)
  const n = sel ? by.get(sel) : undefined
  const pick = useCallback((id: string | null) => setSel(id), [])
  useEffect(() => { if (!wide) return; const k = (e: KeyboardEvent) => { if (e.key === 'Escape') setWide(false) }; document.addEventListener('keydown', k); return () => document.removeEventListener('keydown', k) }, [wide])
  return (
    <>
      <Head title={t('nav.map')} sub={t('mo.map.sub')} />
      {error && !net ? <Panel title={t('nav.map')}><p className="mo-err">{String(error.message ?? error)}</p></Panel> : !net ? <Panel title={t('nav.map')}><p className="mo-dim">{t('ui.loading')}</p></Panel> : <>
        <div className={wide ? 'mo-full' : undefined}>
          <div className="mo-bar">
            <span className="mo-cnt mo-t--ok">{t('mo.n_up', { n: c.up })}</span><span className="mo-cnt mo-t--warn">{t('mo.n_warn', { n: c.warn })}</span><span className="mo-cnt mo-t--bad">{t('mo.n_down', { n: c.down })}</span><HelpQ text={t('mo.n_h')} />
            <div className="ui-tabs" role="group">{(['all', 'mine', 'bad'] as const).map((k) => <button key={k} type="button" className={view === k ? 'on' : ''} aria-pressed={view === k} onClick={() => setView(k)}>{t(`mo.map.v_${k}`)}</button>)}</div>
            <div className="ui-tabs" role="group">{(['map', 'schema'] as const).map((k) => <button key={k} type="button" className={mode === k ? 'on' : ''} aria-pressed={mode === k} onClick={() => save('mo-map', k)}>{t(`mo.map.m_${k}`)}</button>)}</div>
            {mode === 'map' && <><label className="mo-chk"><input type="checkbox" checked={layers.nodes} onChange={() => setLayers({ ...layers, nodes: !layers.nodes })} />{t('mo.map.l_nodes')}</label>
              <label className="mo-chk"><input type="checkbox" checked={layers.lines} onChange={() => setLayers({ ...layers, lines: !layers.lines })} />{t('mo.map.l_lines')}</label>
              <select value={base} onChange={(e) => save('mo-base', e.target.value)} aria-label={t('mo.map.base')}>{BASES.map((b) => <option key={b} value={b}>{t(`mo.map.b_${b}`)}</option>)}</select>
              <button type="button" className="ui-btn ui-btn--sm" onClick={() => setFit(fit + 1)}>{t('mo.map.fit')}</button>
              <button type="button" className="ui-btn ui-btn--sm" onClick={() => setWide(!wide)}>{t(wide ? 'mo.map.unwide' : 'mo.map.wide')}</button></>}
          </div>
          {view === 'mine' && !live.some(watched) && <p className="mo-note">{t('mo.map.mine_0')}</p>}
          <div className={`mo-split${n ? ' open' : ''}`}>
            {mode === 'map' ? <Wall net={net} by={by} view={view} sel={sel} pick={pick} base={base} layers={layers} fit={fit} wide={wide} metro={metro} /> : <Schema net={net} by={by} view={view} sel={sel} pick={pick} />}
            {n && <Panel title={t(n.g ? 'mo.gateway' : 'mo.node')} actions={<button type="button" className="ui-btn ui-btn--sm" aria-label={t('mo.close')} onClick={() => setSel(null)}>✕</button>}><Info key={n.id} n={n} net={net} by={by} me={me} refresh={refresh} /></Panel>}
          </div>
          <p className="mo-leg"><span><i className="mo-m mo-m--ok mo-m--s" />{t('mo.map.leg_ok')}</span><span><i className="mo-m mo-m--warn mo-m--s" />{t('mo.map.leg_warn')}</span><span><i className="mo-m mo-m--bad mo-m--s" />{t('mo.map.leg_bad')}</span><span>{t('mo.map.leg_n')}</span></p>
        </div>
        {after}
        <Panel title={t('mo.p.title', { n: ours.length })} sub={t('mo.p.sub')} hint={t('mo.p.h')} id="problems">
          {!ours.length ? <p className="mo-ok">✓ {t(net.watched ? 'mo.p.none' : 'mo.p.none0')}</p> : ours.map((p) => <ProblemRow key={p.kind + p.id} p={p} on={sel === p.id} pick={() => setSel(p.id)} pos={by.get(p.id)?.lat != null} />)}
          {theirs.length > 0 && <details className="mo-fold"><summary>{t('mo.p.others', { n: theirs.length })}</summary>{theirs.slice(0, 80).map((p) => <ProblemRow key={p.kind + p.id} p={p} on={sel === p.id} pick={() => setSel(p.id)} pos={by.get(p.id)?.lat != null} />)}</details>}
          {noPos.length > 0 && <details className="mo-fold"><summary>{t('mo.map.nopos_n', { n: noPos.length, m: live.filter((x) => x.g).length })}</summary><p className="mo-dim">{t('mo.map.nopos_t')}</p><div className="mo-chips">{noPos.sort((a, b) => b.g!.packets - a.g!.packets).map((x) => <button key={x.id} type="button" className="mo-chip" onClick={() => { setSel(x.id); save('mo-map', 'schema') }}><Who n={x} id={x.id} link={false} /></button>)}</div></details>}
        </Panel>
      </>}
    </>)
}

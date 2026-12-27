/* „Пулс на мрежата“ — времева линия, която е ГЛАВНИЯТ филтър на облика (четка + карфици).
 * Две състояния: ЛЕНТА (48 px — скорост + четка, на всяка страница) и ПЪЛЕН (скорост /мин, дял спряно спрямо нормата, карфици).
 * Скорост, не натрупване: червено само когато делът спряно или скоростта излизат над нормата на прозореца. */
import { ptIn } from '../../core/zoom'
import { useEffect, useMemo, useRef, useState } from 'react'
import { motionBus } from '../../core/motion/bus'
import { liveNow } from '../../core/motion/ticker'
import { Tip } from '../../components/kit'
import { t, useLang } from '../../i18n'
import { navigate } from '../../core/router'
import { nocSetFocus, nocSetPulse, nocSetRange, nocSetWin, RANGES, span, useNoc } from './store'
import type { PulseMode } from './store'
import { usePins, usePulse, useNorm, sum, sliceIdx } from './data'
import type { Pin } from './data'
import { clock, dayClock, num, short, timeTicks, useSize } from './viz'

const sevVar = { danger: 'var(--status-danger)', warning: 'var(--status-warning)', info: 'var(--status-info)' } as const
const pinGlyph = { anomaly: '▲', config: '◆', event: '●' } as const
const rangeLabel = (r: number) => (r < 3600e3 ? `${r / 60e3} ${t('noc.min')}` : `${r / 3600e3} ${t('noc.h')}`)

export function RangeSwitch() {
  const { range } = useNoc()
  return (
    <div className="noc-seg" role="group" aria-label={t('noc.pulse.range')}>
      {RANGES.map((r) => <button key={r} type="button" className={r === range ? 'on' : ''} aria-pressed={r === range} onClick={() => nocSetRange(r)}>{rangeLabel(r)}</button>)}
    </div>
  )
}

export default function Pulse({ kind, big }: { kind: 'dash' | 'page'; big?: boolean }) {
  useLang()
  const s = useNoc()
  const mode: PulseMode = kind === 'dash' ? s.dashPulse : s.pagePulse
  const strip = mode === 'strip'
  const p = usePulse()
  const nm = useNorm(p)
  const pins = usePins()
  const [ref, size] = useSize<HTMLDivElement>(100)   // минимумът 300 надуваше графиката на ленти под 1500 px и тя влизаше под бутоните 15 мин…48 ч
  const [hover, setHover] = useState<number | null>(null)
  const [drag, setDrag] = useState<{ a: number; b: number } | null>(null)
  // Е1ж: спрените падат като червени капки под линията „сега“ (истинските събития от мостовете; и при ⟲ повторение)
  const [drops, setDrops] = useState<{ id: number; dx: number; big: boolean }[]>([])
  useEffect(() => {
    let id = 0
    const tms = new Set<ReturnType<typeof setTimeout>>()
    const off = motionBus.subscribe((e) => {
      if (e.k !== 'block' || !liveNow()) return
      const d = { id: ++id, dx: Math.round((Math.random() - 0.5) * 10), big: e.n > 5 }
      setDrops((l) => [...l.slice(-7), d])
      const tm = setTimeout(() => { tms.delete(tm); setDrops((l) => l.filter((q) => q.id !== d.id)) }, 1500)
      tms.add(tm)
    })
    return () => { off(); tms.forEach(clearTimeout) }
  }, [])
  const dragRef = useRef<{ a: number } | null>(null)
  const G = strip ? 0 : 168
  const W = Math.max(100, size.w - G - 4)
  const hA = strip ? 30 : big ? 200 : 64, hB = strip ? 0 : big ? 130 : 60, hP = strip ? 0 : big ? 40 : 30, hAx = strip ? 0 : 22
  const H = hA + hB + hP
  const x = (tm: number) => ((tm - p.t0) / (p.t1 - p.t0)) * W
  const tAt = (px: number) => p.t0 + (Math.min(Math.max(px, 0), W) / W) * (p.t1 - p.t0)
  const mA = Math.max(1, ...nm.rate) * 1.05
  const ticks = timeTicks(p.t0, p.t1, W, 96)
  const win = s.win
  const bw = W / p.n

  const area = (v: number[], h: number, m: number) => {
    if (!v.length) return ''
    let d = `M0,${h}`
    v.forEach((val, i) => { const y = h - (val / m) * (h - 2); d += `L${(i * bw).toFixed(1)},${y.toFixed(1)}L${((i + 1) * bw).toFixed(1)},${y.toFixed(1)}` })
    return `${d}L${W},${h}Z`
  }
  const shareLine = useMemo(() => {
    let d = ''
    nm.share.forEach((v, i) => { if (v == null) return; const y = hB - 3 - (v / 100) * (hB - 6); d += `${d && nm.share[i - 1] != null ? 'L' : 'M'}${((i + 0.5) * bw).toFixed(1)},${y.toFixed(1)}` })
    return d
  }, [nm.share, bw, hB])
  const inPins = useMemo(() => pins.filter((q) => q.t >= p.t0 && q.t <= p.t1), [pins, p.t0, p.t1])
  const placed = useMemo(() => {
    // промените в една и съща минута лягаха една върху друга и се щракаше само най-горната → над две стават една карфица с брой
    const col = new Map<string, Pin[]>()
    for (const q of inPins) { const k = `${q.kind}|${Math.round(x(q.t) / 24)}`; const g = col.get(k); if (g) g.push(q); else col.set(k, [q]) }
    const rows = new Map<number, number>()
    return [...col.values()].map((g) => { const left = x(g[0].t); const c = Math.round(left / 24); const row = rows.get(c) ?? 0; rows.set(c, row + 1); return { q: g[0], g, row, left } })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [inPins, W, p.t0, p.t1])

  const px = (e: React.PointerEvent) => ptIn(e.currentTarget as HTMLElement, e).x
  const down = (e: React.PointerEvent) => { (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId); dragRef.current = { a: px(e) }; setDrag({ a: px(e), b: px(e) }) }
  const move = (e: React.PointerEvent) => {
    const v = px(e)
    setHover(Math.min(p.n - 1, Math.max(0, Math.floor((v / W) * p.n))))
    if (dragRef.current) setDrag({ a: dragRef.current.a, b: v })
  }
  const up = (e: React.PointerEvent) => {
    const d = dragRef.current; dragRef.current = null; setDrag(null)
    if (!d) return
    const a = d.a, b = px(e)
    if (Math.abs(a - b) < 6) { if (win) nocSetWin(null); return }
    nocSetWin({ from: tAt(Math.min(a, b)), to: tAt(Math.max(a, b)) })
  }
  const pickPin = (g: Pin[]) => {
    const pad = Math.max(p.step * 2, 2 * 60e3)
    nocSetWin({ from: g[0].t - pad, to: Math.max(...g.map((q) => Math.max(q.t2 ?? q.t, q.t + p.step))) + pad })
    if (g.length === 1 && g[0].focus) nocSetFocus(g[0].focus)
  }

  const cur = span(s)
  const [ia, ib] = sliceIdx(p, cur)
  const hv = hover
  const hvT = hv != null ? p.t0 + hv * p.step : null
  const winMin = Math.max(1, ((ib - ia) * p.step) / 60e3)
  const rateNow = sum(p.recv, ia, ib) / winMin
  const shareNow = sum(p.recv, ia, ib) ? (sum(p.blk, ia, ib) / sum(p.recv, ia, ib)) * 100 : null
  const dev = shareNow != null ? shareNow - nm.med : 0
  const hot = shareNow != null && shareNow > nm.hi
  const toggle = () => nocSetPulse(kind, strip ? 'full' : 'strip')
  const readRate = hv != null ? nm.rate[hv] : rateNow
  const readShare = hv != null ? nm.share[hv] : shareNow
  const dimH = H

  const plot = (
    <div className="noc-pulse__plot" style={{ width: W }} onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerLeave={() => { if (!dragRef.current) setHover(null) }}>
      <svg width={W} height={H + hAx} className="noc-pulse__svg">
        {!strip && ticks.map((tk) => <line key={tk} x1={x(tk)} x2={x(tk)} y1={0} y2={H} className="noc-grid" />)}
        <path d={area(nm.rate, hA, mA)} className="noc-area noc-area--a" />
        {nm.rate.map((_v, i) => nm.surge[i] || nm.spike[i] ? <rect key={i} x={i * bw} y={0} width={Math.max(1, bw)} height={hA} className={nm.spike[i] ? 'noc-hot' : 'noc-surge'} /> : null)}
        {!strip && <>
          <g transform={`translate(0 ${hA})`}>
            <rect x={0} y={hB - 3 - (nm.hi / 100) * (hB - 6)} width={W} height={Math.max(2, ((nm.hi - nm.lo) / 100) * (hB - 6))} className="noc-norm" />
            <path d={shareLine} className="noc-shareline" />
            {nm.share.map((v, i) => v != null && nm.spike[i] ? <circle key={i} cx={(i + 0.5) * bw} cy={hB - 3 - (v / 100) * (hB - 6)} r={3.4} className="noc-hotdot" /> : null)}
          </g>
          <line x1={0} x2={W} y1={hA} y2={hA} className="noc-sep" /><line x1={0} x2={W} y1={hA + hB} y2={hA + hB} className="noc-sep" />
          {ticks.map((tk) => <text key={tk} x={x(tk)} y={H + 17} textAnchor="middle" className="noc-axis">{p.t1 - p.t0 > 26 * 3600e3 ? `${new Date(tk).getDate()}.${new Date(tk).getMonth() + 1} ${clock(tk)}` : clock(tk)}</text>)}
        </>}
        {win && <>
          <rect x={0} y={0} width={Math.max(0, x(win.from))} height={dimH} className="noc-dim-rect" />
          <rect x={x(win.to)} y={0} width={Math.max(0, W - x(win.to))} height={dimH} className="noc-dim-rect" />
          <rect x={x(win.from)} y={0} width={Math.max(1, x(win.to) - x(win.from))} height={dimH} className="noc-win" />
        </>}
        {drag && <rect x={Math.min(drag.a, drag.b)} y={0} width={Math.abs(drag.a - drag.b)} height={dimH} className="noc-win noc-win--drag" />}
        {hv != null && !drag && <line x1={(hv + 0.5) * bw} x2={(hv + 0.5) * bw} y1={0} y2={H} className="noc-cross" />}
        <line x1={x(s.now)} x2={x(s.now)} y1={0} y2={H} className="noc-now" />
      </svg>
      {!strip && (
        <div className="noc-pulse__pins" style={{ top: hA + hB, height: hP }}>
          {placed.map(({ q, g, row, left }) => (
            <Tip key={q.id} content={<><strong>{q.kind === 'anomaly' ? t('noc.pin.anomaly') : t('noc.pin.config')} · {q.label}{g.length > 1 && ` +${g.length - 1}`}</strong>{g.slice(1, 9).map((r) => <div key={r.id}>{clock(r.t)} · {r.label}</div>)}{g.length > 9 && <div>… +{g.length - 9}</div>}<div>{dayClock(q.t)}{q.t2 && q.t2 - q.t > 60e3 ? ` → ${clock(q.t2)}` : ''}</div>{q.sub && <div className="kit-tip__detail">{q.sub}</div>}</>}>
              <button type="button" className={`noc-pin noc-pin--${q.kind}`} style={{ left, top: 1 + (row % 2) * 13, color: sevVar[q.sev] }}
                onPointerDown={(e) => e.stopPropagation()} onClick={() => pickPin(g)} aria-label={g.length > 1 ? `${q.label} +${g.length - 1}` : q.label}>{pinGlyph[q.kind]}{g.length > 1 && <sup>{g.length}</sup>}</button>
            </Tip>
          ))}
        </div>
      )}
      {drops.length > 0 && s.now >= p.t0 && s.now <= p.t1 + p.step && (
        <div className="noc-drops" style={{ left: Math.min(W - 4, x(s.now)), top: strip ? 0 : hA - 4, height: strip ? 30 : hB + 8 }} aria-hidden="true">
          {drops.map((d) => <i key={d.id} className={d.big ? 'big' : ''} style={{ marginLeft: d.dx }} />)}
        </div>
      )}
      {hv != null && hvT != null && !drag && <div className="noc-pulse__read" style={{ left: Math.min(W - 230, Math.max(0, (hv + 0.5) * bw - 100)) }}>{dayClock(hvT)} · {num(readRate, 0)} {t('noc.per_min')} · <span className={nm.spike[hv] ? 'danger' : ''}>{readShare != null ? `${num(readShare, 0)}%` : '—'}</span></div>}
    </div>
  )

  const head = (
    <>
      <button type="button" className="noc-pulse__tgl" onClick={toggle} aria-expanded={!strip} aria-label={strip ? t('noc.pulse.expand') : t('noc.pulse.collapse')} title={strip ? t('noc.pulse.expand') : t('noc.pulse.collapse')}>{strip ? '▸' : '▾'}</button>
      <h2><Tip text={t('noc.pulse.hint')}><span tabIndex={0}>{t('noc.pulse.title')}</span></Tip></h2>
    </>
  )
  const stat = (
    <Tip text={t('noc.pulse.stat_hint')}>
      <span className={`noc-pulse__stat${hot ? ' hot' : ''}`} tabIndex={0}>
        <b>{short(rateNow)}</b><small>{t('noc.per_min')}</small>
        <span className="sep">·</span><b>{shareNow != null ? `${num(shareNow, 0)}%` : '—'}</b><small>{t('noc.pulse.stopped')}</small>
        <em>{hot ? `▲ +${num(dev, 0)} ${t('noc.pp')}` : t('noc.pulse.norm_ok')}</em>
      </span>
    </Tip>
  )
  const winChip = win ? <button type="button" className="noc-chip noc-chip--on" onClick={() => nocSetWin(null)} title={t('noc.pulse.clear')}>⏱ {clock(win.from)}–{clock(win.to)} <b>×</b></button> : null

  if (strip) {
    return (
      <section className="noc-pulse noc-pulse--strip" aria-label={t('noc.pulse.title')}>
        <div className="noc-pulse__srow">
          {head}
          {stat}
          <div className="noc-pulse__sbody" ref={ref}>{size.w > 0 && plot}</div>
          {winChip}
          <RangeSwitch />
        </div>
      </section>
    )
  }
  return (
    <section className={`noc-pulse noc-pulse--full${big ? ' noc-pulse--big' : ''}`} aria-label={t('noc.pulse.title')}>
      <header className="noc-pulse__head">
        {head}
        <span className="noc-pulse__sub">{t('noc.pulse.sub')}</span>
        <span className="noc-pulse__sp" />
        {winChip ?? <span className="noc-dim">{t('noc.pulse.drag')}</span>}
        <RangeSwitch />
      </header>
      <div className="noc-pulse__body" ref={ref}>
        {size.w > 0 && (
          <div className="noc-pulse__grid" style={{ ['--g' as any]: `${G}px` }}>
            <div className="noc-pulse__labels">
              <div style={{ height: hA }}><Tip text={t('noc.pulse.recv_hint')}><div tabIndex={0}><b>{t('noc.pulse.rate')}</b><span>{short(readRate)}<small> {t('noc.per_min')}</small></span></div></Tip></div>
              <div style={{ height: hB }}><Tip text={t('noc.pulse.blk_hint')}><div tabIndex={0}><b className={hv != null && nm.spike[hv] ? 'danger' : ''}>{t('noc.pulse.share')}</b><span>{readShare != null ? `${num(readShare, 0)}%` : '—'}<small> · {t('noc.pulse.norm')} {num(nm.med, 0)}%</small></span></div></Tip></div>
              <div style={{ height: hP }}><Tip text={t('noc.pulse.pins_hint')}><div tabIndex={0}><b>{t('noc.pulse.pins')}</b><span>{inPins.length}</span></div></Tip></div>
            </div>
            {plot}
          </div>
        )}
        {p.loading && <div className="noc-pulse__load">{t('noc.loading')}</div>}
        {!p.loading && sum(p.recv) === 0 && <div className="noc-pulse__load">{t('noc.pulse.empty')}</div>}
      </div>
      <footer className="noc-pulse__foot">
        {stat}
        <span><i className="noc-key noc-key--a" />{t('noc.pulse.key_rate')}</span><span><i className="noc-key noc-key--n" />{t('noc.pulse.key_norm')}</span><span><i className="noc-key noc-key--b" />{t('noc.pulse.key_over')}</span>
        <span className="pg">▲</span> {t('noc.pin.anomaly')} <span className="pg info">◆</span> {t('noc.pin.config')}
        {location.pathname !== '/monitor' && <button type="button" className="noc-link" onClick={() => navigate('/monitor')}>{t('noc.pulse.all_events')} →</button>}
      </footer>
    </section>
  )
}

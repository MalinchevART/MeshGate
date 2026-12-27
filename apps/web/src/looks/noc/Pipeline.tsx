/* „Конвейер, който изтънява“ (идея от swiss, в стила на NOC): входът е широк, всяка защита го стеснява с точно толкова,
 * колкото е спряла за 24 ч; под всяка стъпка — „Без нея: …“ и превключвател на режима с един клик. Така се вижда ЗАЩО мостът спира 70%. */
import { rectOf } from '../../core/zoom'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Glyph, Tip } from '../../components/kit'
import { FlowCanvas, polyPt, useFlow, vertexU } from '../../core/motion/flow'
import type { FlowPath } from '../../core/motion/flow'
import { motionBus } from '../../core/motion/bus'
import { t, useLang } from '../../i18n'
import { ModeSwitch } from './pages/Bridges'
import { guardName, guardWithout, isSpike, modeGlyph, modeOf } from './guards'
import type { GuardsData } from './guards'
import { num, pct, short } from './viz'

const LANES = 7

export default function Pipeline({ d, ok, onSet, sel, onSel, bridge }: { d: GuardsData; ok: boolean; onSet: (g: string, b: object) => void; sel?: string; onSel?: (g: string) => void; bridge?: string }) {
  const recv = Math.max(1, d.totals.h24.received)
  let left = recv
  const steps = d.guards.map((g) => {
    const m = modeOf(g)
    const cut = m === 'stop' ? Math.min(left, g.counters.h24.block) : 0
    const before = left
    left -= cut
    return { g, m, cut, before, after: left }
  })
  // Е1ж: конвейерът тече — частиците слизат през защитите и изтъняват; хванатите отскачат встрани в червено
  const lang = useLang()   // смяна на езика мени ширините на колоните → мери наново
  const host = useRef<HTMLDivElement | null>(null)
  const [geo, setGeo] = useState<{ w: number; h: number; rows: { x: number; y: number; w: number }[] } | null>(null)
  const sig = steps.map((q) => `${q.g.guard}:${q.m}:${Math.round(q.after)}`).join('|')
  useEffect(() => {
    const el = host.current
    if (!el) return
    const measure = () => {
      const r0 = rectOf(el)
      const rows = [...el.querySelectorAll<HTMLElement>(':scope > .noc-pipe__row > .noc-pipe__bar')].map((b) => { const r = rectOf(b); return { x: r.left - r0.left, y: r.top - r0.top + r.height / 2, w: r.width } })
      setGeo((g) => (g && g.w === r0.width && g.h === r0.height && g.rows.length === rows.length && g.rows.every((q, i) => q.y === rows[i].y && q.w === rows[i].w) ? g : { w: r0.width, h: r0.height, rows }))
    }
    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    return () => ro.disconnect()
  }, [sig, lang])
  const fracs = [1, ...steps.map((q) => q.after / recv), left / recv]
  const lanes = useMemo(() => {
    if (!geo || geo.rows.length !== fracs.length) return []
    return Array.from({ length: LANES }, (_, l) => {
      const k = (l + 0.5) / LANES
      const pts = geo.rows.map((r, i) => [r.x + 4 + k * Math.max(0, r.w * fracs[i] - 8), r.y] as [number, number])
      return { pts, us: vertexU(pts), pt: polyPt(pts) }
    })
  }, [geo, sig]) // eslint-disable-line react-hooks/exhaustive-deps
  const cutTot = steps.reduce((a, q) => a + q.cut, 0)
  const pickRow = () => { let r = Math.random() * cutTot; for (let i = 0; i < steps.length; i++) { r -= steps[i].cut; if (r <= 0) return i + 1 } return steps.length }
  const paths = useMemo<FlowPath[]>(() => lanes.map((ln, l) => ({
    id: `lane${l}`, pt: ln.pt, color: 'var(--status-success)', speed: 110, end: 'bounce' as const,
    rate: Math.min(1.2, 0.08 + Math.log10(1 + d.totals.h24.received / 1440) * 0.18),
    kill: cutTot / recv, killAt: () => ln.us[pickRow()] ?? 0.9,
  })), [lanes, cutTot]) // eslint-disable-line react-hooks/exhaustive-deps
  const flow = useFlow()
  const liveRef = useRef({ lanes, steps })
  liveRef.current = { lanes, steps }
  useEffect(() => {
    if (!bridge) return
    return motionBus.subscribe((e) => {
      if (e.k !== 'block' || e.bridge !== bridge || !flow.current) return
      const L = liveRef.current
      const row = Math.max(0, L.steps.findIndex((q) => q.g.guard === e.guard)) + 1
      for (let k = 0; k < Math.min(3, e.n); k++) {
        const ln = L.lanes[Math.floor(Math.random() * L.lanes.length)]
        if (ln) flow.current.spawn({ pt: ln.pt, kill: true, killAt: ln.us[row] ?? 0.5, end: 'bounce', speed: 140 })
      }
    })
  }, [bridge]) // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="noc-pipe mv-host" ref={host}>
      {geo && <FlowCanvas w={geo.w} h={geo.h} paths={paths} handle={flow} />}
      <div className="noc-pipe__row noc-pipe__row--in">
        <span className="noc-pipe__n"><strong>{t('noc.pipe.in')}</strong></span>
        <div className="noc-pipe__bar"><i style={{ width: '100%' }} /></div>
        <span className="noc-pipe__v" title={t('noc.pipe.in_h')}><b>{short(recv)}</b> <small>100%</small></span>
        <span />
      </div>
      {steps.map(({ g, m, cut, after }) => (
        <div key={g.guard} className={`noc-pipe__row${sel === g.guard ? ' sel' : ''}${m === 'off' ? ' off' : ''}`} onClick={() => onSel?.(g.guard)}>
          <Tip content={<><strong>{guardName(g.guard)}</strong><div>{t('noc.guards.without')}: {guardWithout(g.guard)}</div></>}>
            <span className="noc-pipe__n" tabIndex={0}><Glyph id={modeGlyph[m]} /> {guardName(g.guard)}{isSpike(g) && <b className="noc-tag noc-tag--danger"> {t('noc.guards.spike')}</b>}</span>
          </Tip>
          <div className="noc-pipe__bar" aria-label={`${pct((after / recv) * 100)}`}>
            <i style={{ width: `${(after / recv) * 100}%` }} />
            {cut > 0 && <u style={{ width: `${(cut / recv) * 100}%` }} />}
            {m === 'count' && g.counters.h24.would_block > 0 && <s style={{ width: `${Math.min(100, (g.counters.h24.would_block / recv) * 100)}%` }} />}
          </div>
          <span className="noc-pipe__v">
            {cut > 0 ? <b className="danger">−{short(cut)}</b> : m === 'count' ? <b className="warn">≈{short(g.counters.h24.would_block)}</b> : <b className="noc-dim">0</b>}
            <small>{pct((after / recv) * 100)}</small>
          </span>
          <span className="noc-pipe__act" onClick={(e) => e.stopPropagation()}><ModeSwitch g={g} ok={ok} onSet={(b) => onSet(g.guard, b)} /></span>
          <span className="noc-pipe__w">{t('noc.guards.without')}: {guardWithout(g.guard)}</span>
        </div>
      ))}
      <div className="noc-pipe__row noc-pipe__row--out">
        <span className="noc-pipe__n"><strong>{t('noc.pipe.out')}</strong></span>
        <div className="noc-pipe__bar"><i className="ok" style={{ width: `${(left / recv) * 100}%` }} /></div>
        <span className="noc-pipe__v" title={t('noc.pipe.out_h')}><b className="ok">{short(left)}</b> <small>{pct((left / recv) * 100)} · {num(recv - left)} {t('noc.pipe.stopped')}</small></span>
        <span />
      </div>
    </div>
  )
}

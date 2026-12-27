/* Радарът: MeshGate е в центъра, разстоянието е доверие (собствени → външни → непознати), по ръба са мостовете като дъги със 15-пунктов щит
 * (клетка = защита, цвят = режим, червен лъч навън = спряно). Прекачванията са спирки между два сектора. Работи с Машината на времето. */
import { useEffect, useMemo, useRef } from 'react'
import { motionBus } from '../../core/motion/bus'
import { onTick } from '../../core/motion/ticker'
import { Tip } from '../../components/kit'
import { navigate } from '../../core/router'
import { t } from '../../i18n'
import type { GwNode, NetModel } from './data'
import { lineColor, lineName, num, shortName } from './kit'
import { orderLines } from './MetroMap'
import { setFocus, useSpatial } from './store'
import { useWidth } from './useSize'

const RING = { own: 0.3, external: 0.56, unknown: 0.8 } as const
const PERIOD = 9000   // една обиколка на лъча, ms
const rad = (deg: number) => (deg * Math.PI) / 180
const pt = (cx: number, cy: number, r: number, deg: number) => ({ x: cx + r * Math.cos(rad(deg)), y: cy + r * Math.sin(rad(deg)) })
const arc = (cx: number, cy: number, r: number, a0: number, a1: number) => {
  const p0 = pt(cx, cy, r, a0), p1 = pt(cx, cy, r, a1)
  return `M ${p0.x} ${p0.y} A ${r} ${r} 0 ${a1 - a0 > 180 ? 1 : 0} 1 ${p1.x} ${p1.y}`
}

export default function Radar({ net, size: forced, big }: { net: NetModel; size?: number; big?: boolean }) {
  const sp = useSpatial()
  const [ref, W] = useWidth<HTMLDivElement>(420)
  const size = forced ?? Math.min(W, 860)
  // Е1ж: лъчът се върти на общата верига; гейт светва, когато лъчът мине през него И е чут през последната обиколка
  const sweep = useRef<SVGGElement | null>(null)
  const halos = useRef(new Map<string, SVGCircleElement>())
  const heard = useRef(new Map<string, number>())
  const angs = useRef<{ id: string; a: number }[]>([])
  const cx = size / 2, cy = size / 2, R = size / 2 - (big ? 50 : 34)
  const order = useMemo(() => orderLines(net.bridges, net.gateways), [net.bridges, net.gateways])

  const geo = useMemo(() => {
    const wts = order.map((b) => Math.max(1.2, b.gateways + (b.stats.length ? 1.5 : 0)))
    const tot = wts.reduce((a, b) => a + b, 0)
    const gap = 3
    let a = -90 + gap / 2
    const sectors = order.map((b, i) => { const span = (wts[i] / tot) * 360 - gap; const s = { b, a0: a, a1: a + span, mid: a + span / 2 }; a += span + gap; return s })
    const sec: Record<string, (typeof sectors)[number]> = Object.fromEntries(sectors.map((s) => [s.b.key, s]))
    // блипове по пръстени
    const blips: { g: GwNode; x: number; y: number; r: number; ang: number; ring: number; show: boolean }[] = []
    const more: Record<string, number> = { own: 0, external: 0, unknown: 0 }
    ;(['own', 'external', 'unknown'] as const).forEach((z, zi) => {
      const rr = R * RING[z]
      const items = net.gateways.filter((g) => g.zone === z)
      const cap = Math.max(4, Math.floor((2 * Math.PI * rr * 0.9) / 24))
      const shown = items.slice(0, cap)
      more[z] = items.length - shown.length
      const placed = shown.map((g) => {
        const ls = g.lines.length ? g.lines : [order[0].key]
        const angs = ls.map((k) => sec[k]?.mid ?? -90)
        const mx = Math.atan2(angs.reduce((s, x) => s + Math.sin(rad(x)), 0), angs.reduce((s, x) => s + Math.cos(rad(x)), 0)) * 180 / Math.PI
        return { g, ang: mx + (zi - 1) * 5 }
      }).sort((p, q) => p.ang - q.ang)
      // разреждане: минимален ъгъл между съседи
      const minSep = (28 / rr) * 180 / Math.PI
      for (let it = 0; it < 4; it++) for (let i = 1; i < placed.length; i++) if (placed[i].ang - placed[i - 1].ang < minSep) placed[i].ang = placed[i - 1].ang + minSep
      placed.forEach((p, i) => { const q = pt(cx, cy, rr + (i % 2 ? 8 : -8), p.ang); blips.push({ g: p.g, x: q.x, y: q.y, r: 5 + 7 * Math.sqrt(p.g.packets / Math.max(1, net.gateways[0]?.packets || 1)), ang: p.ang, ring: zi, show: false }) })
    })
    blips.sort((a, b) => b.g.packets - a.g.packets).slice(0, big ? 18 : 12).forEach((b) => { b.show = true })
    return { sectors, sec, blips, more }
  }, [order, net.gateways, R, cx, cy, big])

  angs.current = geo.blips.map((b) => ({ id: b.g.id, a: ((b.ang % 360) + 360) % 360 }))
  useEffect(() => {
    const off1 = motionBus.subscribe((e) => { if (e.k === 'heard') heard.current.set(e.gw, Date.now()) })
    let prev = -1
    const off2 = onTick((_dt, now) => {
      const th = ((now % PERIOD) / PERIOD) * 360
      sweep.current?.setAttribute('transform', `rotate(${th.toFixed(2)} ${cx} ${cy})`)
      if (prev >= 0) {
        const wrap = th < prev
        for (const { id, a } of angs.current) {
          const hit = wrap ? a > prev || a <= th : a > prev && a <= th
          if (!hit) continue
          const at = heard.current.get(id)
          if (!at || Date.now() - at > PERIOD) continue
          halos.current.get(id)?.animate?.([{ transform: 'scale(1)', opacity: 0.95 }, { transform: 'scale(2.8)', opacity: 0 }], { duration: 1400, easing: 'ease-out' })
        }
      }
      prev = th
    })
    return () => { off1(); off2() }
  }, [cx, cy])
  const f = sp.focus
  return (
    <div className={`sp-radar${big ? ' sp-radar--big' : ''}`} ref={ref}>
      {W > 0 && (
        <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label={t('sp.radar.aria')} style={{ maxWidth: '100%' }}>
          <defs>
            <radialGradient id="sp-rg" cx="50%" cy="50%" r="50%"><stop offset="0" stopColor="var(--accent-primary)" stopOpacity="0.14" /><stop offset="1" stopColor="var(--accent-primary)" stopOpacity="0" /></radialGradient>
          </defs>
          <circle cx={cx} cy={cy} r={R} fill="url(#sp-rg)" />
          {/* пръстени доверие */}
          {(['own', 'external', 'unknown'] as const).map((z) => (
            <g key={z}>
              <circle cx={cx} cy={cy} r={R * RING[z]} className={`sp-ring sp-ring--${z}`} />
              <text x={cx + 6} y={cy - R * RING[z] + 17} className="sp-svg-s sp-ringlbl">{t(`sp.zone.${z}`)}{geo.more[z] > 0 ? ` · +${geo.more[z]}` : ''}</text>
            </g>
          ))}
          {[0, 90, 180, 270].map((a) => { const p = pt(cx, cy, R * 0.93, a); return <line key={a} x1={cx} y1={cy} x2={p.x} y2={p.y} className="sp-spoke" /> })}
          {/* лъч */}
          {(
            <g className="sp-sweep2" ref={sweep}>
              {[0, 1, 2, 3, 4, 5].map((i) => { const p0 = pt(cx, cy, R * 0.93, -i * 7), p1 = pt(cx, cy, R * 0.93, -(i + 1) * 7); return <path key={i} d={`M ${cx} ${cy} L ${p0.x} ${p0.y} A ${R * 0.93} ${R * 0.93} 0 0 0 ${p1.x} ${p1.y} Z`} fill="var(--accent-primary)" opacity={0.2 - i * 0.03} /> })}
              <line x1={cx} y1={cy} x2={cx + R * 0.93} y2={cy} className="sp-beam" />
            </g>
          )}
          {/* мостове: дъги + щит */}
          {geo.sectors.map(({ b, a0, a1, mid }) => {
            const col = lineColor(b.key), dm = f?.kind === 'bridge' && f.id !== b.key
            const n = b.stats.length
            const rIn = R * 0.9, rOut = R * 0.99
            return (
              <g key={b.key} opacity={dm ? 0.3 : 1} className="sp-rbridge">
                <Tip content={<><b>{lineName(b)}</b><div>{num(b.gateways)} {t('sp.metro.gws')} · {num(b.packets)} {t('sp.time.ears')}</div>{!b.direct && <div>{t('sp.metro.guards_sum', { s: b.stops, c: b.counts, o: b.offs })} · ✋ {num(b.blocked)}</div>}<div className="kit-tip__detail">{t('sp.click_bridge')}</div></>}>
                  <g style={{ cursor: 'pointer' }} tabIndex={0} role="link" aria-label={lineName(b)} onClick={() => navigate(b.direct ? '/gateways?bridge=direct' : `/bridges/${b.key}`)} onMouseEnter={() => setFocus({ kind: 'bridge', id: b.key })} onMouseLeave={() => setFocus(null)}>
                    <path d={arc(cx, cy, (rIn + rOut) / 2, a0, a1)} stroke={col} strokeWidth={b.direct ? 8 : 3} fill="none" opacity={b.direct ? 0.9 : 0.5} />
                    {!b.direct && n > 0 && b.stats.map((s, i) => {
                      const w = (a1 - a0) / n, s0 = a0 + i * w + 0.4, s1 = a0 + (i + 1) * w - 0.4
                      const ph = s.block > 0 && s.mode === 'stop' ? Math.min(46, 8 + Math.log10(1 + s.block) * 10) : 0
                      const m = (s0 + s1) / 2
                      const o = pt(cx, cy, rOut + 1, m), o2 = pt(cx, cy, rOut + 1 + ph, m)
                      return (
                        <g key={s.guard}>
                          <path d={arc(cx, cy, (rIn + rOut) / 2, s0, s1)} stroke={s.mode === 'off' ? 'var(--text-muted)' : col} strokeWidth={rOut - rIn} fill="none" opacity={s.mode === 'stop' ? 0.95 : s.mode === 'count' ? 0.55 : 0.18} strokeDasharray={s.mode === 'count' ? '3 3' : undefined} />
                          {ph > 0 && <line x1={o.x} y1={o.y} x2={o2.x} y2={o2.y} stroke="var(--status-danger)" strokeWidth={3} strokeLinecap="round" />}
                          {s.spike && <circle cx={o.x} cy={o.y} r={9} className="sp-spike" />}
                        </g>
                      )
                    })}
                    {(() => { const p = pt(cx, cy, R * 1.0 + (big ? 22 : 18), mid); const right = Math.cos(rad(mid)) >= 0; return <text x={p.x} y={p.y + 5} textAnchor={Math.abs(Math.cos(rad(mid))) < 0.25 ? 'middle' : right ? 'start' : 'end'} className="sp-svg-t" fill={col}>{lineName(b).slice(0, 14)}</text> })()}
                  </g>
                </Tip>
              </g>
            )
          })}
          {/* хорда за прекачванията */}
          {geo.blips.filter((b) => b.g.lines.length > 1 && (f?.kind !== 'gateway' || f.id === b.g.id)).map((b) => b.g.lines.map((k) => {
            const s = geo.sec[k]; if (!s) return null
            const e = pt(cx, cy, R * 0.9, s.mid)
            return <line key={`${b.g.id}${k}`} x1={b.x} y1={b.y} x2={e.x} y2={e.y} stroke={lineColor(k)} strokeWidth={1.6} opacity={0.5} strokeDasharray="4 4" />
          }))}
          {/* гейтове */}
          {geo.blips.map((b) => {
            const g = b.g, dm = f?.kind === 'gateway' ? f.id !== g.id : f?.kind === 'bridge' ? !g.lines.includes(f.id) : false
            const unk = g.zone === 'unknown'
            const col = g.lines.length ? lineColor(g.lines[0]) : 'var(--text-muted)'
            return (
              <Tip key={g.id} content={<><b>{g.name}</b> <span className="mono">{g.id}</span><div>{t(`sp.zone.${g.zone}`)} · {num(g.packets)} {t('sp.time.ears')}</div>{g.lines.length > 1 && <div>⇄ {t('sp.interchange')}</div>}<div className="kit-tip__detail">{t('sp.click_gw')}</div></>}>
                <g opacity={dm ? 0.2 : g.silent ? 0.45 : 1} style={{ cursor: 'pointer' }} tabIndex={0} role="link" aria-label={g.name} onClick={() => navigate(`/gateways/${encodeURIComponent(g.id)}`)}
                   onMouseEnter={() => setFocus({ kind: 'gateway', id: g.id })} onMouseLeave={() => setFocus(null)} onFocus={() => setFocus({ kind: 'gateway', id: g.id })} onBlur={() => setFocus(null)}>
                  <circle cx={b.x} cy={b.y} r={b.r} className="sp-lit" style={{ stroke: col }} ref={(el) => { if (el) halos.current.set(g.id, el); else halos.current.delete(g.id) }} />
                  {g.lines.length > 1 ? <rect x={b.x - b.r} y={b.y - b.r} width={b.r * 2} height={b.r * 2} rx={b.r * 0.55} className={`sp-blip sp-blip--x${unk ? ' sp-blip--unk' : ''}`} stroke={col} /> : <circle cx={b.x} cy={b.y} r={b.r} className={`sp-blip${unk ? ' sp-blip--unk' : ''}`} fill={unk ? 'transparent' : col} stroke={col} strokeDasharray={unk ? '3 2' : undefined} />}
                  {unk && <text x={b.x} y={b.y + 5} textAnchor="middle" className="sp-q">?</text>}
                  {b.show && <text x={b.x + (Math.cos(rad(b.ang)) >= 0 ? b.r + 5 : -b.r - 5)} y={b.y + 5} textAnchor={Math.cos(rad(b.ang)) >= 0 ? 'start' : 'end'} className="sp-svg-s sp-lbl2">{shortName(g.name, 14)}</text>}
                </g>
              </Tip>
            )
          })}
          {/* център */}
          <circle cx={cx} cy={cy} r={R * 0.1} className="sp-core" />
          <text x={cx} y={cy + 5} textAnchor="middle" className="sp-core__t">MG</text>
          <text x={cx} y={cy + R * 0.1 + 20} textAnchor="middle" className="sp-svg-s">{num(net.totals.ears)} {t('sp.time.ears')}</text>
        </svg>
      )}
    </div>
  )
}

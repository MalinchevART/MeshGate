/* Метро картата на мрежата. Мостовете са линии (цвят = мост), гейтовете — спирки, гейт чут през два моста — прекачване (капсула),
 * зоните — „райони“ зад спирките, защитите — контролни пунктове, след които линията изтънява. Подреждането е автоматично:
 * линиите се редят по припокриване, спирките — по трафик в слотове на района; това, което не се побира, е „+N още“. */
import { useEffect, useMemo, useRef } from 'react'
import { FlowCanvas, polyPt, uAtX, useFlow } from '../../core/motion/flow'
import type { FlowPath } from '../../core/motion/flow'
import { motionBus } from '../../core/motion/bus'
import { useNewIds } from '../../core/motion/hooks'
import { navigate } from '../../core/router'
import { Tip } from '../../components/kit'
import { t } from '../../i18n'
import { DIRECT } from './data'
import type { BrNode, GwNode, NetModel } from './data'
import { lineColor, lineName, num } from './kit'
import { setFocus, useSpatial } from './store'
import { useWidth } from './useSize'
import { fitText } from '../_shared/net/fitText'

const ROW = 90, TOP = 78, SLOT = 64

export function orderLines(bridges: BrNode[], gateways: GwNode[]): BrNode[] {
  const co = (a: string, b: string) => gateways.filter((g) => g.lines.includes(a) && g.lines.includes(b)).length
  const rest = bridges.filter((b) => !b.direct)
  const out: BrNode[] = bridges.filter((b) => b.direct)
  while (rest.length) {
    const last = out[out.length - 1]
    rest.sort((a, b) => co(last.key, b.key) - co(last.key, a.key) || b.packets - a.packets)
    out.push(rest.shift()!)
  }
  return out
}

interface Placed { g: GwNode; slot: number; r0: number; r1: number; rows: number[] }
interface District { id: 'own' | 'external' | 'unknown'; items: GwNode[]; slots: number; start: number; placed: Placed[]; more: Record<number, GwNode[]> }

function layoutDistricts(gws: GwNode[], order: BrNode[], totalSlots: number): District[] {
  const rowOf = (k: string) => Math.max(0, order.findIndex((b) => b.key === k))
  const ids: District['id'][] = ['own', 'external', 'unknown']
  const ds: District[] = ids.map((id) => ({ id, items: gws.filter((g) => g.zone === id), slots: 0, start: 0, placed: [], more: {} })).filter((d) => d.items.length)
  if (!ds.length) return []
  const w = ds.map((d) => Math.max(1, d.items.length) ** 0.72)
  const sw = w.reduce((a, b) => a + b, 0)
  let left = totalSlots
  ds.forEach((d, i) => { d.slots = Math.max(Math.min(3, Math.floor(totalSlots / ds.length)), Math.floor((totalSlots * w[i]) / sw)); left -= d.slots })
  ds.sort((a, b) => b.items.length - a.items.length)
  for (let i = 0; left > 0; i = (i + 1) % ds.length) { ds[i].slots++; left-- }
  for (; left < 0; ) { const d = ds.reduce((a, b) => (a.slots >= b.slots ? a : b)); if (d.slots <= 2) break; d.slots--; left++ }
  ids.forEach(() => 0)
  const sorted = ids.map((id) => ds.find((d) => d.id === id)).filter(Boolean) as District[]
  let at = 0
  for (const d of sorted) {
    d.start = at; at += d.slots
    const place = (cap: number) => {
      const occ: boolean[][] = Array.from({ length: cap }, () => new Array(order.length).fill(false))
      const placed: Placed[] = [], more: Record<number, GwNode[]> = {}
      const items = [...d.items].sort((a, b) => (b.lines.length > 1 ? 1 : 0) - (a.lines.length > 1 ? 1 : 0) || b.packets - a.packets)
      for (const g of items) {
        const rows = (g.lines.length ? g.lines : [DIRECT]).map(rowOf)
        const r0 = Math.min(...rows), r1 = Math.max(...rows)
        let s = -1
        for (let k = 0; k < cap && s < 0; k++) { let ok = true; for (let r = r0; r <= r1; r++) if (occ[k][r]) ok = false; if (ok) s = k }
        if (s < 0) { (more[r0] ??= []).push(g); continue }
        for (let r = r0; r <= r1; r++) occ[s][r] = true
        placed.push({ g, slot: s, r0, r1, rows })
      }
      return { placed, more }
    }
    let r = place(d.slots)
    if (Object.keys(r.more).length && d.slots > 2) r = place(d.slots - 1)
    d.placed = r.placed; d.more = r.more
  }
  return sorted
}

export default function MetroMap({ net, order: orderIn, selected, onPick, closed }: { net: NetModel; order?: BrNode[]; selected?: string | null; onPick?: (id: string) => void; closed?: string | null }) {
  const sp = useSpatial()
  const [ref, W] = useWidth<HTMLDivElement>(760)
  const order = useMemo(() => orderIn ?? orderLines(net.bridges, net.gateways), [orderIn, net.bridges, net.gateways])
  const nG = Math.max(15, ...order.map((b) => b.stats.length))      // колкото защити има наистина
  const L = useMemo(() => {
    const wide = W >= 1280
    const slim = W < 1250                                           // до картата стои „Какво чака теб“: повече място за спирките
    const labelW = wide ? 168 : slim ? 136 : 152
    const x0 = labelW + 14
    const hubW = 54
    const destW = W >= 1500 ? 240 : slim ? 138 : 210
    const tick = Math.max(slim ? 7 : 10, Math.min(16, Math.floor((W * 0.15) / nG)))
    const gdW = tick * nG + 36
    const gwW = Math.max(300, W - x0 - gdW - hubW - destW - 90)
    const nSlots = Math.max(4, Math.floor(gwW / SLOT))
    const districts = layoutDistricts(net.gateways, order, nSlots)
    const slotW = gwW / nSlots
    const xg1 = x0 + gwW + 20
    const xHub = xg1 + gdW + 28
    const xDest = xHub + hubW + 54
    const H = TOP + order.length * ROW + 40
    return { labelW, x0, hubW, destW, tick, gdW, gwW, nSlots, districts, slotW, xg1, xHub, xDest, H }
  }, [W, net.gateways, order, nG])
  const rowY = (r: number) => TOP + r * ROW + 24
  const f = sp.focus
  const dim = (kind: string, id: string, lines?: string[]) => {
    if (!f) return false
    if (f.kind === 'gateway') return kind === 'gateway' ? id !== f.id : false
    if (f.kind === 'bridge') return kind === 'bridge' ? id !== f.id : kind === 'gateway' ? !(lines ?? []).includes(f.id) : false
    return false
  }
  const maxP = Math.max(1, ...net.gateways.map((g) => g.packets))
  const rOf = (g: GwNode) => 7 + 6 * Math.sqrt(g.packets / maxP)

  // направления: изходи от хъба
  const dests = useMemo(() => {
    const acc: Record<string, { allow: number; deny: number; monitor: number }> = {}
    for (const fl of net.flows) { const a = (acc[fl.dst] ??= { allow: 0, deny: 0, monitor: 0 }); a.allow += fl.allow; a.deny += fl.deny; a.monitor += fl.monitor }
    const out = ['core', 'internal', 'ha', 'iot', 'air'].map((z) => ({ z, ...(acc[z] ?? { allow: 0, deny: 0, monitor: 0 }) })).filter((d) => d.z === 'core' || d.z === 'air' || d.allow + d.deny + d.monitor > 0)
    return out
  }, [net.flows])
  const outBridge = (k: string) => net.flows.filter((fl) => fl.dst === `bridge:${k}`).reduce((a, fl) => a + fl.allow, 0)

  // Е1ж: влакчета (пакети) по линиите на мостовете — постоянният поток по трафика + истинските събития:
  //  · чут пакет → влакче тръгва от СПИРКАТА на гейта към MeshGate;  · спрян → червено влакче спира на гарата на защитата си
  const trains = useMemo(() => order.map((b, r) => {
    const y = rowY(r), pts: [number, number][] = [[L.labelW + 4, y], [L.xHub, y]]
    const cps = b.direct ? [] : b.stats.map((st, i) => ({ g: st.guard, u: uAtX(pts, L.xg1 + (i + 0.5) * L.tick), w: st.mode === 'stop' ? st.block : 0 }))
    const wsum = cps.reduce((a, c) => a + c.w, 0)
    const pick = () => { let q = Math.random() * wsum; for (const c of cps) { q -= c.w; if (q <= 0) return c.u } return cps[cps.length - 1]?.u ?? 0.8 }
    return { b, y, pts, cps, path: { id: b.key, pt: polyPt(pts), color: lineColor(b.key), shape: 'train' as const, end: 'stop' as const, speed: 120,
      rate: closed === b.key || b.packets <= 0 ? 0 : Math.min(1.2, 0.06 + Math.log10(1 + b.packets / 1440) * 0.22),
      kill: !b.direct && b.received > 0 && wsum > 0 ? Math.min(1, b.blocked / b.received) : 0, killAt: pick, dim: dim('bridge', b.key) } satisfies FlowPath }
  }), [order, L, closed, f?.kind, f?.id]) // eslint-disable-line react-hooks/exhaustive-deps
  const stationAt = useMemo(() => {
    const m: Record<string, { x: number; rows: number[] }> = {}
    L.districts.forEach((d) => d.placed.forEach((p) => { m[p.g.id] = { x: L.x0 + (d.start + p.slot + 0.5) * L.slotW, rows: p.rows } }))
    return m
  }, [L])
  const flow = useFlow()
  const liveRef = useRef({ trains, stationAt, net, closed })
  liveRef.current = { trains, stationAt, net, closed }
  useEffect(() => motionBus.subscribe((e) => {
    const h = flow.current, Q = liveRef.current
    if (!h || !Q.net.live) return
    if (e.k === 'heard') {
      const st = Q.stationAt[e.gw]
      const g = Q.net.gateways.find((x) => x.id === e.gw)
      const rows = st ? st.rows : (g?.lines ?? []).map((k) => Q.trains.findIndex((tr) => tr.b.key === k)).filter((r) => r >= 0)
      rows.slice(0, 2).forEach((r) => {
        const tr = Q.trains[r]
        if (!tr || Q.closed === tr.b.key) return
        const x0 = st ? st.x : tr.pts[0][0]
        h.spawn({ pt: polyPt([[x0, tr.y], [tr.pts[1][0], tr.y]]), color: lineColor(tr.b.key), shape: 'train', speed: 150 })
      })
    } else {
      const tr = Q.trains.find((x) => x.b.key === e.bridge)
      if (!tr || !tr.cps.length || Q.closed === tr.b.key) return
      const cp = tr.cps.find((c) => c.g === e.guard) ?? tr.cps[0]
      h.spawn({ path: tr.b.key, kill: true, killAt: cp.u, end: 'stop', shape: 'train', speed: 170 })
    }
  }), []) // eslint-disable-line react-hooks/exhaustive-deps
  const fresh = useNewIds(net.gateways.map((g) => g.id), net.ready && net.live)   // всички гейтове: влизането от „+N още“ в слот не е „ново“

  const midY = (rowY(0) + rowY(Math.max(0, order.length - 1))) / 2
  const dRow = (i: number) => { const n = dests.length; const span = Math.max(order.length - 1, 1) * ROW; return midY - span / 2 + (n === 1 ? span / 2 : (i * span) / (n - 1)) }

  return (
    <div className="sp-metro mv-host" ref={ref}>
      {W > 0 && <FlowCanvas w={W} h={L.H} paths={trains.map((x) => x.path)} handle={flow} />}
      {W > 0 && (
        <svg width={W} height={L.H} viewBox={`0 0 ${W} ${L.H}`} role="img" aria-label={t('sp.metro.aria')}>
          <defs>
            <pattern id="sp-hatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="8" stroke="var(--status-danger)" strokeWidth="1.5" opacity=".35" /></pattern>
          </defs>
          {/* райони (зони) */}
          {L.districts.map((d) => {
            const x = L.x0 + d.start * L.slotW, w = d.slots * L.slotW
            const col = d.id === 'own' ? 'var(--status-info)' : d.id === 'unknown' ? 'var(--status-danger)' : 'var(--text-muted)'
            return (
              <g key={d.id} className="sp-district" onClick={() => navigate('/zones')} style={{ cursor: 'pointer' }}>
                <rect x={x + 3} y={TOP - 34} width={w - 6} height={order.length * ROW + 22} rx={14} fill={d.id === 'unknown' ? 'url(#sp-hatch)' : col} fillOpacity={d.id === 'unknown' ? 1 : 0.07} stroke={col} strokeOpacity={0.55} strokeDasharray={d.id === 'unknown' ? '6 5' : undefined} />
                <text x={x + 14} y={TOP - 12} className="sp-svg-h" fill={col}>{t(w < 150 ? `sp.zone_s.${d.id}` : `sp.zone.${d.id}`)} · {d.items.length}<title>{t(`sp.zone.${d.id}`)}</title></text>
              </g>
            )
          })}
          {/* хъб */}
          <g>
            <rect x={L.xHub} y={rowY(0) - 24} width={L.hubW} height={rowY(order.length - 1) - rowY(0) + 48} rx={L.hubW / 2} className="sp-hub" />
            <text transform={`translate(${L.xHub + L.hubW / 2 + 6} ${midY}) rotate(-90)`} textAnchor="middle" className="sp-hub__t">MeshGate</text>
          </g>
          {/* изходи */}
          {dests.map((d, i) => {
            const y = dRow(i), tot = d.allow + d.deny + d.monitor
            const wAllow = Math.max(d.allow ? 3 : 0, Math.min(16, 3 + Math.log10(1 + d.allow) * 2.6))
            const closed = d.deny > 0 && d.allow === 0
            return (
              <g key={d.z} className="sp-dest" onClick={() => navigate('/zones')} style={{ cursor: 'pointer' }}>
                <path d={`M ${L.xHub + L.hubW} ${midY} C ${L.xHub + L.hubW + 30} ${midY}, ${L.xDest - 36} ${y}, ${L.xDest} ${y}`} fill="none" stroke={closed ? 'var(--status-danger)' : 'var(--status-success)'} strokeWidth={closed ? 3 : wAllow} strokeDasharray={closed ? '7 6' : undefined} strokeOpacity={tot ? 0.85 : 0.3} strokeLinecap="round" />
                {d.monitor > 0 && <path d={`M ${L.xHub + L.hubW} ${midY + 5} C ${L.xHub + L.hubW + 30} ${midY + 5}, ${L.xDest - 36} ${y + 5}, ${L.xDest} ${y + 5}`} fill="none" stroke="var(--status-warning)" strokeWidth={3} strokeDasharray="2 5" />}
                <Tip content={<><b>{t(`noc.zone.${d.z}`)}</b><div>{t('sp.flow.allow')}: {num(d.allow)}</div><div>{t('sp.flow.deny')}: {num(d.deny)}</div><div>{t('sp.flow.monitor')}: {num(d.monitor)}</div></>}>
                  <g>
                    <circle cx={L.xDest + 10} cy={y} r={11} className="sp-dest__dot" style={{ stroke: closed ? 'var(--status-danger)' : 'var(--status-success)' }} />
                    <text x={L.xDest + 28} y={y - 2} className="sp-svg-t">{t(`noc.zone.${d.z}`)}</text>
                    <text x={L.xDest + 28} y={y + 17} className="sp-svg-s">{num(d.allow)}{d.deny > 0 && <tspan fill="var(--status-danger)"> · ✋ {num(d.deny)}</tspan>}{d.monitor > 0 && <tspan fill="var(--status-warning)"> · 👁 {num(d.monitor)}</tspan>}</text>
                  </g>
                </Tip>
              </g>
            )
          })}
          {/* линии */}
          {order.map((b, r) => {
            const y = rowY(r), col = lineColor(b.key)
            const isSel = selected === b.key
            const d = dim('bridge', b.key)
            const B = 10
            const segs: { x1: number; x2: number; w: number }[] = []
            if (!b.direct && b.stats.length) {
              let px = L.xg1
              b.stats.forEach((s, i) => { const x2 = L.xg1 + (i + 1) * L.tick; segs.push({ x1: px, x2, w: Math.max(2, B * s.after) }); px = x2 })
              segs.push({ x1: px, x2: L.xHub, w: Math.max(2, B * (b.stats[b.stats.length - 1]?.after ?? 1)) })
            } else segs.push({ x1: L.xg1, x2: L.xHub, w: B })
            const out = outBridge(b.key)
            return (
              <g key={b.key} opacity={d ? 0.25 : closed === b.key ? 0.32 : 1} className={`sp-track${isSel ? ' sel' : ''}${closed === b.key ? ' closed' : ''}`}>
                <Tip content={<><b>{lineName(b)}</b><div>{b.direct ? t('sp.direct_hint') : `${t(`sp.dir.${b.direction || 'x'}`)} · ${t(`sp.health.${b.health}`)}`}</div><div>{num(b.gateways)} {t('sp.metro.gws')} · {num(b.packets)} {t('sp.time.ears')}</div>{!b.direct && <div>{t('sp.metro.guards_sum', { s: b.stops, c: b.counts, o: b.offs })}</div>}{out > 0 && <div>↑ {t('sp.metro.out')}: {num(out)}</div>}<div className="kit-tip__detail">{b.direct ? t('sp.click_gateways') : t('sp.click_bridge')}</div></>}>
                  <g onClick={() => (b.direct ? navigate('/gateways?bridge=direct') : onPick ? onPick(b.key) : navigate(`/bridges/${b.key}`))} onMouseEnter={() => setFocus({ kind: 'bridge', id: b.key })} onMouseLeave={() => setFocus(null)} style={{ cursor: 'pointer' }} tabIndex={0} role="link" aria-label={lineName(b)}>
                    <rect x={4} y={y - 21} width={L.labelW} height={42} rx={21} fill={col} fillOpacity={0.16} stroke={col} strokeWidth={2} />
                    <circle cx={26} cy={y} r={9} fill={col} />
                    <text x={42} y={y - 1} className="sp-svg-t">{lineName(b).length > (L.labelW > 160 ? 14 : L.labelW < 140 ? 10 : 13) ? `${lineName(b).slice(0, L.labelW > 160 ? 13 : L.labelW < 140 ? 9 : 12)}…` : lineName(b)}</text>
                    <text x={42} y={y + 15} className="sp-svg-s">{b.direct ? t('sp.direct_s') : `${b.health === 'up' ? '' : '⚠ '}${t(`sp.dir.${b.direction || 'x'}`)}`}</text>
                  </g>
                </Tip>
                {/* трасе през районите */}
                <line x1={L.labelW + 4} y1={y} x2={L.xg1} y2={y} stroke={col} strokeWidth={B} strokeLinecap="round" opacity={0.9} />
                {segs.map((s, i) => <line key={i} x1={s.x1} y1={y} x2={s.x2} y2={y} stroke={col} strokeWidth={s.w} opacity={0.95} strokeLinecap="butt" />)}
                {/* контролни пунктове */}
                {!b.direct && b.stats.map((s, i) => {
                  const cx = L.xg1 + (i + 0.5) * L.tick
                  const hot = s.block > 0 && s.mode === 'stop'
                  const col2 = s.mode === 'off' ? 'var(--text-muted)' : col
                  return (
                    <Tip key={s.guard} content={<><b>{i + 1}. {t(`noc.g.${s.guard}`)}</b><div>{t(`sp.mode.${s.mode}`)} · {num(s.block)} {t('sp.guard.stopped')} / {num(s.reached)}</div><div className="kit-tip__detail">{t('sp.guard.without')}: {t(`noc.g.${s.guard}.without`)}</div></>}>
                      <g onClick={() => navigate(`/bridges/${b.key}?g=${s.guard}`)} style={{ cursor: 'pointer' }} tabIndex={0} role="link" aria-label={t(`noc.g.${s.guard}`)}>
                        {s.spike && <circle cx={cx} cy={y} r={L.tick * 0.9} className="sp-spike" />}
                        <circle cx={cx} cy={y} r={L.tick < 10 ? 3 : Math.max(4.5, L.tick * 0.36)} fill={s.mode === 'stop' ? 'var(--bg-canvas)' : s.mode === 'count' ? 'var(--bg-canvas)' : 'transparent'} stroke={col2} strokeWidth={s.mode === 'stop' ? 3 : 2} strokeDasharray={s.mode === 'off' ? '2 2' : undefined} />
                        {s.mode === 'stop' && <circle cx={cx} cy={y} r={2} fill={col2} />}
                        {s.mode === 'count' && <circle cx={cx} cy={y} r={2.2} fill="var(--status-warning)" />}
                        {hot && <rect x={cx - 3} y={y - 16 - Math.min(14, Math.log10(1 + s.block) * 3.5)} width={6} height={Math.min(14, Math.log10(1 + s.block) * 3.5) + 1} rx={2} fill="var(--status-danger)" />}
                      </g>
                    </Tip>
                  )
                })}
                {!b.direct && <text x={L.xg1 + (nG * L.tick) / 2} y={y + 33} textAnchor="middle" className="sp-svg-s">{t('sp.metro.guards_n', { n: b.stats.length || nG })}{b.blocked > 0 ? ` · ✋ ${num(b.blocked)}` : ''}</text>}
                {out > 0 && <text x={L.xHub - 6} y={y - 14} textAnchor="end" className="sp-svg-s">↑ {num(out)}</text>}
              </g>
            )
          })}
          {/* спирки */}
          {L.districts.map((d) => (
            <g key={`s${d.id}`}>
              {d.placed.map((p) => {
                const cx = L.x0 + (d.start + p.slot + 0.5) * L.slotW
                const g = p.g, r = rOf(g)
                const y0 = rowY(p.r0), y1 = rowY(p.r1)
                const multi = p.r1 > p.r0
                const dm = dim('gateway', g.id, g.lines)
                const hi = f?.kind === 'gateway' && f.id === g.id
                const tier = (d.start + p.slot) % 2
                const ly = y1 + r + 17 + tier * 17
                const unk = g.zone === 'unknown' || g.badge === '?'
                const uniq = !g.silent && g.packets > 0 && g.unique / g.packets > 0.5
                return (
                  <Tip key={g.id} content={<><b>{g.name}</b> <span className="mono">{g.id}</span>{g.synthetic && <div>{t('sp.synthetic')}</div>}<div>{t(`sp.zone.${g.zone}`)}{unk ? ` · ${t('sp.unknown')}` : ''}</div><div>{num(g.packets)} {t('sp.time.ears')} · {g.silent ? t('sp.station.closed') : t('sp.metro.lines_n', { n: g.lines.length })}</div>{g.lines.length > 1 && <div>⇄ {t('sp.interchange')}</div>}{uniq && <div>◆ {t('sp.station.unique')}</div>}<div className="kit-tip__detail">{t('sp.click_gw')}</div></>}>
                    <g className={`sp-station${g.silent ? ' silent' : ''}${hi ? ' hi' : ''}${g.lost ? ' lost' : ''}${g.rerouted ? ' rerouted' : ''}${fresh.has(g.id) ? ' sp-station--new' : ''}`} opacity={dm ? 0.22 : g.silent ? 0.5 : 1} tabIndex={0} role="link" aria-label={g.name}
                       onClick={() => navigate(`/gateways/${encodeURIComponent(g.id)}`)} onMouseEnter={() => setFocus({ kind: 'gateway', id: g.id })} onMouseLeave={() => setFocus(null)} onFocus={() => setFocus({ kind: 'gateway', id: g.id })} onBlur={() => setFocus(null)} style={{ cursor: 'pointer' }}>
                      {multi ? (
                        <>
                          <rect x={cx - r - 2} y={y0 - r - 3} width={(r + 2) * 2} height={y1 - y0 + (r + 3) * 2} rx={r + 2} className="sp-cap" strokeDasharray={g.silent ? '4 4' : undefined} />
                          {p.rows.map((rr) => <circle key={rr} cx={cx} cy={rowY(rr)} r={r - 2.5} fill={lineColor(order[rr].key)} />)}
                        </>
                      ) : (
                        <circle cx={cx} cy={y0} r={r} className="sp-st" stroke={lineColor(order[p.r0].key)} strokeDasharray={unk || g.silent ? '4 3' : undefined} />
                      )}
                      {g.lost && <text x={cx} y={y0 + 6} textAnchor="middle" className="sp-lost-x">✕</text>}
                      {unk && !multi && !g.lost && <text x={cx} y={y0 + 5} textAnchor="middle" className="sp-q">?</text>}
                      {uniq && <path d={`M ${cx + r} ${y0 - r - 2} l 5 5 l -5 5 l -5 -5 z`} className="sp-diamond" />}
                      <text x={cx} y={ly} textAnchor="middle" className="sp-svg-s sp-lbl">{fitText(g.name, Math.max(8, Math.floor((L.slotW * 2 - 14) / 9.4)))}</text>
                    </g>
                  </Tip>
                )
              })}
              {Object.entries(d.more).map(([row, list]) => {
                const rr = +row
                const cx = L.x0 + (d.start + d.slots - 0.5) * L.slotW
                return (
                  <Tip key={`m${row}`} content={<><b>{t('sp.metro.more', { n: list.length })}</b><div>{list.slice(0, 8).map((g) => g.name).join(', ')}{list.length > 8 ? '…' : ''}</div><div className="kit-tip__detail">{t('sp.click_list')}</div></>}>
                    <g className={`sp-more${list.some((g) => g.lost) ? ' lost' : ''}`} onClick={() => navigate('/gateways?view=table')} style={{ cursor: 'pointer' }} tabIndex={0} role="link" aria-label={t('sp.metro.more', { n: list.length })}>
                      <rect x={cx - 25} y={rowY(rr) - 15} width={50} height={30} rx={15} />
                      <text x={cx} y={rowY(rr) + 6} textAnchor="middle" className="sp-svg-t">+{list.length}</text>
                      {list.some((g) => g.lost) && <text x={cx} y={rowY(rr) - 22} textAnchor="middle" className="sp-svg-s sp-lost-x">✕ {list.filter((g) => g.lost).length}</text>}
                    </g>
                  </Tip>
                )
              })}
            </g>
          ))}
          <text x={L.xg1 + (nG * L.tick) / 2} y={TOP - 12} textAnchor="middle" className="sp-svg-h" fill="var(--text-muted)">🛡 {t('sp.metro.checkpoints')}</text>
          <text x={L.xDest} y={TOP - 12} className="sp-svg-h" fill="var(--text-muted)">{t('sp.metro.districts')}</text>
        </svg>
      )}
    </div>
  )
}

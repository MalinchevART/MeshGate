/* Sankey на зоните: ляво — откъде идва трафикът, дясно — накъде. Дебелината е √-мащаб (иначе 90 000 срещу 80 е невидимо);
 * отказаното е червено, „само брои“ — кехлибарено. Клик на възел/линк = общият фокус (свети и в топлинната карта). */
import { useEffect, useMemo, useRef, useState } from 'react'
import { entityColor } from '../../core/colors'
import { t } from '../../i18n'
import { useFlows, useMany } from './data'
import type { Bridge, Flow } from './data'
import { useFocusFns } from './Heat'
import { hoursFor, nocToggleFocus, useNoc } from './store'
import { num, short, useSize } from './viz'
import { useLive } from '../../core/live'
import { FlowCanvas, bezPt, useFlow } from '../../core/motion/flow'
import type { FlowPath } from '../../core/motion/flow'
import { motionBus } from '../../core/motion/bus'

const GAP = 12, NODE_W = 14

function zoneLabel(z: string, label: string, names: Record<string, string>): string {
  if (z.startsWith('bridge:')) return names[z.slice(7)] ?? z.slice(7, 13)
  const k = `noc.zone.${z}`
  const x = t(k as any)
  return x === k ? label : x
}
const zColor = (z: string) => (z.startsWith('bridge:') ? entityColor('bridge', z.slice(7)) : entityColor('zone', z))

export default function Sankey({ height = 360, limit = 14 }: { height?: number; limit?: number }) {
  const s = useNoc()
  const f = useFlows(hoursFor(s))
  const br = useLive<Bridge[]>('/v1/bridges', { interval: 20000 })
  const ff = useFocusFns()
  const [ref, size] = useSize<HTMLDivElement>(260)
  const [hov, setHov] = useState<Flow | null>(null)
  const names = useMemo(() => Object.fromEntries((br.data ?? []).map((b) => [b.id, b.name])), [br.data])
  const flows = useMemo(() => [...(f.data?.flows ?? [])].filter((x) => x.total > 0).sort((a, b) => b.total - a.total).slice(0, limit), [f.data, limit])

  const lay = useMemo(() => {
    const left = new Map<string, number>(), right = new Map<string, number>()
    const th = (v: number) => Math.max(3, Math.sqrt(v))
    flows.forEach((x) => { left.set(x.src, (left.get(x.src) ?? 0) + th(x.total)); right.set(x.dst, (right.get(x.dst) ?? 0) + th(x.total)) })
    const sumL = [...left.values()].reduce((a, b) => a + b, 0), sumR = [...right.values()].reduce((a, b) => a + b, 0)
    const nl = left.size, nr = right.size
    const k = Math.min((height - 8 - GAP * (nl - 1)) / (sumL || 1), (height - 8 - GAP * (nr - 1)) / (sumR || 1))
    const place = (m: Map<string, number>) => {
      let y = 4; const out = new Map<string, { y: number; h: number; cursor: number }>()
      for (const [id, v] of [...m.entries()].sort((a, b) => b[1] - a[1])) { const h = Math.max(22, v * k); out.set(id, { y, h, cursor: y }); y += h + GAP }
      return out
    }
    const L = place(left), R = place(right)
    const links = [...flows].sort((a, b) => b.total - a.total).map((x) => {
      const t0 = th(x.total) * k, a = L.get(x.src)!, b = R.get(x.dst)!
      const ya = a.cursor + t0 / 2; a.cursor += t0; const yb = b.cursor + t0 / 2; b.cursor += t0
      return { x, t0, ya, yb }
    })
    return { L, R, links, k }
  }, [flows, height])

  const W = Math.max(60, size.w)
  const PADL = Math.round(Math.min(220, Math.max(130, W * 0.27))), PADR = PADL + 10
  const x0 = PADL, x1 = Math.max(x0 + NODE_W + 40, W - PADR)
  const bridgeOf = (z: string) => (z.startsWith('bridge:') ? z.slice(7) : null)
  const dimLink = (x: Flow) => {
    if (ff.focus.bridge) return !(bridgeOf(x.src) === ff.focus.bridge || bridgeOf(x.dst) === ff.focus.bridge)
    if (ff.focus.zone) return !(x.src === ff.focus.zone || x.dst === ff.focus.zone)
    if (ff.focus.gateway) { const z = ff.zoneOfGw[ff.focus.gateway]; return z ? !(x.src === z || x.dst === z) : false }
    return false
  }
  const pick = (z: string) => { const b = bridgeOf(z); if (b) nocToggleFocus('bridge', b); else nocToggleFocus('zone', z) }
  const hh = Math.max(height, Math.max(...[...lay.L.values(), ...lay.R.values()].map((n) => n.y + n.h), 0) + 6)

  // Е1ж: частици текат по лентите с честотата на трафика; спряното (истинският дял deny/total) завършва с червено пръсване в края на лентата
  const hrs = Math.max(1, f.data?.hours ?? hoursFor(s))
  const flowPaths = useMemo<FlowPath[]>(() => lay.links.map(({ x, ya, yb }, i) => {
    const cx = (x1 - x0) / 2, ax = x0 + NODE_W
    const perMin = x.total / (hrs * 60)
    return { id: `${x.src}>${x.dst}#${i}`, pt: bezPt(ax, ya, ax + cx, ya, x1 - cx, yb, x1, yb), color: zColor(x.src), rate: Math.min(3, 0.15 + Math.log10(1 + perMin) * 0.9),
      kill: x.total > 0 ? x.deny / x.total : 0, killAt: () => 0.9 + Math.random() * 0.08, dim: dimLink(x) }
  }), [lay.links, x0, x1, hrs, ff.focus.bridge, ff.focus.zone, ff.focus.gateway]) // eslint-disable-line react-hooks/exhaustive-deps
  const flow = useFlow()
  const live = useRef({ paths: flowPaths, links: lay.links, zg: ff.zoneOfGw })
  live.current = { paths: flowPaths, links: lay.links, zg: ff.zoneOfGw }
  useEffect(() => motionBus.subscribe((e) => {
    const L = live.current, h = flow.current
    if (!h) return
    if (e.k === 'heard') {
      const z = L.zg[e.gw]
      const cand = L.paths.filter((p, i) => (z ? L.links[i]?.x.src === z : true) && !L.links[i]?.x.src.startsWith('bridge:'))
      const p = cand.length ? cand[Math.floor(Math.random() * cand.length)] : null
      if (p) h.spawn({ path: p.id })
    } else {
      const key = `bridge:${e.bridge}`
      const cand = L.paths.filter((_p, i) => L.links[i]?.x.src === key || L.links[i]?.x.dst === key)
      for (let k = 0; k < Math.min(3, e.n); k++) if (cand.length) h.spawn({ path: cand[Math.floor(Math.random() * cand.length)].id, kill: true })
    }
  }), []) // eslint-disable-line react-hooks/exhaustive-deps

  if (!f.data) return <div className="noc-empty">{t('noc.loading')}</div>
  if (!flows.length) return <div className="noc-empty">{t('noc.empty')}</div>
  return (
    <div ref={ref} className="noc-sankey mv-host">
      <FlowCanvas w={W} h={hh} paths={flowPaths} handle={flow} />
      <svg width={W} height={hh}>
        {lay.links.map(({ x, t0, ya, yb }, i) => {
          const cx = (x1 - x0) / 2
          const ax = x0 + NODE_W, h = t0 / 2
          const d = `M${ax},${ya - h} C${ax + cx},${ya - h} ${x1 - cx},${yb - h} ${x1},${yb - h} L${x1},${yb + h} C${x1 - cx},${yb + h} ${ax + cx},${ya + h} ${ax},${ya + h} Z`
          const col = x.deny > 0 ? 'var(--status-danger)' : x.monitor > 0 ? 'var(--status-warning)' : zColor(x.src)
          return <path key={i} d={d} fill={col} stroke="none" opacity={dimLink(x) ? 0.1 : hov === x ? 0.85 : 0.5} className="noc-sankey__link"
            onMouseEnter={() => setHov(x)} onMouseLeave={() => setHov(null)} onClick={() => pick(bridgeOf(x.dst) ? x.dst : x.src)} />
        })}
        {[...lay.L.entries()].map(([id, n]) => {
          const fl = flows.find((q) => q.src === id)!
          const sel = ff.focus.zone === id || bridgeOf(id) === ff.focus.bridge
          return (
            <g key={'l' + id} className="noc-sankey__node" onClick={() => pick(id)}>
              <rect x={x0} y={n.y} width={NODE_W} height={n.h} fill={zColor(id)} className={sel ? 'sel' : ''} />
              <text x={x0 - 8} y={n.y + n.h / 2 - 2} textAnchor="end" className="noc-sankey__t">{trunc(zoneLabel(id, fl.src_label, names), Math.floor((PADL - 14) / 8.4))}</text>
              <text x={x0 - 8} y={n.y + n.h / 2 + 15} textAnchor="end" className="noc-sankey__n">{short(flows.filter((q) => q.src === id).reduce((a, q) => a + q.total, 0))}</text>
            </g>
          )
        })}
        {[...lay.R.entries()].map(([id, n]) => {
          const fl = flows.find((q) => q.dst === id)!
          const sel = ff.focus.zone === id || bridgeOf(id) === ff.focus.bridge
          return (
            <g key={'r' + id} className="noc-sankey__node" onClick={() => pick(id)}>
              <rect x={x1} y={n.y} width={NODE_W} height={n.h} fill={zColor(id)} className={sel ? 'sel' : ''} />
              <text x={x1 + NODE_W + 8} y={n.y + n.h / 2 - 2} className="noc-sankey__t">{trunc(zoneLabel(id, fl.dst_label, names), Math.floor((PADR - NODE_W - 14) / 8.4))}</text>
              <text x={x1 + NODE_W + 8} y={n.y + n.h / 2 + 15} className="noc-sankey__n">{short(flows.filter((q) => q.dst === id).reduce((a, q) => a + q.total, 0))}</text>
            </g>
          )
        })}
      </svg>
      <div className="noc-sankey__read">
        {hov ? <><strong>{zoneLabel(hov.src, hov.src_label, names)} → {zoneLabel(hov.dst, hov.dst_label, names)}</strong> · {num(hov.total)} · <span className="ok">{t('noc.zone.allow')} {num(hov.allow)}</span> · <span className="danger">{t('noc.zone.deny')} {num(hov.deny)}</span> · <span className="warn">{t('noc.zone.monitor')} {num(hov.monitor)}</span></>
          : <span className="noc-dim">{t('noc.sankey.legend')}</span>}
      </div>
    </div>
  )
}
const trunc = (s: string, n: number) => (s.length > n ? `${s.slice(0, n - 1)}…` : s)

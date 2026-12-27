/* Поток по часове на пластове: минало срещу спряно по защита. Подредба отдолу нагоре по обем; кръстосана линия + подсказка с разбивка.
 * Клик → onPick(индекс на колоната). */
import { ptIn } from '../../../core/zoom'
import { useState } from 'react'
import { ChartFrame, ChartTip, GRID, INK, axis, fmtN, useW } from './base'
import type { TipState } from './base'
import OverlayLayer from './Overlay'

export interface Layer { key: string; label: string; color: string; values: number[] }

export default function StackedFlow({ title, sentence, layers, t0, step, height = 220, onPick }: {
  title: string; sentence: string; layers: Layer[]; t0: number; step: number; height?: number; onPick?: (i: number) => void
}) {
  const [ref, w] = useW()
  const [at, setAt] = useState<number | null>(null)
  const [tip, setTip] = useState<TipState | null>(null)
  const n = Math.max(1, ...layers.map((l) => l.values.length))
  const H = height, B = 24
  const tot = Array.from({ length: n }, (_, i) => layers.reduce((a, l) => a + (l.values[i] ?? 0), 0))
  const max = Math.max(1, ...tot) * 1.08
  const x = (i: number) => (i / Math.max(1, n - 1)) * w
  const y = (v: number) => H - (v / max) * H
  const acc = new Array(n).fill(0)
  const paths = layers.map((l) => {
    const lo = [...acc]
    for (let i = 0; i < n; i++) acc[i] += l.values[i] ?? 0
    const top = acc.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join('')
    const bot = lo.map((v, i) => `L${x(n - 1 - i).toFixed(1)},${y(lo[n - 1 - i]).toFixed(1)}`).join('')
    return { l, d: `${top}${bot}Z` }
  })
  const ax = axis(t0, step, n, w)
  const ticks = ax.ticks
  return (
    <ChartFrame title={title} sentence={sentence} legend={layers.map((l) => ({ label: l.label, color: l.color }))}>
      <div ref={ref} onPointerLeave={() => { setAt(null); setTip(null) }}>
        <svg width={w} height={H + B} role="img" aria-label={title}
          onPointerMove={(e) => { const r = ptIn(e.currentTarget, e); const i = Math.min(n - 1, Math.max(0, Math.round(((r.x) / w) * (n - 1)))); setAt(i)
            setTip({ x: r.x, y: r.y, content: <><b>{ax.tip(t0 + i * step)}</b>{layers.map((l) => <div key={l.key}><i style={{ display: 'inline-block', width: 10, height: 10, borderRadius: 3, background: l.color, marginRight: 6 }} />{l.label}: {fmtN(l.values[i] ?? 0)}</div>)}</> }) }}
          onClick={() => at != null && onPick?.(at)} className={onPick ? 'mgc__hit' : undefined}>
          {[0.25, 0.5, 0.75, 1].map((f) => <line key={f} x1={0} x2={w} y1={y(max * f / 1.08)} y2={y(max * f / 1.08)} stroke={GRID} strokeDasharray="2 5" />)}
          {paths.map(({ l, d }) => <path key={l.key} d={d} style={{ fill: l.color, opacity: 0.85 }} />)}
          <OverlayLayer t0={t0} t1={t0 + (n - 1) * step} xAt={(ms) => ((ms - t0) / (step * Math.max(1, n - 1))) * w} H={H} setTip={setTip} />
          {at != null && <line x1={x(at)} x2={x(at)} y1={0} y2={H} style={{ stroke: 'var(--text-primary)' }} strokeWidth={1.5} />}
          {ticks.map((tm) => <text key={tm} x={((tm - t0) / (step * n)) * w} y={H + 18} textAnchor="middle" fontSize={14} style={{ fill: INK }}>{ax.label(tm)}</text>)}
          <text x={2} y={14} fontSize={14} style={{ fill: INK }}>{fmtN(max / 1.08)}</text>
        </svg>
        <ChartTip tip={tip} w={w} />
      </div>
    </ChartFrame>
  )
}

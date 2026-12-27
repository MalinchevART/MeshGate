/* Хоризонт-лента: денонощие (или друг обхват) в една тънка лента. Стойността се „сгъва“ на пластове — по-тъмно = по-високо.
 * Пиковете над прага се оцветяват в тревожен цвят. Клик върху час → onPick(индекс). */
import { ptIn } from '../../../core/zoom'
import { useState } from 'react'
import { ChartFrame, ChartTip, GRID, INK, axis, fmtN, useW } from './base'
import type { TipState } from './base'
import OverlayLayer from './Overlay'

export default function HorizonBand({ title, sentence, values, t0, step, unit = '', color = 'var(--accent-primary)', hotColor = 'var(--status-danger)', hotAbove, bands = 3, height = 72, now, onPick }: {
  title: string; sentence: string; values: number[]; t0: number; step: number; unit?: string; color?: string; hotColor?: string
  hotAbove?: number; bands?: number; height?: number; now?: number; onPick?: (i: number) => void
}) {
  const [ref, w] = useW()
  const [tip, setTip] = useState<TipState | null>(null)
  const n = values.length || 1
  const max = Math.max(1, ...values)
  const per = max / bands
  const bw = w / n
  const x = (tm: number) => ((tm - t0) / (step * n)) * w
  const ax = axis(t0, step, n, w)
  const ticks = ax.ticks
  return (
    <ChartFrame title={title} sentence={sentence} legend={[{ label: `0 – ${fmtN(per)}${unit}`, color: `color-mix(in srgb, ${color} 35%, transparent)` }, { label: `${fmtN(per * (bands - 1))} – ${fmtN(max)}${unit}`, color }, ...(hotAbove != null ? [{ label: `> ${fmtN(hotAbove)}${unit}`, color: hotColor }] : [])]}>
      <div ref={ref} onPointerLeave={() => setTip(null)}>
        <svg width={w} height={height + 22} role="img" aria-label={title}>
          <rect x={0} y={0} width={w} height={height} rx={8} fill="none" stroke={GRID} />
          {values.map((v, i) => {
            const hot = hotAbove != null && v > hotAbove
            const c = hot ? hotColor : color
            return Array.from({ length: bands }, (_, b) => {
              const part = Math.min(per, Math.max(0, v - b * per))
              if (part <= 0) return null
              const hh = (part / per) * height
              return <rect key={`${i}-${b}`} x={i * bw} y={height - hh} width={bw + 0.6} height={hh} style={{ fill: c, opacity: 0.32 + 0.68 * ((b + 1) / bands) * 0.9 }} />
            })
          })}
          {values.map((v, i) => (
            <rect key={`h${i}`} className="mgc__hit" x={i * bw} y={0} width={bw} height={height} fill="transparent" tabIndex={onPick ? 0 : -1}
              onPointerMove={(e) => { const r = ptIn(e.currentTarget.ownerSVGElement as SVGSVGElement, e); setTip({ x: r.x, y: r.y, content: <><b>{ax.tip(t0 + i * step)}</b> · {fmtN(v)}{unit}</> }) }}
              onClick={() => onPick?.(i)} onKeyDown={(e) => { if (e.key === 'Enter') onPick?.(i) }} />
          ))}
          <OverlayLayer t0={t0} t1={t0 + n * step} xAt={x} H={height} setTip={setTip} />
          {now != null && now >= t0 && now <= t0 + n * step && <g><line x1={x(now)} x2={x(now)} y1={-4} y2={height} style={{ stroke: 'var(--text-primary)' }} strokeWidth={2} /><text x={x(now)} y={height + 18} textAnchor="middle" fontSize={14} fontWeight={800} style={{ fill: 'var(--text-primary)' }}>●</text></g>}
          {ticks.map((tm) => <text key={tm} x={x(tm)} y={height + 18} textAnchor="middle" fontSize={14} style={{ fill: INK }}>{ax.label(tm)}</text>)}
        </svg>
        <ChartTip tip={tip} w={w} />
      </div>
    </ChartFrame>
  )
}

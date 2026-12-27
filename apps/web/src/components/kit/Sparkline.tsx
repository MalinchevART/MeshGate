/* Sparkline — малка линия на тенденция (SVG, без зависимости). Цветът е токен (следва палитрата)
 * или стабилният цвят на обект: <Sparkline values={[…]} entity={{kind:'gateway', id}} />. */
import { entityColor } from '../../core/colors'
import type { EntityKind } from '../../core/colors'

export interface SparklineProps {
  values: number[]
  width?: number
  height?: number
  color?: string
  entity?: { kind: EntityKind; id: string }
  fill?: boolean
  label?: string
}

export default function Sparkline({ values, width = 120, height = 32, color, entity, fill = true, label }: SparklineProps) {
  const c = color ?? (entity ? entityColor(entity.kind, entity.id) : 'var(--accent-primary)')
  const v = values.filter((x) => Number.isFinite(x))
  if (v.length < 2) {
    return <svg className="kit-spark" width={width} height={height} role="img" aria-label={label ?? ''}><line x1="0" x2={width} y1={height - 2} y2={height - 2} stroke="var(--chart-grid)" strokeDasharray="3 3" /></svg>
  }
  const min = Math.min(...v), max = Math.max(...v), span = max - min || 1
  const pad = 2
  const pts = v.map((y, i) => [pad + (i * (width - 2 * pad)) / (v.length - 1), height - pad - ((y - min) / span) * (height - 2 * pad)])
  const line = pts.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`).join(' ')
  const area = `${line} L${pts[pts.length - 1][0].toFixed(1)} ${height} L${pts[0][0].toFixed(1)} ${height} Z`
  const last = pts[pts.length - 1]
  return (
    <svg className="kit-spark" width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={label ?? ''}>
      {fill && <path d={area} fill={c} opacity="0.15" />}
      <path d={line} fill="none" stroke={c} strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={last[0]} cy={last[1]} r="2.6" fill={c} />
    </svg>
  )
}

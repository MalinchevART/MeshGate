/* Денонощие като пръстен от 24 сектора (роза): дължината на сектора = обем в този час от денонощието (събрани по дни).
 * Показва ритъма — кога мрежата е най-жива. Текущият час е очертан. Клик върху сектор → onPick(час). */
import { ptIn } from '../../../core/zoom'
import { useState } from 'react'
import { t } from '../../../i18n'
import { ChartFrame, ChartTip, GRID, INK, fmtN, useW } from './base'
import type { TipState } from './base'

export default function RadialHours({ title, sentence, values, color = 'var(--accent-primary)', hotColor = 'var(--status-warning)', nowHour, unit = '', size = 300, onPick }: {
  title: string; sentence: string; values: number[] /* 24 */; color?: string; hotColor?: string; nowHour?: number; unit?: string; size?: number; onPick?: (h: number) => void
}) {
  const [ref, w0] = useW(size)
  const [tip, setTip] = useState<TipState | null>(null)
  const S = Math.min(size, w0)
  const c = S / 2, r0 = S * 0.2, r1 = S * 0.46
  const max = Math.max(1, ...values)
  const peak = values.indexOf(Math.max(...values))
  const arc = (a0: number, a1: number, ra: number, rb: number) => {
    const p = (a: number, r: number) => [c + r * Math.sin(a), c - r * Math.cos(a)]
    const [x0, y0] = p(a0, rb), [x1, y1] = p(a1, rb), [x2, y2] = p(a1, ra), [x3, y3] = p(a0, ra)
    return `M${x0},${y0}A${rb},${rb} 0 0 1 ${x1},${y1}L${x2},${y2}A${ra},${ra} 0 0 0 ${x3},${y3}Z`
  }
  return (
    <ChartFrame title={title} sentence={sentence} legend={[{ label: t('chart.peak_hour'), color: hotColor }, { label: t('chart.other_hours'), color }]}>
      <div ref={ref} style={{ display: 'grid', placeItems: 'center' }} onPointerLeave={() => setTip(null)}>
        <svg width={S} height={S} role="img" aria-label={title}>
          <circle cx={c} cy={c} r={r0} fill="none" stroke={GRID} /><circle cx={c} cy={c} r={r1} fill="none" stroke={GRID} strokeDasharray="3 5" />
          {values.slice(0, 24).map((v, h) => {
            const a0 = (h / 24) * Math.PI * 2 + 0.012, a1 = ((h + 1) / 24) * Math.PI * 2 - 0.012
            const rb = r0 + (v / max) * (r1 - r0)
            return <path key={h} className="mgc__hit" d={arc(a0, a1, r0 + 2, Math.max(r0 + 4, rb))} style={{ fill: h === peak ? hotColor : color, opacity: 0.45 + 0.55 * (v / max), stroke: h === nowHour ? 'var(--text-primary)' : 'none', strokeWidth: 2.5 }}
              tabIndex={onPick ? 0 : -1} onClick={() => onPick?.(h)} onKeyDown={(e) => { if (e.key === 'Enter') onPick?.(h) }}
              onPointerMove={(e) => { const r = ptIn(e.currentTarget.ownerSVGElement as SVGSVGElement, e); setTip({ x: r.x, y: r.y, content: <><b>{String(h).padStart(2, '0')}:00</b> · {fmtN(v)}{unit}</> }) }} />
          })}
          {[0, 6, 12, 18].map((h) => { const a = (h / 24) * Math.PI * 2, rr = r1 + 16; return <text key={h} x={c + rr * Math.sin(a)} y={c - rr * Math.cos(a) + 5} textAnchor="middle" fontSize={14} fontWeight={700} style={{ fill: INK }}>{String(h).padStart(2, '0')}</text> })}
          <text x={c} y={c - 2} textAnchor="middle" fontSize={22} fontWeight={850} style={{ fill: 'var(--text-primary)' }}>{String(peak).padStart(2, '0')}:00</text>
          <text x={c} y={c + 18} textAnchor="middle" fontSize={14} style={{ fill: INK }}>{t('chart.peak')}</text>
        </svg>
        <ChartTip tip={tip} w={S} />
      </div>
    </ChartFrame>
  )
}

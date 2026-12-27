/* Манометър с ясен праг: дъгата е на зони „добре / внимание / лошо“; стрелката е стойността. Не е сиво — цветът казва кое е лошо.
 * `higherIsWorse` (по подразбиране): по-голяма стойност = по-лошо. Праговете са в същите единици като value (напр. %). */
import { useEffect, useState } from 'react'
import { t } from '../../../i18n'
import { ChartFrame, INK, useW } from './base'

export default function Gauge({ title, sentence, value, warnAt, badAt, max = 100, unit = '%', higherIsWorse = true, size = 280, onClick, label, ghost }: {
  title: string; sentence: string; value: number | null; warnAt: number; badAt: number; max?: number; unit?: string; higherIsWorse?: boolean; size?: number; onClick?: () => void; label?: string
  /** Е1ж: сянка — къде е била стрелката преди час */
  ghost?: number | null
}) {
  const [ref, w0] = useW(size)
  const W = Math.min(size, w0), cx = W / 2, cy = W * 0.54, R = W * 0.42, th = Math.max(14, W * 0.09)
  const ang = (v: number) => Math.PI * (1 - Math.min(max, Math.max(0, v)) / max)
  const pt = (v: number, r: number) => [cx + r * Math.cos(ang(v)), cy - r * Math.sin(ang(v))]
  const seg = (a: number, b: number) => { const [x0, y0] = pt(a, R), [x1, y1] = pt(b, R); return `M${x0},${y0}A${R},${R} 0 0 1 ${x1},${y1}` }
  const good = 'var(--status-success)', warn = 'var(--status-warning)', bad = 'var(--status-danger)'
  const zones = higherIsWorse ? [[0, warnAt, good], [warnAt, badAt, warn], [badAt, max, bad]] as const : [[0, badAt, bad], [badAt, warnAt, warn], [warnAt, max, good]] as const
  const state = value == null ? 'none' : higherIsWorse ? (value >= badAt ? 'bad' : value >= warnAt ? 'warn' : 'good') : (value <= badAt ? 'bad' : value <= warnAt ? 'warn' : 'good')
  const col = state === 'bad' ? bad : state === 'warn' ? warn : state === 'good' ? good : INK
  const word = state === 'bad' ? t('chart.bad') : state === 'warn' ? t('chart.warn') : state === 'good' ? t('chart.good') : '—'
  // Е1ж: стрелката е с пружина (влиза от 0 и прелива с лек отскок); в червеното трепери
  const [shownV, setShownV] = useState(0)
  useEffect(() => { const r = requestAnimationFrame(() => setShownV(value ?? 0)); return () => cancelAnimationFrame(r) }, [value])
  const deg = -180 * (1 - Math.min(max, Math.max(0, shownV)) / max)
  const L = R - th * 1.6
  const fmt = (v: number) => `${Math.round(v)}${unit}`
  return (
    <ChartFrame title={title} sentence={sentence} legend={[{ label: t('chart.good'), color: good, note: t(higherIsWorse ? 'chart.up_to' : 'chart.above', { v: fmt(warnAt) }) }, { label: t('chart.warn'), color: warn }, { label: t('chart.bad'), color: bad, note: t(higherIsWorse ? 'chart.above' : 'chart.below', { v: fmt(badAt) }) }]}>
      <div ref={ref} style={{ display: 'grid', placeItems: 'center' }}>
        <svg width={W} height={Math.max(W * 0.84, cy + 48 + Math.round(W * 0.09))} role="img" aria-label={`${title}: ${value == null ? '—' : fmt(value)} (${word})`} className={onClick ? 'mgc__hit' : undefined} onClick={onClick} tabIndex={onClick ? 0 : -1} onKeyDown={(e) => { if (e.key === 'Enter') onClick?.() }}>
          {zones.map(([a, b, c], i) => <path key={i} d={seg(a, b)} fill="none" style={{ stroke: c, opacity: state === 'none' ? 0.3 : 0.9 }} strokeWidth={th} />)}
          {ghost != null && value != null && Math.abs(ghost - value) >= 0.5 && (() => {
            const gd = -180 * (1 - Math.min(max, Math.max(0, ghost)) / max)
            return <g className="mgc-ghost" style={{ transform: `rotate(${gd}deg)`, transformOrigin: `${cx}px ${cy}px` }}><title>{t('chart.ghost', { v: fmt(ghost) })}</title>
              <line x1={cx} y1={cy} x2={cx + L} y2={cy} style={{ stroke: 'var(--text-muted)' }} strokeWidth={8} strokeLinecap="round" opacity={0.35} strokeDasharray="2 6" /></g>
          })()}
          {value != null && <><g className="mgc-needle" style={{ transform: `rotate(${deg}deg)`, transformOrigin: `${cx}px ${cy}px` }}><g className={state === 'bad' ? 'mgc-tremble' : undefined}><line x1={cx} y1={cy} x2={cx + L} y2={cy} style={{ stroke: 'var(--text-primary)' }} strokeWidth={4} strokeLinecap="round" /></g></g><circle cx={cx} cy={cy} r={8} style={{ fill: 'var(--text-primary)' }} /></>}
          <text x={cx} y={cy + 40} textAnchor="middle" fontSize={Math.round(W * 0.15)} fontWeight={850} style={{ fill: col }}>{value == null ? '—' : fmt(value)}</text>
          <text x={cx} y={cy + 40 + Math.round(W * 0.09)} textAnchor="middle" fontSize={16} fontWeight={800} style={{ fill: col }}>{label ?? word}</text>
        </svg>
      </div>
    </ChartFrame>
  )
}

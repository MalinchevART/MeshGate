/* Пръстен на дялове (защити по спряно, зони по обем …): сектор = дял; в средата — общо и водещият; клик върху сектор → onPick(key). */
import { ptIn } from '../../../core/zoom'
import { useState } from 'react'
import { t } from '../../../i18n'
import { ChartFrame, ChartTip, INK, fmtN, useW } from './base'
import type { TipState } from './base'

export interface Slice { key: string; label: string; value: number; color: string }

export default function Donut({ title, sentence, slices, unit = '', size = 280, onPick, pulse }: {
  /** Е1ж: ключ на сектора, който пулсира сега (защитата току-що хвана пакет) */
  pulse?: string | null
  title: string; sentence: string; slices: Slice[]; unit?: string; size?: number; onPick?: (key: string) => void
}) {
  const [ref, w0] = useW(size)
  const [tip, setTip] = useState<TipState | null>(null)
  const S = Math.min(size, w0), c = S / 2, r = S * 0.36, th = S * 0.17
  const rows = slices.filter((s) => s.value > 0).sort((a, b) => b.value - a.value)
  const tot = rows.reduce((a, s) => a + s.value, 0) || 1
  let a = -Math.PI / 2
  const arcs = rows.map((s) => {
    const a0 = a, a1 = a + (s.value / tot) * Math.PI * 2 - (rows.length > 1 ? 0.025 : 0); a += (s.value / tot) * Math.PI * 2
    const big = a1 - a0 > Math.PI ? 1 : 0
    const p = (ang: number, rr: number) => `${c + rr * Math.cos(ang)},${c + rr * Math.sin(ang)}`
    return { s, d: `M${p(a0, r + th / 2)}A${r + th / 2},${r + th / 2} 0 ${big} 1 ${p(a1, r + th / 2)}L${p(a1, r - th / 2)}A${r - th / 2},${r - th / 2} 0 ${big} 0 ${p(a0, r - th / 2)}Z` }
  })
  return (
    <ChartFrame title={title} sentence={sentence} legend={rows.slice(0, 8).map((s) => ({ label: s.label, color: s.color, note: `${Math.round((s.value / tot) * 100)}%` }))}>
      <div ref={ref} style={{ display: 'grid', placeItems: 'center' }} onPointerLeave={() => setTip(null)}>
        <svg width={S} height={S} role="img" aria-label={title}>
          {arcs.map(({ s, d }) => (
            <path key={s.key} d={d} className={`mgc__hit${pulse === s.key ? ' mgc-pulse' : ''}`} style={{ fill: s.color }} tabIndex={onPick ? 0 : -1} onClick={() => onPick?.(s.key)} onKeyDown={(e) => { if (e.key === 'Enter') onPick?.(s.key) }}
              onPointerMove={(e) => { const b = ptIn(e.currentTarget.ownerSVGElement as SVGSVGElement, e); setTip({ x: b.x, y: b.y, content: <><b>{s.label}</b> · {fmtN(s.value)}{unit} · {Math.round((s.value / tot) * 100)}%</> }) }} />
          ))}
          <text x={c} y={c + 4} textAnchor="middle" fontSize={Math.round(S * 0.11)} fontWeight={850} style={{ fill: 'var(--text-primary)' }}>{fmtN(tot)}</text>
          <text x={c} y={c + 26} textAnchor="middle" fontSize={14} style={{ fill: INK }}>{unit || t('chart.share')}</text>
        </svg>
        <ChartTip tip={tip} w={S} />
      </div>
    </ChartFrame>
  )
}

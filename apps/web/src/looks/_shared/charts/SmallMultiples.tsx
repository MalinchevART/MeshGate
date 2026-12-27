/* Малки множества: решетка от мини-графики (по мост или гейт), подредени по обем. Еднаква скала → оценява се сравнимо.
 * Клик върху клетка → onPick(key). */
import { t } from '../../../i18n'
import { ChartFrame, fmtN } from './base'

export interface SmItem { key: string; label: string; color: string; values: number[]; total?: number; note?: string }

export default function SmallMultiples({ title, sentence, items, unit = '', limit = 12, onPick }: {
  title: string; sentence: string; items: SmItem[]; unit?: string; limit?: number; onPick?: (key: string) => void
}) {
  const rows = [...items].map((i) => ({ ...i, total: i.total ?? i.values.reduce((a, b) => a + b, 0) })).sort((a, b) => b.total - a.total).slice(0, limit)
  const max = Math.max(1, ...rows.flatMap((r) => r.values))
  const W = 170, H = 44
  return (
    <ChartFrame title={title} sentence={sentence} legend={[{ label: t('chart.same_scale'), color: 'var(--border-default)' }]}>
      <div className="mgc-sm">
        {rows.map((r) => {
          const n = r.values.length
          const line = r.values.map((v, i) => `${i ? 'L' : 'M'}${((i / Math.max(1, n - 1)) * W).toFixed(1)},${(H - 2 - (v / max) * (H - 4)).toFixed(1)}`).join('')
          return (
            <button key={r.key} type="button" className="mgc-sm__cell" onClick={() => onPick?.(r.key)} title={`${r.label} · ${fmtN(r.total)}${unit}`}>
              <span className="mgc-sm__l"><span><i style={{ display: 'inline-block', width: 10, height: 10, borderRadius: 3, background: r.color, marginRight: 7 }} />{r.label}</span></span>
              <span className="mgc-sm__n">{fmtN(r.total)}<small>{unit}{r.note ? ` · ${r.note}` : ''}</small></span>
              <svg width="100%" height={H} viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true">
                <path d={`${line}L${W},${H}L0,${H}Z`} style={{ fill: r.color, opacity: 0.22 }} /><path d={line} fill="none" style={{ stroke: r.color }} strokeWidth={2} vectorEffect="non-scaling-stroke" />
              </svg>
            </button>
          )
        })}
      </div>
    </ChartFrame>
  )
}

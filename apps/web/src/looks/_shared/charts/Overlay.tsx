/* Маркери на промени (вертикална чертичка с подсказка какво е сменено) и сиви ивици за „дупки в данните“
 * (приемникът е бил спрян) — върху всяка времева графика. Данните идват от core/marks (една заявка за всички). */
import { ptIn } from '../../../core/zoom'
import type { ReactNode } from 'react'
import { markText, useOverlays } from '../../../core/marks'
import { t } from '../../../i18n'
import { dateTime } from '../fmt'

export default function OverlayLayer({ t0, t1, xAt, H, setTip }: {
  t0: number; t1: number; xAt: (ms: number) => number; H: number; setTip: (s: { x: number; y: number; content: ReactNode } | null) => void
}) {
  const ov = useOverlays()
  const gaps = ov.gaps.map((g) => ({ a: Date.parse(g.from), b: g.to ? Date.parse(g.to) : Date.now(), g })).filter((g) => g.b >= t0 && g.a <= t1)
  const marks = ov.marks.map((m) => ({ ms: Date.parse(m.ts), m })).filter((x) => x.ms >= t0 && x.ms <= t1)
  if (!gaps.length && !marks.length) return null
  const tipAt = (e: React.PointerEvent<SVGElement>, content: ReactNode) => {
    e.stopPropagation()
    const r = ptIn((e.currentTarget as SVGElement).ownerSVGElement as SVGSVGElement, e)
    setTip({ x: r.x, y: r.y, content })
  }
  return (
    <g className="mgc-ov">
      {gaps.map(({ a, b, g }) => {
        const x1 = xAt(Math.max(a, t0)), x2 = xAt(Math.min(b, t1))
        return <rect key={`g${g.from}`} className="mgc-ov__gap" x={x1} y={0} width={Math.max(3, x2 - x1)} height={H} onPointerMove={(e) => tipAt(e, <><b>{t('gap.title')}</b><div>{dateTime(g.from)} → {g.to ? dateTime(g.to) : t('gap.now')}</div><div>{t('gap.hint')}</div></>)} onPointerLeave={() => setTip(null)} />
      })}
      {marks.map(({ ms, m }) => {
        const x = xAt(ms)
        return (
          <g key={m.id}>
            <line className="mgc-ov__mark" x1={x} x2={x} y1={0} y2={H} />
            <path className="mgc-ov__flag" d={`M${x},0 l9,5 l-9,5 z`} />
            <rect className="mgc-ov__hit" x={x - 7} y={0} width={14} height={H} onPointerMove={(e) => tipAt(e, <><b>{markText(m)}</b><div>{dateTime(m.ts)}{m.username ? ` · ${m.username}` : ''}</div></>)} onPointerLeave={() => setTip(null)} />
          </g>)
      })}
    </g>
  )
}

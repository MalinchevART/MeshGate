/* BigNumber / KPI — голямо число с етикет, единица, тенденция и пояснение при посочване.
 * Най-важното стои горе, едро (изискване на собственика за четимост). */
import type { ReactNode } from 'react'
import { Link } from '../../core/router'
import Sparkline from './Sparkline'
import Tip from './Tip'

export interface BigNumberProps {
  label: string
  value: ReactNode
  unit?: string
  tone?: 'success' | 'warning' | 'danger' | 'info' | 'accent' | 'neutral'
  /** редица за мини-графика */
  spark?: number[]
  /** промяна спрямо преди: +3 / −2 */
  delta?: number
  /** пояснение при посочване */
  hint?: string
  /** клик → по-детайлен изглед */
  to?: string
  size?: 'md' | 'lg'
}

export default function BigNumber({ label, value, unit, tone = 'neutral', spark, delta, hint, to, size = 'md' }: BigNumberProps) {
  const body = (
    <div className={`kit-kpi kit-kpi--${tone} kit-kpi--${size}`}>
      <div className="kit-kpi__label">{label}</div>
      <div className="kit-kpi__row">
        <span className="kit-kpi__value">{value}</span>
        {unit && <span className="kit-kpi__unit">{unit}</span>}
        {delta != null && delta !== 0 && (
          <span className={`kit-kpi__delta ${delta > 0 ? 'up' : 'down'}`}>{delta > 0 ? '▲ +' : '▼ −'}{Math.abs(delta)}</span>
        )}
      </div>
      {spark && <Sparkline values={spark} width={140} height={34} />}
    </div>
  )
  const wrapped = to ? <Link to={to} className="kit-kpi__link">{body}</Link> : body
  return hint ? <Tip text={hint}><div className="kit-kpi__wrap" tabIndex={0}>{wrapped}</div></Tip> : wrapped
}

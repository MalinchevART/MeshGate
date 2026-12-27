import type { ReactNode } from 'react'
import { navigate } from '../../core/router'
import { Tip } from '../../components/kit'
import { t } from '../../i18n'
import { hoursFor, useNoc } from './store'
import { HelpQ, TileQ } from '../_shared/help'

export function Card({ title, sub, actions, children, className = '', hint, flush, id }: {
  title: ReactNode; sub?: ReactNode; actions?: ReactNode; children?: ReactNode; className?: string; hint?: string; flush?: boolean; id?: string
}) {
  const h = <h2>{title}</h2>
  return (
    <section className={`noc-card${flush ? ' noc-card--flush' : ''} ${className}`.trim()} id={id}>
      <header className="noc-card__head">
        {hint ? <span className="noc-card__ht">{h}<HelpQ text={hint} /></span> : h}
        {sub && <span className="noc-card__sub">{sub}</span>}
        {actions && <div className="noc-card__act">{actions}</div>}
      </header>
      {children}
    </section>
  )
}

export function PageTitle({ title, sub, actions }: { title: ReactNode; sub?: ReactNode; actions?: ReactNode }) {
  return <div className="noc-page-title"><h1>{title}</h1>{sub && <p>{sub}</p>}{actions && <div className="noc-card__act">{actions}</div>}</div>
}

export function Kpi({ label, value, unit, note, color = 'var(--accent-primary)', to, hint, spark, onClick }: {
  label: ReactNode; value: ReactNode; unit?: string; note?: ReactNode; color?: string; to?: string; hint?: string; spark?: ReactNode; onClick?: () => void
}) {
  const body = (
    <>
      <span className="noc-kpi__l">{label}{hint && <TileQ />}</span>
      <span className="noc-kpi__v">{value}{unit && <small>{unit}</small>}</span>
      {note && <span className="noc-kpi__n">{note}</span>}
      {spark}
      {to && <span className="noc-kpi__go">{t('noc.history')} →</span>}
    </>
  )
  const style = { ['--kc' as any]: color }
  const act = onClick ?? (to ? () => navigate(to) : undefined)
  // без действие → не е бутон (правило „не е телевизор“: ако изглежда кликаемо, прави нещо)
  const el = act
    ? <button type="button" className="noc-kpi noc-kpi--go" style={style} onClick={act}>{body}</button>
    : <div className="noc-kpi noc-kpi--static" style={style} tabIndex={hint ? 0 : undefined}>{body}</div>
  return hint ? <Tip text={hint} more={to}>{el}</Tip> : el
}

/** „приблизително“ — панелите с почасово API показват часовете, които наистина покриват */
export function HoursBadge() {
  const s = useNoc()
  const h = hoursFor(s)
  return <Tip text={t('noc.hours_hint')}><span className="noc-chip" tabIndex={0}>≈ {h} {t('noc.h')}</span></Tip>
}

/** Число, което е линк към историята си (правило 8: клик → по-подробен изглед) */
export function Fig({ to, children, hint, className = '' }: { to: string; children: ReactNode; hint?: string; className?: string }) {
  return <Tip text={hint ?? t('noc.fig_hint')} more={to}><a className={`noc-fig ${className}`.trim()} href={to} onClick={(e) => { if (e.metaKey || e.ctrlKey || e.shiftKey) return; e.preventDefault(); e.stopPropagation(); navigate(to) }}>{children}</a></Tip>
}

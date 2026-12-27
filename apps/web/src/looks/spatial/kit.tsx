/* Малки общи части на облика „Пространствен“. Цветове само през токени. */
import type { ReactNode } from 'react'
import { Tip } from '../../components/kit'
import { entityColor } from '../../core/colors'
import { navigate } from '../../core/router'
import { getLang, t } from '../../i18n'
import { DIRECT } from './data'
import { TileQ } from '../_shared/help'   // видимото „?“ при hint — както в NOC

export const lineColor = (key: string) => (key === DIRECT ? 'var(--text-muted)' : entityColor('bridge', key))
export const lineName = (b: { direct: boolean; name: string }) => (b.direct ? t('sp.direct') : b.name)

export function num(n: number | null | undefined): string {
  if (n == null || Number.isNaN(n)) return '—'
  const a = Math.abs(n)
  const loc = getLang() === 'bg' ? 'bg-BG' : 'en-GB'
  if (a >= 1e6) return `${(n / 1e6).toLocaleString(loc, { maximumFractionDigits: 1 })}${t('sp.u.m')}`
  if (a >= 1e4) return `${(n / 1e3).toLocaleString(loc, { maximumFractionDigits: 1 })}${t('sp.u.k')}`
  return n.toLocaleString(loc)
}
export const pct = (v: number | null | undefined, d = 0) => (v == null ? '—' : `${(v * 100).toFixed(d)}%`)
export function ago(iso: string | null | undefined): string {
  if (!iso) return '—'
  const s = Math.max(0, (Date.now() - Date.parse(iso)) / 1000)
  if (s < 90) return t('sp.ago.s', { n: Math.round(s) })
  if (s < 5400) return t('sp.ago.m', { n: Math.round(s / 60) })
  if (s < 129600) return t('sp.ago.h', { n: Math.round(s / 3600) })
  return t('sp.ago.d', { n: Math.round(s / 86400) })
}
export { hhmm, hhmmss } from '../_shared/fmt'

export function SpPanel({ title, sub, actions, children, className = '', hint, id, flush }: {
  title?: ReactNode; sub?: ReactNode; actions?: ReactNode; children?: ReactNode; className?: string; hint?: string; id?: string; flush?: boolean
}) {
  const h = title ? <h2>{title}</h2> : null
  return (
    <section className={`sp-panel${flush ? ' sp-panel--flush' : ''} ${className}`.trim()} id={id}>
      {(title || actions) && (
        <header className="sp-panel__head">
          {h && (hint ? <Tip text={hint}><span tabIndex={0} className="sp-hint">{h}<TileQ /></span></Tip> : h)}
          {sub && <span className="sp-panel__sub">{sub}</span>}
          {actions && <div className="sp-panel__act">{actions}</div>}
        </header>
      )}
      {children}
    </section>
  )
}

export function PageHead({ kicker, title, sub, actions }: { kicker?: ReactNode; title: ReactNode; sub?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="sp-head">
      <div>{kicker && <div className="sp-kicker">{kicker}</div>}<h1>{title}</h1>{sub && <p>{sub}</p>}</div>
      {actions && <div className="sp-head__act">{actions}</div>}
    </div>
  )
}

export function Kpi({ label, value, unit, note, color = 'var(--accent-primary)', to, hint, onClick, active, spark }: {
  label: ReactNode; value: ReactNode; unit?: string; note?: ReactNode; color?: string; to?: string; hint?: string; onClick?: () => void; active?: boolean; spark?: number[]
}) {
  const mx = spark ? Math.max(1, ...spark) : 1
  const act = onClick ?? (to ? () => navigate(to) : undefined)
  const Root: any = act ? 'button' : 'div'   // без действие → не е бутон и няма „ръчица“
  const el = (
    <Root {...(act ? { type: 'button', onClick: act } : { tabIndex: hint ? 0 : undefined })} className={`sp-kpi${active ? ' on' : ''}${act ? '' : ' sp-kpi--static'}`} style={{ ['--c' as any]: color }}>
      <span className="sp-kpi__l">{label}{hint && <TileQ />}</span>
      <span className="sp-kpi__v">{value}{unit && <small>{unit}</small>}</span>
      {note && <span className="sp-kpi__n">{note}</span>}
      {to && !onClick && <span className="sp-kpi__go" aria-hidden="true">{t('sp2.history')} →</span>}
      {spark && spark.length > 1 && (
        <svg className="sp-kpi__s" viewBox={`0 0 ${spark.length * 6} 28`} preserveAspectRatio="none" aria-hidden="true">
          {spark.map((v, i) => <rect key={i} x={i * 6 + 1} width={4} y={28 - (v / mx) * 26} height={(v / mx) * 26 + 0.5} rx={1} />)}
        </svg>
      )}
    </Root>
  )
  return hint ? <Tip text={hint} more={to}>{el}</Tip> : el
}

export const Empty = ({ children }: { children: ReactNode }) => <div className="sp-empty">{children}</div>
export const Pill = ({ children, tone = '', title }: { children: ReactNode; tone?: string; title?: string }) => <span className={`sp-pill${tone ? ` sp-pill--${tone}` : ''}`} title={title}>{children}</span>

/** кръгче с цвят на линия + име */
export function LineDot({ k, name, size = 14 }: { k: string; name: string; size?: number }) {
  return <span className="sp-linedot"><i style={{ background: lineColor(k), width: size, height: size }} />{name}</span>
}

/** кратко име на спирка: „София — Витоша“ → „Витоша“ (пълното е в подсказката) */
export function shortName(name: string | null | undefined, max = 16): string {
  name = name ?? ''
  const parts = name.split(/\s+[—–-]\s+/)
  const s = parts.length > 1 ? parts[parts.length - 1] : name
  return s.length > max ? `${s.slice(0, max - 1)}…` : s
}

/** чип на мост: цвят на линията + име (без UUID), клик → картата на моста */
export function BridgeChip({ id, name, detail }: { id: string; name: string; detail?: ReactNode }) {
  const col = lineColor(id)
  const go = () => navigate(id === DIRECT ? '/gateways?bridge=direct' : `/bridges/${id}`)
  return (
    <span className="sp-bchip" style={{ ['--c' as any]: col }} role="link" tabIndex={0} onClick={(e) => { e.stopPropagation(); go() }} onKeyDown={(e) => { if (e.key === 'Enter') go() }}>
      <i />{id === DIRECT ? t('sp.direct') : name}{detail && <small>{detail}</small>}
    </span>
  )
}

/** число-линк към историята си (идея 2 от арбитъра): голямо число + подпис + „история →“ */
export function Fig({ value, label, to, color = 'var(--accent-primary)', note, hint }: { value: ReactNode; label: ReactNode; to: string; color?: string; note?: ReactNode; hint?: string }) {
  const el = (
    <button type="button" className="sp-fig" style={{ ['--c' as any]: color }} onClick={() => navigate(to)}>
      <b>{value}</b><span>{label}{hint && <TileQ />}</span>{note && <em>{note}</em>}<small>{t('sp2.history')} →</small>
    </button>
  )
  return hint ? <Tip text={hint} more={to}>{el}</Tip> : el
}

/** хлебни трохи за смисловия мащаб */
export function Crumbs({ items }: { items: { label: ReactNode; onClick?: () => void }[] }) {
  return (
    <nav className="sp-crumbs" aria-label={t('sp2.crumbs')}>
      {items.map((x, i) => (
        <span key={i}>{i > 0 && <b aria-hidden="true">›</b>}{x.onClick && i < items.length - 1 ? <button type="button" onClick={x.onClick}>{x.label}</button> : <em>{x.label}</em>}</span>
      ))}
    </nav>
  )
}

/** цвят на зона — един и същ навсякъде (карта на зоните, потоци, метро, табло): мост → цветът на линията му */
export function zoneColor(z: string): string {
  if (z.startsWith('bridge:')) return z === 'bridge:*' ? 'var(--text-secondary, var(--text-muted))' : lineColor(z.slice(7))
  if (z === 'core') return 'var(--accent-primary)'
  return entityColor('zone', z)
}
/** име на зона — мостовете с името си, не с ID */
export function zoneName(z: string, bridgeNames: Record<string, string>): string {
  if (z.startsWith('bridge:')) return z === 'bridge:*' ? t('sp.zones.any_bridge') : `${t('sp2.line')} ${bridgeNames[z.slice(7)] ?? z.slice(7, 13)}`
  return t(`noc.zone.${z}`)
}

/* Метро: денят е линия с 24 спирки, месецът — линия с 30; защитите са бариери. Същите данни като в NOC, своя рисунка. */
import type { HistDraw } from '../_shared/dash/blocks'
import { byMonth } from '../_shared/dash/calc'
import { kfmt } from '../_shared/fmt'
import { getLang, t } from '../../i18n'
import { useWidth } from './useSize'

/** Денонощието: размерът на спирката е трафикът, най-силният час е запълнен, „сега“ мига. */
export function DayLine({ vals, t0, step, hot }: { vals: number[]; t0: number; step: number; hot: number }) {
  const [ref, W0] = useWidth<HTMLDivElement>(400), W = W0 || 700, n = vals.length, mx = Math.max(1, ...vals), X = (i: number) => 26 + (i * (W - 52)) / Math.max(1, n - 1), y = 62, top = vals.indexOf(Math.max(...vals)), thin = W / n < 34
  return (
    <div ref={ref}><svg width={W} height={126} role="img" aria-label={t('noc.d.rhythm.title')}>
      <path d={`M${X(0)} ${y}H${X(n - 1)}`} stroke="var(--accent-primary)" strokeWidth={9} strokeLinecap="round" />
      {vals.map((v, i) => { const r = 4 + Math.min(20, (W / n) * .46 - 3) * Math.sqrt(v / mx), h = new Date(t0 + i * step).getHours(), big = v > hot && v > 0, now = i === n - 1; return (
        <g key={i} className={now ? 'dl-now' : undefined}><title>{`${String(h).padStart(2, '0')}:00 · ${v.toLocaleString()}`}</title><circle cx={X(i)} cy={y} r={v ? r : 4} fill={big ? 'var(--status-danger)' : 'var(--bg-surface, #fff)'} stroke={v ? 'var(--text-primary)' : 'var(--text-muted)'} strokeWidth={3.5} />
          {(i === top && v > 0) && <text x={X(i)} y={20} textAnchor="middle" className="dl-b">{kfmt(v)}</text>}{(!thin || h % 3 === 0) && <text x={X(i)} y={112} textAnchor="middle" className="db-ax">{now ? t('db.now') : String(h).padStart(2, '0')}</text>}</g>) })}
    </svg></div>)
}

/** Месецът: ден = спирка; скъсана линия = bridge е бил DOWN; червеното отдолу е колко е спряно. */
export function MonthLine({ pts: raw, prev, bucket, tip, open, can }: HistDraw) {
  const [ref, W0] = useWidth<HTMLDivElement>(500), W = W0 || 900, year = raw.length > 60, pts = year ? byMonth(raw) as typeof raw : raw
  const n = pts.length, mx = Math.max(1, ...pts.map((p) => p.packets)), mb = Math.max(1, ...pts.map((p) => p.blocked ?? 0)), X = (i: number) => 30 + (i * (W - 60)) / Math.max(1, n - 1), rm = Math.min(24, (W / n) * .46), y = 58
  const lab = (s: string) => { const d = new Date(s); return bucket === 'hour' ? String(d.getHours()).padStart(2, '0') : year ? d.toLocaleDateString(getLang() === 'bg' ? 'bg-BG' : 'en-GB', { month: 'short', timeZone: 'UTC' }) : `${d.getUTCDate()}.${String(d.getUTCMonth() + 1).padStart(2, '0')}` }
  return (
    <div ref={ref}><svg width={W} height={year ? 118 : 146} role="img" aria-label={t('hist.title')} onPointerLeave={() => tip(null)}>
      {pts.slice(1).map((p, i) => { const cut = !!p.down || !p.packets || !pts[i].packets; return <path key={p.t} d={`M${X(i)} ${y}H${X(i + 1)}`} stroke={p.down ? 'var(--status-danger)' : 'var(--accent-primary)'} strokeWidth={cut ? 4 : 9} strokeDasharray={cut ? '3 7' : undefined} opacity={p.packets || p.down ? 1 : .35} /> })}
      {pts.map((p, i) => { const go = !year && can(i), r = p.packets ? 4 + (rm - 4) * Math.sqrt(p.packets / mx) : 4, pv = !year ? prev?.[i] : null; return (
        <g key={p.t} className={`db-day${go ? ' go' : ''}`} tabIndex={go ? 0 : undefined} role={go ? 'button' : undefined} aria-label={`${lab(p.t)}: ${p.packets}`} onPointerEnter={() => { if (!year) tip(i) }} onFocus={() => { if (!year) tip(i) }} onClick={() => { if (!year) open(i) }} onKeyDown={(e) => { if (e.key === 'Enter' && !year) open(i) }}>
          <title>{`${lab(p.t)}: ${p.packets.toLocaleString()}`}</title><rect className="hv" x={X(i) - W / n / 2} y={0} width={W / n} height={118} fill="transparent" rx={8} />
          {pv ? <circle cx={X(i)} cy={y} r={4 + (rm - 4) * Math.sqrt(Math.min(1.6, pv / mx))} fill="none" stroke="var(--text-muted)" strokeWidth={1.6} strokeDasharray="3 4" /> : null}
          <circle cx={X(i)} cy={y} r={r} fill={p.packets === mx ? 'var(--accent-primary)' : 'var(--bg-surface, #fff)'} stroke={p.down ? 'var(--status-danger)' : p.packets ? 'var(--text-primary)' : 'var(--text-muted)'} strokeWidth={3.5} />
          {!!p.blocked && <path d={`M${X(i)} 122v${Math.max(2, (p.blocked / mb) * 22)}`} stroke="var(--status-danger)" strokeWidth={Math.min(9, (W / n) * .3)} strokeLinecap="round" />}
          {(W / n > 38 || i % 3 === 0) && <text x={X(i)} y={106} textAnchor="middle" className="db-ax">{lab(p.t)}</text>}</g>) })}
    </svg>
      <div className="sp-dim lm-leg"><span>◯ {t('db.m_size')}</span>{!year && prev?.some((x) => x) && <span>◌ {t('db.l_prev')}</span>}<span style={{ color: 'var(--status-danger)' }}>╍ {t('db.l_down')}</span>{pts.some((p) => p.blocked) && <span style={{ color: 'var(--status-danger)' }}>❙ {t('db.l_stop')}</span>}</div></div>)
}

/** Бариерите: през линията минава всичко, всяка защита сваля своя дял. */
export function Barriers({ slices, passed, total, onOpen }: { slices: { key: string; label: string; value: number; color: string }[]; passed: number; total: number; onOpen: () => void }) {
  const [ref, W0] = useWidth<HTMLDivElement>(260), W = W0 || 520, S = slices.filter((s) => s.value > 0).slice(0, 5), y = 40, X = (i: number) => W * .16 + ((i + .5) * (W * .66)) / Math.max(1, S.length)
  return (
    <div ref={ref}><svg width={W} height={132} role="button" tabIndex={0} aria-label={t('db.bar')} style={{ cursor: 'pointer' }} onClick={onOpen} onKeyDown={(e) => { if (e.key === 'Enter') onOpen() }}>
      <path d={`M10 ${y}H${W - 26}`} stroke="var(--status-success)" strokeWidth={11} strokeLinecap="round" /><path d={`M${W - 30} ${y - 13}l20 13l-20 13z`} fill="var(--status-success)" />
      <text x={8} y={16} className="dl-b">{kfmt(total)} {t('db.in')}</text><text x={W - 8} y={16} textAnchor="end" className="dl-b">{kfmt(passed)} {t('db.out')}</text>
      {S.map((s, i) => <g key={s.key}><title>{`${s.label}: ${s.value.toLocaleString()}`}</title><path d={`M${X(i)} ${y}v32`} stroke={s.color} strokeWidth={5} /><circle cx={X(i)} cy={y} r={11} fill="var(--bg-surface, #fff)" stroke={s.color} strokeWidth={5} /><text x={X(i)} y={90} textAnchor="middle" className="dl-b">{kfmt(s.value)}</text><text x={X(i)} y={i % 2 ? 126 : 108} textAnchor="middle" className="db-ax">{s.label}</text></g>)}
    </svg></div>)
}

/** Седмицата: седем спирки, по-голямата е по-натовареният ден. */
export function WeekStops({ v }: { v: number[] }) {
  const mx = Math.max(1, ...v), top = v.indexOf(Math.max(...v))
  return <svg viewBox="0 0 280 62" width="100%" height={62} role="img" aria-label={t('db.f_wd')}><path d="M20 24H260" stroke="var(--accent-primary)" strokeWidth={6} strokeLinecap="round" />{v.map((x, i) => <g key={i}><title>{Math.round(x).toLocaleString()}</title><circle cx={i * 40 + 20} cy={24} r={4 + 13 * Math.sqrt(x / mx)} fill={i === top && x ? 'var(--accent-primary)' : 'var(--bg-surface, #fff)'} stroke="var(--text-primary)" strokeWidth={3} /><text x={i * 40 + 20} y={59} textAnchor="middle" className="db-ax">{t(`db.wd${i}`)}</text></g>)}</svg>
}

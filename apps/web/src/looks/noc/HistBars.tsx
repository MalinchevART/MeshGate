/* NOC: историята като стълбове по дни; отдолу спрените; пунктир = предишните 30 дни; червен знак = bridge е бил DOWN. */
import type { HistDraw } from '../_shared/dash/blocks'
import { trend } from '../_shared/dash/calc'
import { useSize } from '../_shared/pano/util'
import { kfmt } from '../_shared/fmt'
import { getLang, t } from '../../i18n'

export default function HistBars({ pts, prev, bucket, tip, open, can }: HistDraw) {
  const [ref, sz] = useSize<HTMLDivElement>(300), W = sz.w || 900, L = 48, HA = 200, HB = 34, n = pts.length, bw = (W - L) / n
  const mx = Math.max(1, ...pts.map((p) => p.packets), ...(prev ?? []).map((p) => p ?? 0)), mb = Math.max(1, ...pts.map((p) => p.blocked ?? 0)), y = (v: number) => HA - (v / mx) * (HA - 16), full = pts.slice(0, -1).filter((p) => p.packets > 0), avg = full.length ? full.reduce((a, p) => a + p.packets, 0) / full.length : 0
  const every = Math.max(1, Math.ceil(n / (W > 1300 ? 30 : 15))), lab = (s: string) => { const d = new Date(s); return bucket === 'hour' ? `${String(d.getHours()).padStart(2, '0')}:00` : n > 60 ? (d.getUTCDate() === 1 ? d.toLocaleDateString(getLang() === 'bg' ? 'bg-BG' : 'en-GB', { month: 'short', timeZone: 'UTC' }) : '') : `${d.getUTCDate()}.${String(d.getUTCMonth() + 1).padStart(2, '0')}` }
  const line = prev ? prev.map((p, i) => (p == null ? '' : `${i && prev[i - 1] != null ? 'L' : 'M'}${L + (i + .5) * bw} ${y(p)}`)).join('') : ''
  const tr = bucket === 'day' ? trend(pts.map((p) => p.packets)) : [], trd = tr.map((v, i) => (v == null ? '' : `${tr[i - 1] != null ? 'L' : 'M'}${L + (i + .5) * bw} ${y(v)}`)).join('')
  const stops = pts.some((p) => p.blocked)
  return (
    <div ref={ref}><svg width={W} height={HA + (stops ? HB + 6 : 0) + 24} role="img" aria-label={t('hist.title')} onPointerLeave={() => tip(null)}>
      {[.5, 1].map((f) => <g key={f}><line x1={L} x2={W} y1={y(mx * f)} y2={y(mx * f)} stroke="var(--border-default)" /><text x={L - 7} y={y(mx * f) + 5} textAnchor="end" className="db-ax">{kfmt(mx * f)}</text></g>)}
      {pts.map((p, i) => { const go = can(i), we = bucket === 'day' && [0, 6].includes(new Date(p.t).getUTCDay()); return (
        <g key={p.t} className={`db-day${go ? ' go' : ''}`} tabIndex={go ? 0 : undefined} role={go ? 'button' : undefined} aria-label={`${lab(p.t)}: ${p.packets}`} onPointerEnter={() => tip(i)} onFocus={() => tip(i)} onClick={() => open(i)} onKeyDown={(e) => { if (e.key === 'Enter') open(i) }}>
          <rect className="hv" x={L + i * bw} y={0} width={bw} height={HA + (stops ? HB + 6 : 0)} fill="transparent" />
          {p.packets > 0 ? <rect x={L + i * bw + bw * .12} y={y(p.packets)} width={bw * .76} height={HA - y(p.packets)} rx={Math.min(3, bw / 4)} fill={we ? 'color-mix(in srgb, var(--accent-primary) 62%, var(--bg-panel, #222))' : 'var(--accent-primary)'} /> : <text x={L + (i + .5) * bw} y={HA - 5} textAnchor="middle" className="db-ax">{n <= 60 ? '–' : ''}</text>}
          {!!p.blocked && <rect x={L + i * bw + bw * .12} y={HA + 6} width={bw * .76} height={Math.max(2, (p.blocked / mb) * HB)} rx={2} fill="var(--status-danger)" opacity={.8} />}
          {p.down && <path d={`M${L + (i + .5) * bw - 6} 2h12l-6 10z`} fill="var(--status-danger)" />}
          {i % every === 0 || n > 60 ? <text x={L + (i + .5) * bw} y={HA + (stops ? HB + 6 : 0) + 18} textAnchor="middle" className="db-ax">{lab(p.t)}</text> : null}
        </g>) })}
      {avg > 0 && <line x1={L} x2={W} y1={y(avg)} y2={y(avg)} stroke="var(--status-warning)" strokeWidth={1.6} strokeDasharray="2 5" pointerEvents="none" />}
      {trd && <path d={trd} fill="none" stroke="var(--bg-canvas)" strokeWidth={6} opacity={.6} pointerEvents="none" />}{trd && <path d={trd} fill="none" stroke="var(--status-warning)" strokeWidth={3} strokeLinejoin="round" pointerEvents="none" />}
      {line && <path d={line} fill="none" stroke="var(--text-primary)" strokeWidth={2} strokeDasharray="6 5" opacity={.75} pointerEvents="none" />}
    </svg>
      <div className="noc-legend"><span><i style={{ background: 'var(--accent-primary)' }} />{t('hist.layer.packets')}</span>{stops && <span><i style={{ background: 'var(--status-danger)' }} />{t('db.l_stop')}</span>}<span><i style={{ background: 'var(--status-warning)' }} />{t('db.l_avg')}</span>{trd && <span><i style={{ background: 'var(--status-warning)', height: 4 }} />{t('db.l_trend')}</span>}{line && <span><i style={{ background: 'var(--text-primary)' }} />{t('db.l_prev')}</span>}<span>▼ {t('db.l_down')}</span></div></div>)
}

/** Кой ден от седмицата е най-натоварен. */
export function WeekBars({ v }: { v: number[] }) {
  const mx = Math.max(1, ...v), top = v.indexOf(Math.max(...v))
  return <svg viewBox="0 0 280 62" width="100%" height={62} role="img" aria-label={t('db.f_wd')}>{v.map((x, i) => <g key={i}><title>{Math.round(x).toLocaleString()}</title><rect x={i * 40 + 5} y={42 - (x / mx) * 40} width={30} height={Math.max(2, (x / mx) * 40)} rx={3} fill={i === top ? 'var(--status-warning)' : 'var(--accent-primary)'} /><text x={i * 40 + 20} y={58} textAnchor="middle" className="db-ax">{t(`db.wd${i}`)}</text></g>)}</svg>
}

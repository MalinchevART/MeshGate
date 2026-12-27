/* Общи части за Администрация (NOC и Метро), пренесени от „Неон“: пръстен за оставащото време на гост, ленти на сесиите
 * по денонощието, сила на политиката на паролите. Само токени; всяко число носи подсказка. */
import { useMemo } from 'react'
import { Tip } from '../../../components/kit'
import { fmtDateTime, t } from '../../../i18n'
import { dateHhmm } from '../fmt'
import './admin.css'

export type SessRow = { id: string; username: string; created_at: string; last_seen_at: string; expires_at: string; ip: string; user_agent: string }

/** гост: пръстен с оставащото време */
export function ExpiryRing({ expiresAt, createdAt, expired }: { expiresAt: string | null; createdAt?: string | null; expired?: boolean }) {
  if (!expiresAt) return <span className="adm-dim">{t('nx2.adm.no_expiry')}</span>
  const end = new Date(expiresAt).getTime(), left = end - Date.now()
  const total = Math.max(1, end - new Date(createdAt ?? Date.now() - 7 * 864e5).getTime())
  const v = expired || left <= 0 ? 0 : Math.max(0.03, Math.min(1, left / total))
  const hrs = Math.round(left / 3600e3), r = 15, c = 2 * Math.PI * r
  const bad = expired || left <= 0 || hrs < 24
  const label = expired || left <= 0 ? t('admin.users.st_expired') : hrs >= 48 ? t('nx2.adm.days', { n: Math.round(hrs / 24) }) : t('nx2.adm.hours', { n: Math.max(0, hrs) })
  return (
    <Tip text={`${t('admin.users.expires')}: ${fmtDateTime(expiresAt)}`}>
      <span className="adm-ring" tabIndex={0}>
        <svg width="38" height="38" viewBox="0 0 38 38" aria-hidden><circle cx="19" cy="19" r={r} className="adm-ring__bg" /><circle cx="19" cy="19" r={r} className={`adm-ring__v${bad ? ' bad' : ''}`} strokeDasharray={`${v * c} ${c}`} transform="rotate(-90 19 19)" /></svg>
        <b>{label}</b>
      </span>
    </Tip>)
}

/** сесиите като ленти за последните 24 ч: една лента на потребител, по една чертичка за всяка сесия (от влизането до последното действие) */
export function SessionLanes({ list }: { list: SessRow[] }) {
  const now = Date.now(), span = 24 * 3600e3
  const by = new Map<string, SessRow[]>()
  list.forEach((s) => by.set(s.username, [...(by.get(s.username) ?? []), s]))
  const rows = [...by.entries()].sort((x, y) => y[1].length - x[1].length)
  return (
    <div className="adm-lanes">
      {rows.map(([user, ss]) => (
        <div key={user} className="adm-lane">
          <span className="adm-lane__n"><b>{user}</b><em> × {ss.length}</em></span>
          <div className="adm-lane__t">
            {ss.map((s) => {
              const a = Math.max(0, (new Date(s.created_at).getTime() - (now - span)) / span), b = Math.min(1, (new Date(s.last_seen_at).getTime() - (now - span)) / span)
              return <Tip key={s.id} text={t('adm2.lane_h', { from: dateHhmm(s.created_at), to: dateHhmm(s.last_seen_at) }) + ` · ${s.ip}`}><i tabIndex={0} style={{ left: `${a * 100}%`, width: `${Math.max(0.8, (b - a) * 100)}%` }} /></Tip>
            })}
          </div>
        </div>))}
      <div className="adm-lane adm-lane--ax"><span /><div className="adm-lane__ax"><span>−24 {t('noc.h')}</span><span>−12</span><span>{t('nx2.tm.now')}</span></div></div>
    </div>)
}

export type Policy = { min_length: number; require_upper?: boolean; require_digit?: boolean; require_symbol?: boolean; max_failures: number }
export const policyScore = (f: Policy): number => Math.min(1, (f.min_length >= 12 ? 0.35 : f.min_length >= 8 ? 0.2 : 0.05) + (f.require_upper ? 0.15 : 0) + (f.require_digit ? 0.15 : 0) + (f.require_symbol ? 0.15 : 0) + (f.max_failures > 0 ? 0.2 : 0))

/** сила на политиката: лента 0–100 % с обяснение какво я движи */
export function PolicyStrength({ f }: { f: Policy }) {
  const s = useMemo(() => policyScore(f), [f])
  const col = s > 0.7 ? 'var(--status-success)' : s > 0.4 ? 'var(--status-warning)' : 'var(--status-danger)'
  const parts: [string, boolean][] = [[t('adm2.p_len', { n: f.min_length }), f.min_length >= 8], ['A–Z', !!f.require_upper], ['0–9', !!f.require_digit], ['#$%', !!f.require_symbol], [t('adm2.p_lock'), f.max_failures > 0]]
  return (
    <Tip text={t('nx2.adm.strength_hint')}>
      <div className="adm-str" tabIndex={0}>
        <small>{t('nx2.adm.strength')}</small>
        <b style={{ color: col }}>{Math.round(s * 100)}%</b>
        <span className="adm-str__bar"><i style={{ width: `${s * 100}%`, background: col }} /></span>
        <span className="adm-str__p">{parts.map(([l, on]) => <em key={l} className={on ? 'on' : ''}>{on ? '✓' : '○'} {l}</em>)}</span>
      </div>
    </Tip>)
}

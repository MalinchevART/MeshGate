/* Превключвател „Цялата мрежа / Моята мрежа“ в горната лента (NOC и Метро). */
import { useLive } from '../../core/live'
import { setScope, useScope } from '../../core/scope'
import { Link } from '../../core/router'
import type { MonNet } from '../../core/mon'
import { t, useLang } from '../../i18n'
import './scope.css'

export default function ScopeSwitch() {
  useLang(); const s = useScope()
  return <span className="sc" role="group" aria-label={t('sc.title')} title={t('sc.h')}>{(['all', 'net'] as const).map((k) => <button key={k} type="button" className={s === k ? 'on' : ''} aria-pressed={s === k} onClick={() => setScope(k)}>{t(`sc.${k}`)}</button>)}</span>
}
/** Под горната лента: какво се вижда сега, а ако още няма мои устройства — откъде се отбелязват. */
export function ScopeNote() {
  useLang(); const s = useScope(), q = useLive<MonNet>(s === 'net' ? '/v1/monitoring/network' : null, { interval: 30_000 })
  if (s !== 'net' || !q.data) return null
  const g = q.data.groups, n = g.net ?? 0
  return <div className={`sc-note${n ? '' : ' warn'}`} role="status">{n ? t('sc.on', { g: g.mine ?? 0, m: q.data.suites?.length ?? 0, r: g.suite ?? 0 }) : t('sc.none')} {!n && <Link to="/points">{t('sc.mark')} →</Link>} <button type="button" onClick={() => setScope('all')}>{t('sc.all')}</button></div>
}

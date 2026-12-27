/* №18: „Обновяване“ в /admin/system — постоянна сесия на приемника, чакащи миграции, възраст на бекъпа,
 * „Подготви“ (бекъп + пробно прилагане на миграциите, без промяна) и дупките в данните от последните 30 дни. */
import { useState } from 'react'
import { api } from '../api'
import { useLive } from '../core/live'
import { t, useLang } from '../i18n'
import { dateTime } from '../looks/_shared/fmt'

type Status = { pending: string[]; applied: number; backup_age_s: number | null; backup_mode: 'api' | 'manual'
  session: { persistent: boolean; qos: number; expiry_s: number; session_present: boolean | null; connected_at: number | null } | null
  receiver_healthy: boolean; gaps: { from: string; to: string; reason: string; resumed: boolean | null }[]; gaps_30d: number; script: string }
type Prep = { backup: { mode: string; ok: boolean | null; file?: string; trial_restore?: string; command?: string; error?: string }
  dry_run: { name: string; ok: boolean; ms: number; error?: string }[]; ready: boolean }

function dur(ms: number): string {
  const m = Math.round(ms / 60000)
  return m < 1 ? '<1 ' + t('upg.min') : m < 120 ? `${m} ${t('upg.min')}` : `${Math.round(m / 60)} ${t('upg.h')}`
}
function age(s: number | null): string { return s == null ? t('upg.never') : t('upg.ago', { d: dur(s * 1000) }) }

export default function UpgradePanel({ canAct }: { canAct: boolean }) {
  useLang()
  const st = useLive<Status>('/v1/admin/upgrade', { interval: 15_000 })
  const [busy, setBusy] = useState(false)
  const [prep, setPrep] = useState<Prep | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const d = st.data
  if (!d) return <div className="upg">{t('hist.loading')}</div>
  async function go() {
    setBusy(true); setErr(null)
    try { const r = await api<any>('/v1/admin/upgrade/prepare', { method: 'POST' }); setPrep(r.data ?? r); void st.refresh() } catch (e: any) { setErr(e.message) } finally { setBusy(false) }
  }
  const sess = d.session
  const stale = d.backup_age_s == null || d.backup_age_s > 86400
  return (
    <div className="upg">
      <ul className="upg__facts">
        <li className={sess?.persistent && d.receiver_healthy ? 'ok' : 'warn'}><b>{t('upg.session')}</b> {sess?.persistent ? t('upg.session_on', { q: sess.qos, h: Math.round(sess.expiry_s / 3600) }) : t('upg.session_off')}
          {sess?.session_present != null && <small> · {sess.session_present ? t('upg.session_resumed') : t('upg.session_new')}</small>}</li>
        <li className={d.pending.length ? 'warn' : 'ok'}><b>{t('upg.migrations')}</b> {d.pending.length ? t('upg.pending', { n: d.pending.length }) : t('upg.none_pending', { n: d.applied })}
          {d.pending.length > 0 && <small> · {d.pending.join(', ')}</small>}</li>
        <li className={stale ? 'warn' : 'ok'}><b>{t('upg.backup')}</b> {age(d.backup_age_s)}{d.backup_mode === 'manual' && <small> · {t('upg.backup_manual')}</small>}</li>
      </ul>
      <div className="upg__act">
        {canAct && <button type="button" className="upg-btn" disabled={busy} onClick={go}>{busy ? t('upg.working') : t('upg.prepare')}</button>}
        <span className="upg__hint">{t('upg.prepare_hint')}</span>
      </div>
      {err && <p className="upg__bad">{err}</p>}
      {prep && (
        <div className={`upg__res ${prep.ready ? 'ok' : 'bad'}`} role="status">
          <b>{prep.ready ? t('upg.ready') : t('upg.not_ready')}</b>
          <div>{t('upg.backup')}: {prep.backup.mode === 'api' ? (prep.backup.ok ? `${prep.backup.file} · ${t('upg.trial')}: ${prep.backup.trial_restore ?? '—'}` : t('upg.backup_failed')) : t('upg.backup_cmd', { cmd: prep.backup.command ?? '' })}</div>
          {prep.dry_run.length === 0 ? <div>{t('upg.no_migrations')}</div>
            : <ul>{prep.dry_run.map((r) => <li key={r.name}>{r.ok ? '✔' : '✘'} <code>{r.name}</code> · {r.ms} ms{r.error ? ` — ${r.error}` : ''}</li>)}</ul>}
        </div>)}
      <p className="upg__cmd">{t('upg.run_with')} <code>{d.script}</code></p>
      <h3 className="upg__h">{t('upg.gaps_title', { n: d.gaps_30d })}</h3>
      {d.gaps.length === 0 ? <p className="upg__hint">{t('upg.gaps_none')}</p> : (
        <ul className="upg__gaps">{[...d.gaps].reverse().map((g) => (
          <li key={g.from}><span className="upg__swatch" aria-hidden="true" /> {dateTime(g.from)} → {dateTime(g.to)} <b>({dur(Date.parse(g.to) - Date.parse(g.from))})</b> · {t(`upg.reason.${g.reason}`)}
            {g.resumed != null && <small> · {g.resumed ? t('upg.caught_up') : t('upg.not_caught_up')}</small>}</li>))}</ul>)}
    </div>
  )
}

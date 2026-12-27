/* Е1 т.7 (остатък от прегледа): бекъпът в интерфейса — график, пазени архиви, проверка и пробно
 * възстановяване на всеки архив, последните архиви, „Бекъп сега“. Общ за облиците NOC и Метро. */
import { useEffect, useState } from 'react'
import { api } from '../api'
import { Tip } from './kit'
import { useToast } from './ui'
import { useLive } from '../core/live'
import { fmtDateTime, t, useLang } from '../i18n'
import { HelpQ } from '../looks/_shared/help'

type Cfg = { enabled: boolean; cron: string; keep: number; trial_restore: boolean; trial_max_mb: number }
type Bk = { mode: 'api' | 'manual'; dir?: string; command?: string; config: Cfg
  state: { last_run_at?: string; last_ok_at?: string; last_error?: string | null; last_file?: string; last_bytes?: number; trigger?: string }
  files: { file: string; bytes: number; at: string }[]; age_s: number | null; warning: string; secret_key_fingerprint: string }

const mb = (b?: number) => (b == null ? '—' : `${(b / 1048576).toFixed(1)} MB`)

export default function BackupPanel({ canAct, canRun }: { canAct: boolean; canRun: boolean }) {
  useLang()
  const toast = useToast()
  const q = useLive<Bk>('/v1/admin/backup', { interval: 60_000 })
  const [cfg, setCfg] = useState<Cfg | null>(null)
  const [busy, setBusy] = useState(false)
  const [last, setLast] = useState<any>(null)
  const d = q.data
  useEffect(() => { if (d && !cfg) setCfg(d.config) }, [d, cfg])
  if (!d) return <div className="bkp-empty">{q.error ? q.error.message : '…'}</div>
  const changed = cfg && JSON.stringify(cfg) !== JSON.stringify(d.config)
  async function save() {
    setBusy(true)
    try { const r = await api<Cfg>('/v1/admin/backup', { method: 'PUT', body: JSON.stringify(cfg) }); setCfg(r); toast.push('success', t('bkp.saved')); await q.refresh() }
    catch (e: any) { toast.push('danger', e.message) } finally { setBusy(false) }
  }
  async function now() {
    setBusy(true)
    try {
      const r = await api<any>('/v1/admin/backup', { method: 'POST' })
      setLast(r)
      toast.push(r.mode === 'api' && r.ok ? 'success' : 'warning', r.mode === 'api' ? t(r.ok ? 'bkp.done_ok' : 'bkp.done_bad') : t('bkp.manual'))
      await q.refresh()
    } catch (e: any) { toast.push('danger', e.message) } finally { setBusy(false) }
  }
  const st = d.state
  const bad = !!st.last_error
  return (
    <div className="bkp">
      <div className="bkp-row">
        <div className={`bkp-state${bad ? ' bkp-state--bad' : st.last_ok_at ? ' bkp-state--ok' : ''}`}>
          <b>{bad ? t('bkp.st_bad') : st.last_ok_at ? t('bkp.st_ok') : t('bkp.st_none')}</b>
          <span>{t('bkp.last_ok')}: {st.last_ok_at ? fmtDateTime(st.last_ok_at) : '—'}</span>
          {bad && <span className="bkp-err">⚠ {st.last_error}</span>}
          {st.last_file && <span className="bkp-dim">{st.last_file} · {mb(st.last_bytes)}</span>}
        </div>
        {canRun && <button type="button" className="noc-act noc-act--primary bkp-big" disabled={busy} onClick={() => void now()}>{t('bkp.now')}</button>}
      </div>
      {d.mode === 'manual' && <div className="bkp-warn">{t('bkp.manual_h')} <code>{d.command}</code></div>}
      {last?.mode === 'api' && (
        <div className="bkp-dim">{t('bkp.verify')}: {last.verify?.ok ? '✓' : '✗'} · {t('bkp.trial')}: {last.trial_restore?.status ?? '—'}{last.trial_restore?.detail ? ` (${last.trial_restore.detail})` : ''}</div>
      )}
      {cfg && (
        <div className="bkp-form">
          <b className="bkp-sub">{t('bkp.sched')}<HelpQ text={t('bkp.sched_h')} /></b>
          <label><input type="checkbox" checked={cfg.enabled} disabled={!canAct} onChange={(e) => setCfg({ ...cfg, enabled: e.target.checked })} /> {t('bkp.enabled')}</label>
          <label>{t('bkp.cron')}<Tip text={t('bkp.cron_h')}><input className="bkp-in" value={cfg.cron} disabled={!canAct} onChange={(e) => setCfg({ ...cfg, cron: e.target.value })} /></Tip></label>
          <label>{t('bkp.keep')}<input className="bkp-in bkp-num" type="number" min={1} max={365} value={cfg.keep} disabled={!canAct} onChange={(e) => setCfg({ ...cfg, keep: Number(e.target.value) })} /></label>
          <label><input type="checkbox" checked={cfg.trial_restore} disabled={!canAct} onChange={(e) => setCfg({ ...cfg, trial_restore: e.target.checked })} /> {t('bkp.trial_on')}<HelpQ text={t('bkp.trial_h')} /></label>
          {canAct && changed && <button type="button" className="noc-act noc-act--primary" disabled={busy} onClick={() => void save()}>{t('ui.save')}</button>}
        </div>
      )}
      <b className="bkp-sub">{t('bkp.files', { n: d.files.length })}</b>
      {d.files.length === 0 ? <div className="bkp-dim">{t('bkp.no_files')}</div> : (
        <table className="noc-table"><thead><tr><th>{t('bkp.file')}</th><th>{t('bkp.when')}</th><th className="r">{t('bkp.size')}</th></tr></thead>
          <tbody>{d.files.slice(0, 10).map((f) => <tr key={f.file}><td className="mono">{f.file}</td><td>{fmtDateTime(f.at)}</td><td className="r">{mb(f.bytes)}</td></tr>)}</tbody></table>
      )}
      <div className="bkp-dim">🔑 {t('bkp.key', { fp: d.secret_key_fingerprint })} · {d.warning}</div>
    </div>
  )
}

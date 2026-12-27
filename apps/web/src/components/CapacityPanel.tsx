import { useEffect, useState } from 'react'
import { api } from '../api'
import { t, useLang } from '../i18n'
import { useConfirm } from '../looks/_shared/admin/common'

type Cap = {
  disk: { total: number; free: number; used_pct: number | null }; db_bytes: number; growth_per_day: number; observed_days: number
  retention_days: number; days_fit: number | null; state: 'ok' | 'warn' | 'bad' | 'unknown'
  ram: { total: number | null; available: number | null; state: string }
  profile: string; profile_label: string
  profiles: Record<string, { label: string; retention: Record<string, number> }>
}
const big: React.CSSProperties = { fontSize: 'var(--fs-16)' }
const gb = (b: number | null | undefined) => (b == null ? '—' : `${(b / 1024 ** 3).toFixed(1)} GB`)
const mb = (b: number) => (b > 1024 ** 3 ? gb(b) : `${(b / 1024 ** 2).toFixed(0)} MB`)
const tone = (s: string) => (s === 'ok' ? 'var(--status-success)' : s === 'warn' ? 'var(--status-warning)' : s === 'bad' ? 'var(--status-danger)' : 'var(--text-muted)')

/** №30: плочка „Запас“ — диск, памет, колко дни история ще се поберат + профил на хоста. */
export default function CapacityPanel({ canAct }: { canAct: boolean }) {
  useLang()
  const { ask, dialog } = useConfirm()
  const [c, setC] = useState<Cap | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const load = () => api<Cap>('/v1/admin/capacity').then(setC).catch((e) => setErr(e.message))
  useEffect(() => { void load() }, [])
  const apply = async (p: string) => {
    if (!(await ask(t('cap.apply_confirm', { p: c?.profiles[p]?.label ?? p })))) return
    try { await api('/v1/admin/capacity/apply-retention', { method: 'POST', body: JSON.stringify({ profile: p }) }); setMsg(t('cap.applied')); await load() } catch (e: any) { setErr(e.message) }
  }
  if (err && !c) return <div className="error">{err}</div>
  if (!c) return <div className="empty">{t('ui.loading')}</div>
  const stats: [string, string, string][] = [
    [t('cap.days_fit'), c.days_fit == null ? '—' : t('cap.n_days', { n: c.days_fit }), tone(c.state)],
    [t('cap.disk_free'), `${gb(c.disk.free)} / ${gb(c.disk.total)}`, tone(c.disk.used_pct != null && c.disk.used_pct > 85 ? 'bad' : c.disk.used_pct != null && c.disk.used_pct > 70 ? 'warn' : 'ok')],
    [t('cap.ram'), `${gb(c.ram.available)} / ${gb(c.ram.total)}`, tone(c.ram.state)],
    [t('cap.db'), mb(c.db_bytes), 'var(--text)'],
    [t('cap.growth'), `${mb(c.growth_per_day)} ${t('cap.per_day')}`, 'var(--text)'],
  ]
  return (
    <div style={{ ...big, display: 'grid', gap: 12 }}>
      {err && <div className="error">{err}</div>}{msg && <div className="ok-box">{msg}</div>}
      <div style={{ display: 'flex', gap: 28, flexWrap: 'wrap' }}>
        {stats.map(([l, v, col]) => <div key={l}><div className="muted small">{l}</div><b style={{ fontSize: 'var(--fs-24)', color: col }}>{v}</b></div>)}
      </div>
      <div className="muted">{t('cap.need', { n: c.retention_days })} {c.state === 'bad' && <b style={{ color: tone('bad') }}>{t('cap.short')}</b>} · {t('cap.estimate', { d: c.observed_days })}</div>
      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center' }}>
        <span>{t('cap.profile')}: <b>{c.profile_label}</b></span>
        {canAct && Object.entries(c.profiles).map(([k, v]) => <button key={k} type="button" className="nav-btn" style={big} onClick={() => void apply(k)}>{t('cap.apply_ret', { p: v.label })}</button>)}
      </div>
      <div className="muted small">{t('cap.profile_hint')}</div>
      {dialog}
    </div>
  )
}

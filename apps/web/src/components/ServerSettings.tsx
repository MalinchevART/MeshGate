/* Настройки, които сървърът има отдавна, а екран нямаха (намерени с проверката „всяка промяна има екран“):
 * праговете на аномалиите, активното питане за имена, имената от публичната карта, адресът на n8n. Само администратор. */
import { useEffect, useState } from 'react'
import { api } from '../api'
import { useLive } from '../core/live'
import { t, useLang } from '../i18n'
import { useDo } from '../looks/_shared/admin/common'
import './panels.css'

const Num = ({ label, hint, v, min, max, onChange }: { label: string; hint?: string; v: number | string; min?: number; max?: number; onChange: (s: string) => void }) => (
  <label className="mgp__f">{label}<input type="number" step="any" min={min} max={max} value={v} onChange={(e) => onChange(e.target.value)} />{hint && <small>{hint}</small>}</label>)

/* ---- прагове на аномалиите ---- */
type Thr = { effective: Record<string, any>; defaults: Record<string, number>; bounds: Record<string, { min: number; max: number }>; kinds: string[] }
export function AnomalyThresholds() {
  useLang()
  const run = useDo()
  const q = useLive<Thr>('/v1/analytics/thresholds')
  const [f, setF] = useState<Record<string, string>>({})
  const [off, setOff] = useState<string[]>([])
  const [all, setAll] = useState(false)
  const d = q.data
  useEffect(() => { if (d) { setF(Object.fromEntries(Object.keys(d.bounds).map((k) => [k, String(d.effective[k])]))); setOff(d.effective.disabled ?? []) } }, [d])
  if (!d) return <p className="mgp__hint">{q.error ? String(q.error.message ?? q.error) : '…'}</p>
  const bad = Object.keys(d.bounds).filter((k) => { const n = Number(f[k]); return f[k] === '' || !Number.isFinite(n) || n < d.bounds[k].min || n > d.bounds[k].max })
  const put = async (values: object) => { if (await run(() => api('/v1/analytics/thresholds', { method: 'PUT', body: JSON.stringify({ values }) }), t('sp.saved'))) await q.refresh() }
  const save = () => put({ ...Object.fromEntries(Object.keys(d.bounds).filter((k) => Number(f[k]) !== d.defaults[k]).map((k) => [k, Number(f[k])])), ...(off.length ? { disabled: off } : {}) })
  const MAIN = ['flood_min_pkts', 'silent_n_times', 'silent_min_gap_s', 'noisy_warn_mult', 'noisy_stop_mult', 'quiet_s']
  const keys = all ? Object.keys(d.bounds) : MAIN.filter((k) => d.bounds[k])
  return (
    <div className="mgp">
      <p className="mgp__hint">{t('srv.an_hint')}</p>
      <div className="mgp__row"><b>{t('srv.an_kinds')}</b><span className="mgp__chips">{d.kinds.map((k) => { const on = !off.includes(k); return <button key={k} type="button" aria-pressed={on} className={`mgp__chip${on ? ' on' : ''}`} onClick={() => setOff(on ? [...off, k] : off.filter((x) => x !== k))}>{on ? '✓ ' : ''}{t(`sp2.kind.${k}`)}</button> })}</span></div>
      <div className="mgp__form">{keys.map((k) => <Num key={k} label={t(`srv.an.${k}`)} v={f[k] ?? ''} min={d.bounds[k].min} max={d.bounds[k].max} hint={`${t('srv.range', { a: d.bounds[k].min, b: d.bounds[k].max, d: d.defaults[k] })}${bad.includes(k) ? ` · ${t('srv.out')}` : ''}`} onChange={(s) => setF({ ...f, [k]: s })} />)}</div>
      <div className="mgp__row">
        <button type="button" className="mgp__btn mgp__btn--go" disabled={bad.length > 0} onClick={() => void save()}>{t('ui.save')}</button>
        <button type="button" className="mgp__btn" onClick={() => void put({})}>{t('srv.defaults')}</button>
        <button type="button" className="mgp__btn" onClick={() => setAll(!all)}>{all ? t('srv.less') : t('srv.more', { n: Object.keys(d.bounds).length })}</button>
      </div>
    </div>
  )
}

/* ---- имена от публичната карта ---- */
type Mn = { settings: { enabled: boolean; host: string; port: number; region: string; username: string; password_set: boolean }; state: string; last_error: string | null; counters: { received: number; new_names: number } }
export function MapNamesPanel() {
  useLang()
  const run = useDo()
  const q = useLive<Mn>('/v1/settings/map-names', { interval: 10_000 })
  const [s, setS] = useState<Mn['settings'] | null>(null)
  const [pw, setPw] = useState('')
  useEffect(() => { if (q.data) setS((x) => x ?? q.data!.settings) }, [q.data])
  if (!s || !q.data) return <p className="mgp__hint">{q.error ? String(q.error.message ?? q.error) : '…'}</p>
  const save = async () => { if (await run(() => api('/v1/settings/map-names', { method: 'PUT', body: JSON.stringify({ enabled: s.enabled, host: s.host.trim(), port: Number(s.port), region: s.region.trim(), username: s.username, ...(pw ? { password: pw } : {}) }) }), t('sp.saved'))) { setPw(''); await q.refresh() } }
  return (
    <div className="mgp">
      <p className="mgp__hint">{t('srv.mn_hint')}</p>
      <label className="mgp__check"><input type="checkbox" checked={s.enabled} onChange={(e) => setS({ ...s, enabled: e.target.checked })} /><span>{t('srv.mn_on')}</span></label>
      <div className="mgp__form">
        <label className="mgp__f">{t('brc.host')}<input value={s.host} onChange={(e) => setS({ ...s, host: e.target.value })} /></label>
        <Num label={t('brc.port')} v={s.port} min={1} max={65535} onChange={(x) => setS({ ...s, port: Number(x) })} />
        <label className="mgp__f">{t('srv.mn_region')}<input value={s.region} onChange={(e) => setS({ ...s, region: e.target.value })} /></label>
        <label className="mgp__f">{t('brc.user')}<input autoComplete="off" value={s.username} onChange={(e) => setS({ ...s, username: e.target.value })} /></label>
        <label className="mgp__f">{t('brc.pass')}<input type="password" autoComplete="new-password" value={pw} placeholder={s.password_set ? t('srv.mn_keep') : ''} onChange={(e) => setPw(e.target.value)} /></label>
      </div>
      <p className={q.data.state === 'error' ? 'mgp__bad' : 'mgp__hint'}>{t(`srv.mn_st.${q.data.state}`)}{q.data.last_error ? `: ${q.data.last_error}` : ''} · {t('srv.mn_cnt', { a: q.data.counters.received, b: q.data.counters.new_names })}</p>
      <div className="mgp__row"><button type="button" className="mgp__btn mgp__btn--go" onClick={() => void save()}>{t('ui.save')}</button></div>
    </div>
  )
}

/* ---- адресът на n8n ---- */
export function N8nSettings() {
  useLang()
  const run = useDo()
  const q = useLive<{ enabled: boolean; url: string }>('/v1/integrations/n8n/status')
  const [s, setS] = useState<{ enabled: boolean; url: string } | null>(null)
  useEffect(() => { if (q.data) setS({ enabled: q.data.enabled, url: q.data.url }) }, [q.data])
  if (!s) return <p className="mgp__hint">{q.error ? String(q.error.message ?? q.error) : '…'}</p>
  return (
    <div className="mgp">
      <label className="mgp__check"><input type="checkbox" checked={s.enabled} onChange={(e) => setS({ ...s, enabled: e.target.checked })} /><span>{t('srv.n8_on')}</span></label>
      <label className="mgp__f">{t('srv.n8_url')}<input value={s.url} onChange={(e) => setS({ ...s, url: e.target.value })} /><small>{t('srv.n8_url_h')}</small></label>
      <div className="mgp__row"><button type="button" className="mgp__btn mgp__btn--go" onClick={() => void run(() => api('/v1/integrations/n8n/settings', { method: 'PUT', body: JSON.stringify({ enabled: s.enabled, url: s.url.trim() }) }), t('sp.saved')).then(() => q.refresh())}>{t('ui.save')}</button></div>
    </div>
  )
}

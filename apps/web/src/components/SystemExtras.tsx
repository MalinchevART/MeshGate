/* Настройки на системата, пренесени от старата „Система“ и „Профили“ (за да няма страница, която ги няма в двата облика):
 * прагове на критичните събития, геозони, PSK по канал и шаблони на конфигурация (версии + прилагане с потвърждение).
 * Общи за NOC и Метро; само токени, текст 15–16 px. */
import { useEffect, useState } from 'react'
import { api } from '../api'
import { navigate } from '../core/router'
import { t, useT } from '../i18n'
import { useToast } from './ui'

const box: React.CSSProperties = { width: '100%', fontSize: 'var(--fs-15, 15px)', lineHeight: 1.5 }
const grid: React.CSSProperties = { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: 12, margin: '10px 0' }
const inp: React.CSSProperties = { fontSize: 'var(--fs-15, 15px)', padding: '6px 8px', width: '100%', boxSizing: 'border-box' }
const btn: React.CSSProperties = { fontSize: 'var(--fs-15, 15px)', padding: '6px 14px' }
const tbl: React.CSSProperties = { width: '100%', fontSize: 'var(--fs-15, 15px)' }

/* ---- прагове на критичните събития ---- */
type Thr = { battery_pct: number; deadletter_24h: number; silence_hours: number }
export function ThresholdsPanel({ canAct }: { canAct: boolean }) {
  useT()
  const toast = useToast()
  const [thr, setThr] = useState<Thr | null>(null)
  useEffect(() => { api<any>('/v1/critical-events/settings/thresholds').then((r) => setThr(r.effective ?? r)).catch(() => undefined) }, [])
  if (!thr) return <p style={box}>…</p>
  const save = async () => {
    try {
      await api('/v1/critical-events/settings/thresholds', { method: 'PUT', body: JSON.stringify({ battery_pct: Number(thr.battery_pct), deadletter_24h: Number(thr.deadletter_24h), silence_hours: Number(thr.silence_hours) }) })
      toast.push('success', t('sx.thr_saved'))
    } catch (e: any) { toast.push('danger', String(e?.message ?? e)) }
  }
  return (
    <div style={box}>
      <p>{t('sx.thr_hint')}</p>
      <div style={grid}>
        <label>{t('sx.thr_battery')}<input type="number" min={0} max={100} style={inp} disabled={!canAct} value={thr.battery_pct} onChange={(e) => setThr({ ...thr, battery_pct: Number(e.target.value) })} /></label>
        <label>{t('sx.thr_dead')}<input type="number" min={1} max={1000} style={inp} disabled={!canAct} value={thr.deadletter_24h} onChange={(e) => setThr({ ...thr, deadletter_24h: Number(e.target.value) })} /></label>
        <label>{t('sx.thr_silence')}<input type="number" min={0.5} max={720} step={0.5} style={inp} disabled={!canAct} value={thr.silence_hours} onChange={(e) => setThr({ ...thr, silence_hours: Number(e.target.value) })} /></label>
      </div>
      {canAct && <button type="button" style={btn} onClick={() => void save()}>{t('ui.save')}</button>}{' '}
      <button type="button" style={btn} onClick={() => navigate('/monitor#events')}>{t('hlt.see')} →</button>
    </div>
  )
}

/* ---- геозони ---- */
type Zone = { name: string; node: string; lat: number; lng: number; radius_m: number }
export function GeofencePanel({ canAct }: { canAct: boolean }) {
  useT()
  const toast = useToast()
  const [zones, setZones] = useState<Zone[] | null>(null)
  const [z, setZ] = useState<Zone>({ name: '', node: '*', lat: 42.6975, lng: 23.3242, radius_m: 1000 })
  const load = () => api<{ zones: Zone[] }>('/v1/system/geofence').then((r) => setZones(r.zones ?? [])).catch(() => setZones([]))
  useEffect(() => { void load() }, [])
  const save = async (next: Zone[]) => {
    try { await api('/v1/system/geofence', { method: 'PUT', body: JSON.stringify({ zones: next }) }); toast.push('success', t('sx.geo_saved')); await load() } catch (e: any) { toast.push('danger', String(e?.message ?? e)) }
  }
  return (
    <div style={box}>
      <p>{t('sx.geo_hint')}</p>
      {zones && zones.length > 0 && (
        <table style={tbl}>
          <thead><tr><th>{t('sx.geo_name')}</th><th>{t('sx.geo_node')}</th><th>{t('sx.geo_center')}</th><th>{t('sx.geo_radius')}</th><th /></tr></thead>
          <tbody>{zones.map((zz, i) => (
            <tr key={i}><td>{zz.name}</td><td className="mono">{zz.node === '*' ? t('sx.geo_all') : zz.node}</td><td className="mono">{zz.lat.toFixed(4)}, {zz.lng.toFixed(4)}</td><td className="mono">{zz.radius_m} {t('sx.m')}</td>
              <td>{canAct && <button type="button" style={btn} aria-label={t('sx.remove')} onClick={() => void save(zones.filter((_, j) => j !== i))}>✕</button>}</td></tr>))}</tbody>
        </table>
      )}
      {canAct && (
        <>
          <div style={grid}>
            <label>{t('sx.geo_name')}<input style={inp} value={z.name} onChange={(e) => setZ({ ...z, name: e.target.value })} /></label>
            <label>{t('sx.geo_node_h')}<input style={inp} value={z.node} onChange={(e) => setZ({ ...z, node: e.target.value })} /></label>
            <label>lat<input type="number" step={0.0001} style={inp} value={z.lat} onChange={(e) => setZ({ ...z, lat: Number(e.target.value) })} /></label>
            <label>lng<input type="number" step={0.0001} style={inp} value={z.lng} onChange={(e) => setZ({ ...z, lng: Number(e.target.value) })} /></label>
            <label>{t('sx.geo_radius')} ({t('sx.m')})<input type="number" min={10} style={inp} value={z.radius_m} onChange={(e) => setZ({ ...z, radius_m: Number(e.target.value) })} /></label>
          </div>
          <button type="button" style={btn} disabled={!z.name} onClick={() => { void save([...(zones ?? []), z]); setZ({ ...z, name: '' }) }}>+ {t('sx.geo_add')}</button>
        </>
      )}
    </div>
  )
}

/* ---- PSK по канал (стойностите не се показват след запис) ---- */
type ChMeta = { length: number; one_byte: boolean }
export function ChannelPskPanel({ canAct }: { canAct: boolean }) {
  useT()
  const toast = useToast()
  const [channels, setChannels] = useState<Record<string, ChMeta> | null>(null)
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [nw, setNw] = useState({ ch: '', key: '' })
  const load = () => api<{ channels: Record<string, ChMeta> }>('/v1/system/psk').then((r) => setChannels(r.channels ?? {})).catch(() => setChannels({}))
  useEffect(() => { void load() }, [])
  const save = async () => {
    const payload: Record<string, string | null> = {}
    for (const [ch, v] of Object.entries(drafts)) payload[ch] = v.trim() || null
    if (nw.ch.trim() && nw.key.trim()) payload[nw.ch.trim()] = nw.key.trim()
    if (!Object.keys(payload).length) { toast.push('info', t('sx.psk_none')); return }
    try { await api('/v1/system/psk', { method: 'PUT', body: JSON.stringify({ channels: payload }) }); setDrafts({}); setNw({ ch: '', key: '' }); toast.push('success', t('sx.psk_saved')); await load() } catch (e: any) { toast.push('danger', String(e?.message ?? e)) }
  }
  return (
    <div style={box}>
      <p>{t('sx.psk_hint')}</p>
      {channels && Object.keys(channels).length > 0 && (
        <table style={tbl}>
          <thead><tr><th>{t('sx.psk_channel')}</th><th>{t('sx.psk_key')}</th></tr></thead>
          <tbody>{Object.entries(channels).map(([ch, m]) => <tr key={ch}><td className="mono">{ch}</td><td>{m.one_byte ? t('sx.psk_short') : t('sx.psk_len', { n: m.length })}</td></tr>)}</tbody>
        </table>
      )}
      {canAct && (
        <>
          <div style={grid}>
            <label>{t('sx.psk_channel')}<input style={inp} value={nw.ch} placeholder="LongFast" onChange={(e) => setNw({ ...nw, ch: e.target.value })} /></label>
            <label>PSK (base64)<input style={inp} value={nw.key} placeholder="AQ==" onChange={(e) => setNw({ ...nw, key: e.target.value })} /></label>
            <label>{t('sx.psk_change')}
              <select style={inp} value="" onChange={(e) => e.target.value && setDrafts({ ...drafts, [e.target.value]: drafts[e.target.value] ?? '' })}>
                <option value="">—</option>{Object.keys(channels ?? {}).map((ch) => <option key={ch} value={ch}>{ch}</option>)}
              </select></label>
            {Object.entries(drafts).map(([ch, v]) => <label key={ch}>{t('sx.psk_new_for', { ch })}<input style={inp} value={v} placeholder={t('sx.psk_remove_ph')} onChange={(e) => setDrafts({ ...drafts, [ch]: e.target.value })} /></label>)}
          </div>
          <button type="button" style={btn} onClick={() => void save()}>{t('sx.psk_save')}</button>
        </>
      )}
    </div>
  )
}

/* ---- шаблони на конфигурация ---- */
type Profile = { id: string; name: string; description: string; current_version: number }
type Version = { version: number; spec: any; created_at: string }
export function TemplatesPanel({ canAct }: { canAct: boolean }) {
  useT()
  const toast = useToast()
  const [list, setList] = useState<Profile[] | null>(null)
  const [sel, setSel] = useState<Profile | null>(null)
  const [vers, setVers] = useState<Version[] | null>(null)
  const [risk, setRisk] = useState<{ name: string; version: number; diff: any } | null>(null)
  useEffect(() => { api<Profile[]>('/v1/profiles').then(setList).catch(() => setList([])) }, [])
  const open = async (p: Profile) => { setSel(p); setVers(await api<Version[]>(`/v1/profiles/${p.name}/versions`).catch(() => [])) }
  const apply = async (name: string, version: number, confirmRisky = false) => {
    try {
      const r = await api<any>(`/v1/profiles/${name}/apply`, { method: 'POST', body: JSON.stringify({ version, confirm_risky: confirmRisky }) })
      if (r.requires_confirmation) setRisk({ name, version, diff: r.diff })
      else { toast.push('success', t('sx.tpl_applied', { name: String(r.applied) })); setRisk(null); if (sel) await open(sel) }
    } catch (e: any) { toast.push('danger', String(e?.message ?? e)) }
  }
  return (
    <div style={box}>
      <p>{t('sx.tpl_hint')}</p>
      {!list ? <p>…</p> : (
        <table style={tbl}>
          <thead><tr><th>{t('sx.tpl_name')}</th><th>{t('sx.tpl_desc')}</th><th>{t('sx.tpl_ver')}</th><th /></tr></thead>
          <tbody>{list.map((p) => <tr key={p.id}><td className="mono">{p.name}</td><td>{p.description}</td><td>v{p.current_version}</td><td><button type="button" style={btn} onClick={() => void open(p)}>{t('sx.tpl_versions')}</button></td></tr>)}</tbody>
        </table>
      )}
      {sel && vers && (
        <>
          <h3>{t('sx.tpl_versions_of', { name: sel.name })}</h3>
          <table style={tbl}>
            <thead><tr><th>{t('sx.tpl_ver')}</th><th>{t('sx.tpl_ret_raw')}</th><th>{t('sx.tpl_ret_ev')}</th><th>{t('sx.tpl_out')}</th><th /></tr></thead>
            <tbody>{vers.map((v) => (
              <tr key={v.version}><td>v{v.version}</td><td>{v.spec.retention_packets_raw} {t('sx.days')}</td><td>{v.spec.retention_events} {t('sx.days')}</td>
                <td><span style={{ color: v.spec.bridge_outbound_enabled ? 'var(--status-danger)' : 'var(--status-success)' }}>{v.spec.bridge_outbound_enabled ? t('sx.tpl_on') : t('sx.tpl_off')}</span></td>
                <td>{canAct && <button type="button" style={btn} onClick={() => void apply(sel.name, v.version)}>{t('sx.tpl_apply')}</button>}</td></tr>))}</tbody>
          </table>
          <p style={{ color: 'var(--text-muted)' }}>{t('sx.tpl_note')}</p>
        </>
      )}
      {risk && (
        <div role="alertdialog" style={{ border: '2px solid var(--status-danger)', padding: 14, margin: '12px 0', background: 'var(--bg-surface)' }}>
          <h3 style={{ marginTop: 0 }}>{t('sx.tpl_risk_title')}</h3>
          <p>{t('sx.tpl_risk_body', { name: risk.name, v: risk.version })}</p>
          <pre className="mono small">{JSON.stringify(risk.diff, null, 2)}</pre>
          <button type="button" style={btn} onClick={() => setRisk(null)}>{t('ui.cancel')}</button>{' '}
          <button type="button" style={btn} onClick={() => void apply(risk.name, risk.version, true)}>{t('sx.tpl_risk_go')}</button>
        </div>
      )}
    </div>
  )
}

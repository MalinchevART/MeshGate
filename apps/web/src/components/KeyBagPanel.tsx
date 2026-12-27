import { useEffect, useState } from 'react'
import { api } from '../api'
import { t, useT } from '../i18n'
import { useToast } from './ui'

type KeyRow = { name: string; note: string; mask: string; length: number; opened: number; key?: string }
type Data = {
  keys: KeyRow[]
  channels: { channel: string; key: string; opened: number }[]
  default_enabled: boolean
  stats: { attempts?: number; opened?: number; channels_opened_by_bag?: number; closed_channels?: number }
  try_limit: number
  closed_minutes: number
}

/* Торба с ключове: обща за двата облика (NOC и Метро).
 * Големи шрифтове и пълна ширина — по желание на собственика. */
const big = { fontSize: 18, lineHeight: 1.6 } as const
const inp = { fontSize: 18, padding: '8px 10px', width: '100%', boxSizing: 'border-box' } as const

export default function KeyBagPanel() {
  useT()
  const toast = useToast()
  const [d, setD] = useState<Data | null>(null)
  const [nw, setNw] = useState({ name: '', key: '', note: '' })

  const load = () => api<Data>('/v1/system/psk-keys').then(setD).catch(() => undefined)
  useEffect(() => { void load(); const i = setInterval(() => void load(), 15000); return () => clearInterval(i) }, [])
  if (!d) return <p style={big}>…</p>

  async function save(next: Data, withNew = false) {
    const keys = next.keys.map((k) => ({ name: k.name, key: k.key || null, note: k.note }))
    if (withNew && nw.name.trim() && nw.key.trim()) keys.push({ name: nw.name.trim(), key: nw.key.trim(), note: nw.note })
    try {
      await api('/v1/system/psk-keys', { method: 'PUT', body: JSON.stringify({
        keys, default_enabled: next.default_enabled, try_limit: next.try_limit, closed_minutes: next.closed_minutes }) })
      toast.push('success', t('kb.saved'))
      setNw({ name: '', key: '', note: '' })
      await load()
    } catch (e: any) { toast.push('danger', String(e?.message ?? e)) }
  }
  const s = d.stats
  return (
    <div style={{ width: '100%', ...big }}>
      <p>{t('kb.hint')}</p>
      <p className="muted">{t('kb.stats', { attempts: s.attempts ?? 0, opened: s.opened ?? 0,
        bag: s.channels_opened_by_bag ?? 0, closed: s.closed_channels ?? 0 })}</p>
      <label style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
        <input type="checkbox" style={{ width: 22, height: 22 }} checked={d.default_enabled}
               onChange={(e) => void save({ ...d, default_enabled: e.target.checked })} />
        {t('kb.factory')}
      </label>
      <div style={{ display: 'flex', gap: 24, flexWrap: 'wrap', margin: '12px 0' }}>
        <label>{t('kb.limit')}<input type="number" min={1} max={64} style={inp} value={d.try_limit}
          onChange={(e) => setD({ ...d, try_limit: Number(e.target.value) || 8 })} /></label>
        <label>{t('kb.minutes')}<input type="number" min={0} max={1440} style={inp} value={d.closed_minutes}
          onChange={(e) => setD({ ...d, closed_minutes: Number(e.target.value) })} /></label>
      </div>

      <h3>{t('kb.add_title')}</h3>
      {d.keys.length === 0 ? <p className="muted">{t('kb.keys_empty')}</p> : (
        <table style={{ width: '100%', ...big }}>
          <thead><tr><th>{t('kb.name')}</th><th>{t('kb.key')}</th><th>{t('kb.length')}</th><th>{t('kb.note')}</th><th>{t('kb.opened')}</th><th /></tr></thead>
          <tbody>{d.keys.map((k) => (
            <tr key={k.name}>
              <td>{k.name}</td><td className="mono">{k.mask}</td><td>{t('kb.bytes', { n: k.length })}</td>
              <td>{k.note}</td><td>{k.opened}</td>
              <td><button type="button" style={{ fontSize: 16 }}
                onClick={() => void save({ ...d, keys: d.keys.filter((x) => x.name !== k.name) })}>{t('kb.remove')}</button></td>
            </tr>))}</tbody>
        </table>
      )}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 12, margin: '12px 0' }}>
        <label>{t('kb.name')}<input style={inp} value={nw.name} onChange={(e) => setNw({ ...nw, name: e.target.value })} /></label>
        <label>{t('kb.key')}<input style={inp} value={nw.key} placeholder={t('kb.key_ph')} onChange={(e) => setNw({ ...nw, key: e.target.value })} /></label>
        <label>{t('kb.note')}<input style={inp} value={nw.note} onChange={(e) => setNw({ ...nw, note: e.target.value })} /></label>
      </div>
      <button type="button" style={{ fontSize: 18, padding: '8px 18px' }} onClick={() => void save(d, true)}>{t('kb.save')}</button>

      <h3 style={{ marginTop: 24 }}>{t('kb.map_title')}</h3>
      {d.channels.length === 0 ? <p className="muted">{t('kb.map_empty')}</p> : (
        <table style={{ width: '100%', ...big }}>
          <thead><tr><th>{t('kb.channel')}</th><th>{t('kb.used_key')}</th><th>{t('kb.opened')}</th></tr></thead>
          <tbody>{d.channels.map((c) => (
            <tr key={c.channel}><td className="mono">{c.channel}</td><td>{c.key}</td><td>{c.opened}</td></tr>))}</tbody>
        </table>
      )}
    </div>
  )
}

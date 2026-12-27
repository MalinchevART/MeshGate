import { useState } from 'react'
import { api } from '../api'
import { t, useLang } from '../i18n'
import { useConfirm } from '../looks/_shared/admin/common'

type Diff = { added: string[]; changed: { key: string; fields: string[] }[]; same: number; only_here: string[] }
type Prev = { sections: Record<string, Diff>; totals: { added: number; changed: number }; note: string }
const big: React.CSSProperties = { fontSize: 'var(--fs-16)' }

/** №29: пакет настройки (без данни, без тайни) — износ, преглед на разликите, внос (admin). */
export default function SettingsPackPanel({ canAct }: { canAct: boolean }) {
  useLang()
  const { ask, dialog } = useConfirm()
  const [pack, setPack] = useState<any>(null)
  const [fname, setFname] = useState('')
  const [prev, setPrev] = useState<Prev | null>(null)
  const [en, setEn] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)

  const exportPack = async () => {
    setErr(null)
    try {
      const p = await api<any>('/v1/profiles/settings-pack/export')
      const a = document.createElement('a')
      a.href = URL.createObjectURL(new Blob([JSON.stringify(p, null, 2)], { type: 'application/json' }))
      a.download = `meshgate-settings-${new Date().toISOString().slice(0, 10)}.json`
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 2000)
    } catch (e: any) { setErr(e.message) }
  }
  const pick = async (f: File | undefined) => {
    setPrev(null); setMsg(null); setErr(null); setPack(null)
    if (!f) return
    try {
      const p = JSON.parse(await f.text())
      setPack(p); setFname(f.name)
      setPrev(await api<Prev>('/v1/profiles/settings-pack/preview', { method: 'POST', body: JSON.stringify({ pack: p }) }))
    } catch (e: any) { setErr(e.message) }
  }
  const doImport = async () => {
    if (!(await ask(t('spk.confirm')))) return
    try {
      await api('/v1/profiles/settings-pack/import', { method: 'POST', body: JSON.stringify({ pack, apply_enabled: en }) })
      setMsg(t('spk.done')); setPrev(null); setPack(null)
    } catch (e: any) { setErr(e.message) }
  }
  return (
    <div style={{ ...big, display: 'grid', gap: 12, padding: '4px 0' }}>
      <p className="muted" style={{ margin: 0 }}>{t('spk.hint')}</p>
      {err && <div className="error">{err}</div>}
      {msg && <div className="ok-box">{msg}</div>}
      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center' }}>
        <button type="button" className="nav-btn" style={big} onClick={exportPack} disabled={!canAct}>⬇ {t('spk.export')}</button>
        <label className="nav-btn" style={{ ...big, cursor: canAct ? 'pointer' : 'not-allowed' }}>
          ⬆ {t('spk.pick')}
          <input type="file" accept="application/json,.json" style={{ display: 'none' }} disabled={!canAct} onChange={(e) => void pick(e.target.files?.[0])} />
        </label>
        {fname && <span className="mono">{fname}</span>}
      </div>
      {prev && (
        <div style={{ display: 'grid', gap: 8 }}>
          <b>{t('spk.preview', { a: prev.totals.added, c: prev.totals.changed })}</b>
          <table style={big}>
            <thead><tr><th>{t('spk.section')}</th><th>{t('spk.added')}</th><th>{t('spk.changed')}</th><th>{t('spk.same')}</th><th>{t('spk.only_here')}</th></tr></thead>
            <tbody>{Object.entries(prev.sections).map(([k, d]) => (
              <tr key={k}>
                <td><b>{t(`spk.s.${k}`)}</b></td>
                <td title={d.added.join(', ')}>{d.added.length}</td>
                <td title={d.changed.map((c) => `${c.key}: ${c.fields.join(', ')}`).join('\n')}>{d.changed.length}</td>
                <td>{d.same}</td><td>{d.only_here.length}</td>
              </tr>))}</tbody>
          </table>
          {Object.entries(prev.sections).flatMap(([k, d]) => d.changed.map((c) => <div key={`${k}${c.key}`} className="muted small">{t(`spk.s.${k}`)} · <b>{c.key}</b>: {c.fields.join(', ')}</div>))}
          <div className="muted">{t('spk.rules')}</div>
          <label><input type="checkbox" checked={en} onChange={(e) => setEn(e.target.checked)} /> {t('spk.apply_enabled')}</label>
          <div><button type="button" className="nav-btn danger" style={big} onClick={doImport} disabled={!canAct || prev.totals.added + prev.totals.changed === 0}>{t('spk.import')}</button></div>
        </div>
      )}
      {dialog}
    </div>
  )
}

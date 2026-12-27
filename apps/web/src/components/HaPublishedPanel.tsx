import { copyText } from '../core/copy'
import { useEffect, useState } from 'react'
import { api } from '../api'
import { t, useLang } from '../i18n'

type Pub = { enabled: boolean; allow_resume: boolean; node_sensors: string[]
  gate: { id: string; component: string; name: string | null; state: string; topic: string; command_topic: string | null }[] }
type Bp = { id: string; name: string; yaml: string }
const big: React.CSSProperties = { fontSize: 'var(--fs-16)' }

/** №21: „Какво публикуваме“ — обектите на самия Гейт за Home Assistant + готови blueprints. */
export default function HaPublishedPanel({ canAct }: { canAct: boolean }) {
  useLang()
  const [p, setP] = useState<Pub | null>(null)
  const [bps, setBps] = useState<Bp[]>([])
  const [open, setOpen] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [copied, setCopied] = useState<string | null>(null)
  const load = () => api<Pub>('/v1/home-assistant/published').then(setP).catch((e) => setErr(e.message))
  useEffect(() => { void load(); api<Bp[]>('/v1/home-assistant/blueprints').then(setBps).catch(() => {}) }, [])
  const copy = async (b: Bp) => { if (await copyText(b.yaml)) { setCopied(b.id); setTimeout(() => setCopied(null), 1500) } else setOpen(b.id) }
  if (!p) return err ? <div className="error">{err}</div> : <div className="empty">{t('ui.loading')}</div>
  return (
    <div style={{ ...big, display: 'grid', gap: 14 }}>
      {err && <div className="error">{err}</div>}
      <div className="muted">{t('hap.intro')}</div>
      <div>
        <h3 style={{ ...big, margin: '0 0 6px' }}>{t('hap.gate')}</h3>
        {p.gate.length === 0 ? <div className="empty">{p.enabled ? t('hap.wait') : t('hap.off')}</div> : (
          <table style={big}>
            <thead><tr><th>{t('hap.entity')}</th><th>{t('hap.kind')}</th><th>{t('hap.state')}</th><th>{t('hap.topic')}</th></tr></thead>
            <tbody>{p.gate.map((g) => (
              <tr key={g.id}><td><b>{g.name ?? g.id}</b></td><td>{t(`hap.k.${g.component}`)}</td><td className="mono">{g.state}</td>
                <td className="mono small">{g.topic}{g.command_topic ? ` · ${g.command_topic}` : ''}</td></tr>))}</tbody>
          </table>)}
      </div>
      <div className="muted small">{t('hap.nodes', { s: p.node_sensors.join(', ') })}</div>
      <div>
        <h3 style={{ ...big, margin: '0 0 6px' }}>{t('hap.blueprints')}</h3>
        <div className="muted small" style={{ marginBottom: 6 }}>{t('hap.bp_hint')}</div>
        <div style={{ display: 'grid', gap: 8 }}>
          {bps.map((b) => (
            <div key={b.id}>
              <b>{b.name}</b>{' '}
              <button type="button" className="nav-btn" style={big} onClick={() => void copy(b)}>{copied === b.id ? t('ui.copied') : t('ui.copy')}</button>{' '}
              <button type="button" className="nav-btn" style={big} onClick={() => setOpen(open === b.id ? null : b.id)}>{open === b.id ? t('ui.close') : t('hap.show')}</button>
              {open === b.id && <pre className="mono small" style={{ whiteSpace: 'pre-wrap', margin: '6px 0 0' }}>{b.yaml}</pre>}
            </div>))}
        </div>
      </div>
    </div>
  )
}

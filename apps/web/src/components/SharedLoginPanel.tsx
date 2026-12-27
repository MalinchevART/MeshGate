import { CopyButton } from './kit'
import { useState } from 'react'
import { api } from '../api'
import { t, useLang } from '../i18n'

type Keys = { products: { aud: string; key: string }[]; ttl_max_s: number; accepting_foreign_tickets: boolean }
const big: React.CSSProperties = { fontSize: 'var(--fs-16)' }
const NAMES: Record<string, string> = { 'control-center': 'N&M Control Center', meshcontrol: 'MeshControl', mesheye: 'MeshEye', vigito: 'Vigito', grafana: 'Grafana' }

/** №35 (ADR-014): общ вход — ключове на продуктите и проба на билета (admin). */
export default function SharedLoginPanel({ canAct }: { canAct: boolean }) {
  useLang()
  const [k, setK] = useState<Keys | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const show = async () => { try { setK(await api<Keys>('/v1/auth/ticket/keys')); setErr(null) } catch (e: any) { setErr(e.message) } }
  const test = async (aud: string, key: string) => {
    try {
      const r = await api<{ ticket: string }>('/v1/auth/ticket', { method: 'POST', body: JSON.stringify({ aud, ttl: 30 }) })
      const v = await fetch('/api/v1/auth/ticket/verify', { method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json', 'X-Product-Key': key }, body: JSON.stringify({ ticket: r.ticket, aud }) })
      setMsg(v.ok ? t('sl.test_ok', { p: NAMES[aud] ?? aud }) : t('sl.test_bad')); setErr(null)
    } catch (e: any) { setErr(e.message) }
  }
  return (
    <div style={{ ...big, display: 'grid', gap: 10 }}>
      <p className="muted" style={{ margin: 0 }}>{t('sl.hint')}</p>
      <div className="tag">{t('sl.status')}</div>
      {err && <div className="error">{err}</div>}{msg && <div className="ok-box">{msg}</div>}
      {!k ? <div><button type="button" className="nav-btn" style={big} disabled={!canAct} onClick={() => void show()}>{t('sl.show_keys')}</button></div> : (
        <table style={big}>
          <thead><tr><th>{t('sl.product')}</th><th>{t('sl.key')}</th><th></th></tr></thead>
          <tbody>{k.products.map((p) => (
            <tr key={p.aud}><td><b>{NAMES[p.aud] ?? p.aud}</b></td><td className="mono small" style={{ wordBreak: 'break-all' }}>{p.key}</td>
              <td><CopyButton text={p.key} style={big} />{' '}
                <button type="button" className="nav-btn" style={big} onClick={() => void test(p.aud, p.key)}>{t('sl.test')}</button></td></tr>))}</tbody>
        </table>)}
    </div>
  )
}

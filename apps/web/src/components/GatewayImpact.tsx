/* Вълна 1 №24: „Какво губим без този гейт" — възли и канали, чути САМО от него (24 ч / 7 д).
 * Общ компонент: бутон + прозорец; ползва се в профила на гейта във всички облици. */
import { useEffect, useState } from 'react'
import { api } from '../api'
import { t, useT } from '../i18n'
import { Modal } from './ui'
import { NodeProfileDrawer } from './NodeProfile'
import { NodeLabelText } from '../components/kit'

type Impact = {
  gateway: { id: string }
  totals: { packets: number; via_this_gateway: number; nodes: number }
  lose: {
    packets: number; packets_pct: number | null; nodes: number; channels: number
    node_list: { node: string; name: string | null; packets: number }[]
    channel_list: { channel: string; packets: number }[]
  }
}

const fmt = (n: number) => n.toLocaleString()
const big: React.CSSProperties = { fontSize: 'var(--fs-24)', fontWeight: 700 }

export function GatewayImpactButton({ gatewayId, className = 'nav-btn' }: { gatewayId: string; className?: string }) {
  useT()
  const [open, setOpen] = useState(false)
  return (
    <>
      <button type="button" className={className} title={t('gwi.hint')} onClick={() => setOpen(true)}>{t('gwi.button')}</button>
      {open && <GatewayImpactModal gatewayId={gatewayId} onClose={() => setOpen(false)} />}
    </>
  )
}

export function GatewayImpactModal({ gatewayId, onClose }: { gatewayId: string; onClose: () => void }) {
  useT()
  const [hours, setHours] = useState(24)
  const [d, setD] = useState<Impact | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [node, setNode] = useState<string | null>(null)
  useEffect(() => {
    setD(null); setErr(null)
    api<Impact>(`/v1/analytics/gateway-impact/${encodeURIComponent(gatewayId)}?hours=${hours}`).then(setD).catch((e) => setErr(e.message))
  }, [gatewayId, hours])
  return (
    <>
      <Modal open onClose={onClose} width="min(96vw, 1000px)" title={t('gwi.title', { gw: gatewayId })}>
        <div style={{ display: 'flex', gap: 8, marginBottom: 16, alignItems: 'center', fontSize: 'var(--fs-16)' }}>
          {t('gwi.period')}:
          {[{ v: 24, l: t('fm.ttl.24h') }, { v: 168, l: t('fm.ttl.7d') }].map((h) => (
            <button key={h.v} className={`nav-btn${hours === h.v ? ' active' : ''}`} aria-pressed={hours === h.v} onClick={() => setHours(h.v)}>{h.l}</button>
          ))}
        </div>
        {err && <div className="empty">{err}</div>}
        {!d && !err && <div className="empty">…</div>}
        {d && (
          <>
            <div style={{ display: 'flex', gap: 32, flexWrap: 'wrap', marginBottom: 20 }}>
              <div><div style={big}>{fmt(d.lose.packets)}</div><div>{t('gwi.packets')}{d.lose.packets_pct != null ? ` (${d.lose.packets_pct}%)` : ''}</div></div>
              <div><div style={big}>{fmt(d.lose.nodes)}</div><div>{t('gwi.nodes')}</div></div>
              <div><div style={big}>{fmt(d.lose.channels)}</div><div>{t('gwi.channels')}</div></div>
            </div>
            <p className="muted" style={{ fontSize: 'var(--fs-15)' }}>{t('gwi.def', { n: fmt(d.totals.via_this_gateway), total: fmt(d.totals.packets) })}</p>
            {d.lose.packets === 0 && <div className="empty">{t('gwi.none')}</div>}
            {d.lose.node_list.length > 0 && (
              <table style={{ fontSize: 'var(--fs-16)' }}>
                <thead><tr><th>{t('gwi.node')}</th><th>{t('gwi.pk')}</th><th></th></tr></thead>
                <tbody>{d.lose.node_list.map((n) => (
                  <tr key={n.node}>
                    <td><NodeLabelText id={n.node} name={n.name} /></td>
                    <td>{fmt(n.packets)}</td>
                    <td><button className="nav-btn" onClick={() => setNode(n.node)}>{t('gwi.profile')}</button></td>
                  </tr>))}</tbody>
              </table>
            )}
            {d.lose.channel_list.length > 0 && (
              <p style={{ fontSize: 'var(--fs-16)' }}><b>{t('gwi.chan_only')}:</b> {d.lose.channel_list.map((c) => `${c.channel} (${fmt(c.packets)})`).join(', ')}</p>
            )}
          </>
        )}
      </Modal>
      <NodeProfileDrawer node={node} onClose={() => setNode(null)} />
    </>
  )
}

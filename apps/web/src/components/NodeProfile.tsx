/* Ф6: статус на възела (значка) + „Профил" и „По кой път го чуваме" в страничен панел. */
import { useEffect, useState } from 'react'
import { api, fmtTime } from '../api'
import { Modal } from './ui'
import { useNodeNames, peekText } from '../names'
import { NodeLabelText, NodeIdentity } from '../components/kit'
import HistoryPanel from './History'
import { t, useLang } from '../i18n'

export type NodeStatus = 'unknown' | 'partial' | 'known'

const LABEL = (s: NodeStatus): string => (s === 'unknown' ? '?' : t(`np.status.${s}`))
const HOVER = (s: NodeStatus): string => t(`np.hover.${s}`)

export function StatusBadge({ status }: { status?: string | null }) {
  useLang()
  const s = (status === 'partial' || status === 'known' ? status : 'unknown') as NodeStatus
  const cls = s === 'known' ? 'tag ok' : s === 'partial' ? 'tag ch' : 'tag'
  return <span className={cls} title={HOVER(s)} style={{ fontSize: 'var(--fs-14)', cursor: 'help' }}>{LABEL(s)}</span>
}

type Attr = { attr: string; value: any; source: string; confidence: number; gateway_id: string | null;
              zone: string | null; seen_count: number; ts: string }
type Path = { gateway_id: string; gateway_name: string | null; bridge: string; zone: string | null; packets: number;
              copies: number; hops: Record<string, number>; best_snr: number | null; median_snr: number | null;
              first_ts: string | null; last_ts: string | null; only_here_share: number }
type Profile = {
  node: string; status: NodeStatus; missing: string[]
  name: { title: string; long_name: string | null; short_name: string | null; name_source: string | null }
  attributes: Attr[]; current: Record<string, Attr>
  names_history: { long_name: string | null; short_name: string | null; valid_from: string; valid_to: string | null; source: string | null }[]
  pubkey: { fingerprint: string | null; first_fingerprint: string | null; changed: boolean; changed_at: string | null }
  position: { lat: number; lng: number; source: string; confidence: number } | null
  firmware: string | null
}

const SRC_KEYS = new Set(['position', 'neighbor', 'telemetry', 'probe', 'inferred'])
const SRC_RAW: Record<string, string> = { nodeinfo: 'NODEINFO', mapreport: 'MAP_REPORT', traceroute: 'traceroute' }
const srcLabel = (s: string): string => (SRC_KEYS.has(s) ? t(`np.src.${s}`) : SRC_RAW[s] ?? s)
const MISSING_KEYS = new Set(['name', 'hw_model', 'role', 'pubkey', 'position'])
const missingLabel = (m: string): string => (MISSING_KEYS.has(m) ? t(`np.missing.${m}`) : m)

const attrLabel = (k: string): string => { const key = `np.attr.${k}`, v = t(key); return v === key ? k : v }
const UNIT: Record<string, string> = { battery: '%', battery_level: '%', voltage: ' V', air_util_tx: '%', channel_util: '%', channel_utilization: '%', temperature: ' °C', relative_humidity: '%', humidity: '%', barometric_pressure: ' hPa' }

function show(v: any): string { return peekText(show0(v)) }
function show0(v: any): string {
  if (v == null) return '—'
  if (typeof v === 'object') {
    if ('lat' in v && 'lng' in v) return `${v.lat}, ${v.lng}${v.alt != null ? t('np.alt_m', { alt: v.alt }) : ''}`
    if (Array.isArray(v)) return v.map((x) => (typeof x === 'object' ? `${x.node}${x.snr != null ? ` (${x.snr} dB)` : ''}` : x)).join(', ')
    return Object.entries(v).map(([k, x]) => `${attrLabel(k)} ${x}${UNIT[k] ?? ''}`).join(' · ')
  }
  return String(v)
}

export function NodeProfileBody({ node }: { node: string }) {
  useLang()
  const nameOf = useNodeNames()
  const [p, setP] = useState<Profile | null>(null)
  const [paths, setPaths] = useState<{ packets: number; paths: Path[] } | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    let gone = false
    setP(null); setPaths(null); setErr(null)
    api(`/v1/nodes/${encodeURIComponent(node)}/profile?hours=24`).then((r: any) => !gone && setP(r.data ?? r))
      .catch((e: any) => !gone && setErr(e.message))
    api(`/v1/nodes/${encodeURIComponent(node)}/paths?hours=24`).then((r: any) => !gone && setPaths(r.data ?? r))
      .catch(() => !gone && setPaths({ packets: 0, paths: [] }))
    return () => { gone = true }
  }, [node])
  if (err) return <div className="error">{err}</div>
  if (!p) return <div className="empty">{t('np.loading')}</div>
  const big = { fontSize: 'var(--fs-16)' } as const
  return (
    <div style={big}>
      <p style={{ margin: '0 0 8px' }}>
        <StatusBadge status={p.status} />{' '}
        <b><NodeLabelText id={p.node} /></b> <NodeIdentity id={p.node} />
        {p.missing.length > 0 && p.status !== 'known' && (
          <span className="muted">{t('np.missing', { list: p.missing.map(missingLabel).join(', ') })}</span>
        )}
      </p>
      {p.pubkey.changed && (
        <p className="error" title={t('np.key_changed_tip')}>
          {t('np.key_changed', { from: p.pubkey.first_fingerprint ?? '', to: p.pubkey.fingerprint ?? '', at: fmtTime(p.pubkey.changed_at ?? '') })}
        </p>
      )}

      <h3>{t('np.profile')}</h3>
      {p.attributes.length === 0 ? <div className="empty">{t('np.no_attrs')}</div> : (
        <table style={big}>
          <thead><tr><th>{t('np.col.attr')}</th><th>{t('np.col.value')}</th><th>{t('np.col.source')}</th><th>{t('np.col.trust')}</th><th>{t('np.col.seen')}</th></tr></thead>
          <tbody>
            {p.attributes.map((a, i) => (
              <tr key={i} title={t('np.attr_tip', { gw: a.gateway_id ?? '—', zone: a.zone ?? '—', n: a.seen_count })}>
                <td title={a.attr}>{attrLabel(a.attr)}</td><td className="mono">{show(a.value)}</td>
                <td>{srcLabel(a.source)}</td><td className="mono">{Math.round(a.confidence * 100)}%</td>
                <td>{fmtTime(a.ts)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {p.names_history.length > 1 && (
        <p className="muted small">{t('np.names_history', { list: p.names_history.map((h) =>
          `${h.long_name ?? h.short_name ?? '—'} (${fmtTime(h.valid_from)})`).join(' ← ') })}</p>
      )}

      <h3 style={{ marginTop: 16 }}>{t('hist.title')}</h3>
      <HistoryPanel scope={{ kind: 'node', id: node }} height={150} />

      <h3 style={{ marginTop: 16 }}>{t('np.paths')}</h3>
      {!paths ? <div className="empty">{t('np.loading')}</div> : paths.paths.length === 0 ? (
        <div className="empty">{t('np.no_ears')}</div>
      ) : (
        <div style={{ overflowX: 'auto' }}>
          <table style={big}>
            <thead><tr><th>{t('np.col.gateway')}</th><th>{t('np.col.bridge')}</th><th>{t('np.col.zone')}</th><th>{t('np.col.packets')}</th><th>{t('np.col.hops')}</th><th>{t('np.col.snr')}</th><th>{t('np.col.only_here')}</th></tr></thead>
            <tbody>
              {paths.paths.map((x, i) => (
                <tr key={i}>
                  <td><b><NodeLabelText id={x.gateway_id} name={x.gateway_name} /></b></td>
                  <td>{x.bridge === 'direct' ? t('np.direct') : x.bridge}</td>
                  <td>{x.zone ?? '—'}</td>
                  <td className="mono">{x.packets}<span className="muted">{t('np.copies', { n: x.copies })}</span></td>
                  <td className="mono">{Object.entries(x.hops).map(([h, n]) => `${h === 'unknown' ? '?' : h}:${n}`).join(' ')}</td>
                  <td className="mono">{x.best_snr ?? '—'} / {x.median_snr != null ? Number(x.median_snr).toFixed(1) : '—'}</td>
                  <td className="mono">{Math.round(x.only_here_share * 100)}%</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

export function NodeProfileDrawer({ node, onClose }: { node: string | null; onClose: () => void }) {
  useLang()
  const nameOf = useNodeNames()
  return (
    <Modal open={!!node} onClose={onClose} variant="drawer" width="min(100vw, 960px)"
           title={node ? t('np.drawer_title', { name: nameOf(node).title }) : ''}>
      {node && <NodeProfileBody node={node} />}
    </Modal>
  )
}

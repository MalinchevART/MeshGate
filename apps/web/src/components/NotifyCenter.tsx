import { can } from '../core/perms'
import type { Rights } from '../core/perms'
import { useEffect, useState } from 'react'
import { api, fmtTime } from '../api'
import { Panel, StatusChip } from './ui'
import ChannelForm from './ChannelForm'
import './notify.css'
import { t, useLang } from '../i18n'
import { useConfirm } from '../looks/_shared/admin/common'

/* Известия: едно място за всичко — канали (с „Проба“), „Кажи ми, когато…“ и журнал на доставките.
 * Големи букви, цяла ширина; бутонът „+ Нов канал“ се вижда ВИНАГИ. */

type Channel = {
  id: string; name: string; kind: string; topic_pattern: string; severity: string
  enabled: boolean; recipient: string | null
  last_ok_at: string | null; last_ok_ms: number | null; last_error: string | null; last_error_at: string | null
  last_test_at: string | null; last_test_ok: boolean | null
  config: Record<string, any>
}
type Device = { id: string; name: string; mine: boolean }
type Simple = {
  device_kind: 'gateway' | 'bridge' | null; device_ids: string[]
  key: string; title: string; hint: string; severity: string; trigger: string
  enabled: boolean; channel_ids: string[]; quiet_start: string | null; quiet_end: string | null
  sent_24h: number; failed_24h: number; last_at: string | null
}
type LogRow = {
  id: number; channel: string | null; kind: string | null; topic: string; message: string
  status: string; error: string | null; error_human: string | null; ts: string; source: string
  recipient: string | null; latency_ms: number | null; event_ref: string | null; reason: string | null
}
type Health = {
  sent_24h: number; failed_24h: number; skipped_24h: number; channels: number; channels_enabled: number
  unchecked: string[]; failing: string[]; simple_enabled: number; level: string
  engine: { mode: string; leader: string; note: string }
}
type Probe = { busy?: boolean; ok?: boolean; text?: string; at?: string }

const big: React.CSSProperties = { fontSize: 'var(--fs-16)' }
const btn: React.CSSProperties = { fontSize: 'var(--fs-16)', padding: '8px 14px', cursor: 'pointer' }

function ago(iso: string | null): string {
  if (!iso) return ''
  const s = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000))
  if (s < 90) return t('nc.ago.s', { n: s })
  if (s < 5400) return t('nc.ago.min', { n: Math.round(s / 60) })
  if (s < 129600) return t('nc.ago.h', { n: Math.round(s / 3600) })
  return t('nc.ago.d', { n: Math.round(s / 86400) })
}

/** Препратка към повода (събитието), ако страницата съществува. */
export function eventLink(ref: string | null): string | null {
  if (!ref) return null
  const [kind, ...rest] = ref.split(':')
  const key = rest.join(':')
  if (kind.startsWith('anomaly.') && key && !key.startsWith('sim-')) return `/anomalies/${encodeURIComponent(key)}`
  if (kind === 'gateway.new' && key.startsWith('!')) return `/gateways/${encodeURIComponent(key)}`
  if (kind === 'node.new' && key.startsWith('!')) return `/nodes/${encodeURIComponent(key)}`
  if (kind === 'backup.failed') return '/admin/system'
  if (kind.startsWith('critical.')) return '/dashboard'
  return null
}

export default function NotifyCenter({ me }: { me: Rights }) {
  useLang()
  const { ask, dialog } = useConfirm()
  const isAdmin = can(me.perms, 'automation', 'configure')
  const [channels, setChannels] = useState<Channel[] | null>(null)
  const [simple, setSimple] = useState<Simple[] | null>(null)
  const [health, setHealth] = useState<Health | null>(null)
  const [log, setLog] = useState<LogRow[]>([])
  const [err, setErr] = useState<string | null>(null)
  const [formOpen, setFormOpen] = useState(false)
  const [probe, setProbe] = useState<Record<string, Probe>>({})
  const [fCh, setFCh] = useState('')
  const [fSt, setFSt] = useState('')
  const [rolesFor, setRolesFor] = useState<string | null>(null)
  const [devices, setDevices] = useState<Record<'gateway' | 'bridge', Device[]> | null>(null)
  const none = channels?.length === 0          // без канал нищо надолу не може да прати → първата стъпка е каналът

  async function loadChannels() {
    try { setChannels(await api<Channel[]>('/v1/notifications')); setErr(null) } catch (e: any) { setErr(e.message) }
    api<Health>('/v1/notifications/health').then(setHealth).catch(() => {})
  }
  async function loadSimple() { api<Simple[]>('/v1/notifications/simple').then(setSimple).catch((e) => setErr(e.message)) }
  async function loadLog() {
    const q = new URLSearchParams({ limit: '100' })
    if (fCh) q.set('channel', fCh)
    if (fSt) q.set('status', fSt)
    api<LogRow[]>(`/v1/notifications/log?${q}`).then(setLog).catch(() => {})
  }
  useEffect(() => {
    loadChannels(); loadSimple(); api<any>('/v1/notifications/devices').then(setDevices).catch(() => {})
    const iv = setInterval(() => { loadChannels(); loadSimple() }, 10000)
    return () => clearInterval(iv)
  }, [])
  useEffect(() => { loadLog(); const iv = setInterval(loadLog, 8000); return () => clearInterval(iv) }, [fCh, fSt])

  async function runProbe(c: Channel) {
    setProbe((p) => ({ ...p, [c.id]: { busy: true } }))
    try {
      const r: any = await api(`/v1/notifications/${c.id}/test`, { method: 'POST' })
      setProbe((p) => ({ ...p, [c.id]: { ok: true, at: new Date().toLocaleTimeString('bg-BG'),
        text: t('nc.probe_arrived', { ms: r.ms, to: r.recipient ?? c.name }) } }))
    } catch (e: any) {
      setProbe((p) => ({ ...p, [c.id]: { ok: false, at: new Date().toLocaleTimeString('bg-BG'), text: e.message } }))
    }
    loadChannels(); loadLog()
  }
  async function toggle(c: Channel) {
    try { await api(`/v1/notifications/${c.id}/${c.enabled ? 'disable' : 'enable'}`, { method: 'POST' }); loadChannels() }
    catch (e: any) { setErr(e.message) }
  }
  async function remove(c: Channel) {
    if (!(await ask(t('nc.confirm_delete', { name: c.name })))) return
    try { await api(`/v1/notifications/${c.id}`, { method: 'DELETE' }); loadChannels(); loadSimple() }
    catch (e: any) { setErr(e.message) }
  }

  function state(c: Channel): { tone: 'success' | 'warning' | 'danger' | 'neutral'; label: string; sub?: string } {
    if (!c.enabled) return { tone: 'neutral', label: t('nc.state.off') }
    if (c.last_error && (!c.last_ok_at || (c.last_error_at && c.last_error_at > c.last_ok_at)))
      return { tone: 'danger', label: t('nc.state.error'), sub: `${ago(c.last_error_at)}: ${c.last_error}` }
    if (c.last_ok_at) return { tone: 'success', label: t('nc.state.ok'), sub: `${t('nc.state.ok_sub', { ago: ago(c.last_ok_at) })}${c.last_ok_ms != null ? ` · ${c.last_ok_ms} ms` : ''}` }
    return { tone: 'warning', label: t('nc.state.unchecked'), sub: t('nc.state.unchecked_sub') }
  }

  return (
    <div style={big}>
      {err && <div className="error">{err}</div>}

      {channels && !none && <div className="ntf-top"><span>{t('nc.intro')}</span>{isAdmin ? <button type="button" className={`ui-btn${formOpen ? '' : ' ui-btn--go'} ntf-new`} aria-expanded={formOpen} onClick={() => setFormOpen((v) => !v)}>{formOpen ? t('nc.form_close') : t('nc.new_channel')}</button> : <span>{t('nc.need_admin')}</span>}</div>}
      {none && !formOpen && <section className="ntf-first"><b>{t('nc.first')}</b><p>{t('nc.first_d')}</p>{isAdmin ? <button type="button" className="ui-btn ui-btn--go ntf-new" onClick={() => setFormOpen(true)}>{t('nc.new_channel')}</button> : <p>{t('nc.need_admin')}</p>}</section>}
      {formOpen && <Panel title={t('chf.title')} subtitle={t('chf.title_d')}><ChannelForm taken={(channels ?? []).map((c) => c.name)} onDone={() => { setFormOpen(false); loadChannels() }} onCancel={() => setFormOpen(false)} /></Panel>}

      {!none && health && (
        <Panel title={t('nc.health.title')} subtitle={t('nc.health.subtitle')}>
          <div style={{ display: 'flex', gap: 28, flexWrap: 'wrap', ...big }}>
            <span><b>{health.sent_24h}</b> {t('nc.health.sent')}</span>
            <span style={{ color: health.failed_24h ? 'var(--status-danger)' : undefined }}><b>{health.failed_24h}</b> {t('nc.health.failed')}</span>
            <span style={{ color: health.unchecked.length ? 'var(--status-warning)' : undefined }}>
              <b>{health.unchecked.length}</b> {t('nc.health.unchecked')}
            </span>
            <span><b>{health.simple_enabled}</b> {t('nc.health.simple')}</span>
          </div>
          {health.failing.length > 0 && <div className="error" style={{ marginTop: 8 }}>{t('nc.health.failing', { list: health.failing.slice(0, 6).join(', ') })}{health.failing.length > 6 ? '…' : ''}</div>}
        </Panel>
      )}

      {!none && <Panel title={t('nc.ch.title')} subtitle={t('nc.ch.subtitle')} padded={false}>
        {!channels ? <div className="empty">{t('nc.loading')}</div> : !channels.length ? (
          <div className="empty">{t('nc.ch.empty')}</div>
        ) : (
          <table style={big}>
            <thead><tr><th>{t('nc.ch.col.kind')}</th><th>{t('nc.ch.col.name')}</th><th>{t('nc.ch.col.state')}</th><th>{t('nc.ch.col.result')}</th><th></th></tr></thead>
            <tbody>
              {channels.map((c) => {
                const st = state(c), pr = probe[c.id]
                return (
                  <tr key={c.id}>
                    <td><span className="tag">{c.kind}</span></td>
                    <td><b>{c.name}</b>{c.recipient && <div className="muted small">{c.recipient}</div>}</td>
                    <td>
                      <StatusChip tone={st.tone}>{st.label}</StatusChip>
                      {st.sub && <div className="muted small" style={{ maxWidth: 360 }}>{st.sub}</div>}
                    </td>
                    <td style={{ maxWidth: 460 }}>
                      {pr?.busy && <span className="muted">{t('nc.ch.sending')}</span>}
                      {pr && !pr.busy && (
                        <div role="status" style={{ color: pr.ok ? 'var(--status-success)' : 'var(--status-danger)' }}>
                          <b>{pr.ok ? '✓ ' : '✕ '}{pr.at}</b> {pr.text}
                        </div>
                      )}
                      {!pr && c.last_test_at && (
                        <span className="muted small">{t('nc.ch.last_test', { mark: c.last_test_ok ? '✓' : '✕', ago: ago(c.last_test_at) })}</span>
                      )}
                    </td>
                    <td style={{ whiteSpace: 'nowrap' }}>
                      {isAdmin && (
                        <>
                          <button style={btn} disabled={pr?.busy} onClick={() => runProbe(c)}>{t('nc.ch.test')}</button>{' '}
                          {c.kind === 'telegram' && <><button className="ghost" style={btn} onClick={() => setRolesFor(rolesFor === c.id ? null : c.id)}>{t('nc.ch.chats')}</button>{' '}</>}
                          <button className="ghost" style={btn} onClick={() => toggle(c)}>{c.enabled ? t('nc.ch.disable') : t('nc.ch.enable')}</button>{' '}
                          <button className="ghost" style={btn} onClick={() => remove(c)}>{t('nc.ch.delete')}</button>
                        </>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </Panel>}

      {rolesFor && <TelegramRoles channelId={rolesFor} name={channels?.find((c) => c.id === rolesFor)?.name ?? ''} onClose={() => setRolesFor(null)} />}

      <Panel title={t('nc.simple.title')} subtitle={t('nc.simple.subtitle')}>
        {none && <p className="ntf-lock" role="note">{t('nc.locked')}</p>}
        {!simple ? <div className="empty">{t('nc.loading')}</div> : (
          <div className={`ntf-list${none ? ' off' : ''}`}>
            {simple.map((s) => <SimpleRow key={s.key} s={s} devices={s.device_kind ? devices?.[s.device_kind] ?? [] : []} channels={channels ?? []} isAdmin={isAdmin} onChange={() => { loadSimple(); loadLog(); loadChannels() }} />)}
          </div>
        )}
      </Panel>

      <Panel title={t('nc.log.title')} subtitle={t('nc.log.subtitle')} padded={false}
        actions={
          <span style={{ display: 'flex', gap: 8 }}>
            <select value={fCh} onChange={(e) => setFCh(e.target.value)} style={big} aria-label={t('nc.log.filter_channel')}>
              <option value="">{t('nc.log.all_channels')}</option>
              {(channels ?? []).map((c) => <option key={c.id} value={c.name}>{c.name}</option>)}
            </select>
            <select value={fSt} onChange={(e) => setFSt(e.target.value)} style={big} aria-label={t('nc.log.filter_status')}>
              <option value="">{t('nc.log.all_status')}</option>
              <option value="sent">{t('nc.log.sent')}</option>
              <option value="failed">{t('nc.log.failed')}</option>
              <option value="skipped">{t('nc.log.skipped')}</option>
            </select>
          </span>
        }>
        {!log.length ? <div className="empty">{t('nc.log.empty')}</div> : (
          <table style={big}>
            <thead><tr><th>{t('nc.log.col.time')}</th><th>{t('nc.log.col.channel')}</th><th>{t('nc.log.col.reason')}</th><th>{t('nc.log.col.recipient')}</th><th>{t('nc.log.col.result')}</th><th>{t('nc.log.col.reply')}</th><th>{t('nc.log.col.event')}</th></tr></thead>
            <tbody>
              {log.map((l) => {
                const link = eventLink(l.event_ref)
                return (
                  <tr key={l.id}>
                    <td className="muted" title={l.ts}>{fmtTime(l.ts)}</td>
                    <td>{l.channel ?? '—'}</td>
                    <td style={{ maxWidth: 360 }}>
                      <div>{l.reason ?? l.topic}</div>
                      <div className="muted small" style={{ whiteSpace: 'pre-wrap' }}>{l.message.slice(0, 140)}</div>
                    </td>
                    <td className="muted">{l.recipient ?? '—'}</td>
                    <td>
                      <StatusChip tone={l.status === 'sent' ? 'success' : l.status === 'failed' ? 'danger' : 'neutral'}>
                        {l.status === 'sent' ? t('nc.log.st_sent') : l.status === 'failed' ? t('nc.log.st_failed') : t('nc.log.st_skipped')}
                      </StatusChip>
                      {(l.error_human || l.error) && <div className="muted small" style={{ maxWidth: 360 }}>{l.error_human ?? l.error}</div>}
                    </td>
                    <td>{l.latency_ms != null ? `${l.latency_ms} ms` : '—'}</td>
                    <td className="small">
                      {link ? <a href={link}>{l.event_ref?.split(':')[0]} →</a> : <span className="muted">{l.event_ref ?? '—'}</span>}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </Panel>
      <div className="muted small" style={{ margin: '4px 0 12px' }}>
        {health && <>{t('nc.engine')} <code>{health.engine.leader}</code>. {health.engine.note} </>}
      </div>
      {dialog}
    </div>
  )
}

function SimpleRow({ s, devices, channels, isAdmin, onChange }: { s: Simple; devices: Device[]; channels: Channel[]; isAdmin: boolean; onChange: () => void }) {
  useLang()
  const [ids, setIds] = useState<string[]>(s.channel_ids)
  const [dev, setDev] = useState<string[]>(s.device_ids)
  const [some, setSome] = useState(s.device_ids.length > 0)
  const [qs, setQs] = useState(s.quiet_start ?? '')
  const [qe, setQe] = useState(s.quiet_end ?? '')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const want = some ? dev : [], crit = s.severity === 'critical', noPick = some && !dev.length
  const dirty = ids.join() !== s.channel_ids.join() || want.join() !== s.device_ids.join() || qs !== (s.quiet_start ?? '') || qe !== (s.quiet_end ?? '')

  async function save(enabled: boolean) {
    if (noPick) { setMsg({ ok: false, text: t('nc.sr.pick_dev') }); return }
    setBusy(true); setMsg(null)
    try {
      await api(`/v1/notifications/simple/${s.key}`, { method: 'PUT',
        body: JSON.stringify({ enabled, channel_ids: ids, quiet_start: qs || null, quiet_end: qe || null, device_ids: want }) })
      setMsg({ ok: true, text: enabled ? t('nc.sr.saved_on') : t('nc.sr.saved_off') })
      onChange()
    } catch (e: any) { setMsg({ ok: false, text: e.message }) } finally { setBusy(false) }
  }
  async function trySim() {
    setMsg({ ok: true, text: t('nc.sr.simulating') })
    try {
      await api(`/v1/notifications/simple/${s.key}/simulate`, { method: 'POST' })
      setMsg({ ok: true, text: t('nc.sr.simulated') })
      setTimeout(onChange, 2500)
    } catch (e: any) { setMsg({ ok: false, text: e.message }) }
  }
  const flip = (l: string[], id: string) => (l.includes(id) ? l.filter((i) => i !== id) : [...l, id])
  const group = (title: string, list: Device[]) => list.length > 0 && (
    <fieldset><legend>{title}</legend>{list.map((d) => <label key={d.id} className="chn-c"><input type="checkbox" checked={dev.includes(d.id)} disabled={!isAdmin} onChange={() => setDev(flip(dev, d.id))} />{d.name}</label>)}</fieldset>)

  return (
    <div className={`ntf-row${s.enabled ? ' on' : ''}`}>
      <label className="ntf-h">
        <input type="checkbox" className="big" checked={s.enabled} disabled={!isAdmin || busy} onChange={(e) => save(e.target.checked)} />
        <span><b>{t('nc.sr.tell_me', { title: s.title })}</b><small>{s.hint}</small></span>
        <small>{s.enabled ? `${t('nc.sr.stats', { sent: s.sent_24h })}${s.failed_24h ? t('nc.sr.stats_failed', { n: s.failed_24h }) : ''}${s.last_at ? t('nc.sr.stats_last', { ago: ago(s.last_at) }) : ''}` : t('nc.sr.off')}</small>
      </label>
      <div className="ntf-o">
        <div><b>{t('nc.sr.channels')}</b>
          {channels.filter((c) => c.enabled || ids.includes(c.id)).map((c) => <label key={c.id} className="chn-c"><input type="checkbox" checked={ids.includes(c.id)} disabled={!isAdmin} onChange={() => setIds(flip(ids, c.id))} />{c.name} <small>({c.kind})</small></label>)}
          {!channels.length && <span>{t('nc.sr.add_channel')}</span>}</div>
        {s.device_kind && <div><b>{t(`nc.sr.for_${s.device_kind}`)}</b>
          <label className="chn-c"><input type="radio" name={`dev-${s.key}`} checked={!some} disabled={!isAdmin} onChange={() => setSome(false)} />{t('nc.sr.all_dev')}</label>
          <label className="chn-c"><input type="radio" name={`dev-${s.key}`} checked={some} disabled={!isAdmin} onChange={() => setSome(true)} />{t('nc.sr.some_dev', { n: dev.length })}</label></div>}
        {crit ? <div><b>{t('nc.sr.quiet')}</b><span>{t('nc.sr.crit')}</span></div>
          : <div><b>{t('nc.sr.quiet_from')}</b><input type="time" aria-label={t('nc.sr.quiet_from')} value={qs} disabled={!isAdmin} onChange={(e) => setQs(e.target.value)} />{t('nc.sr.quiet_to')}<input type="time" aria-label={t('nc.sr.quiet_to')} value={qe} disabled={!isAdmin} onChange={(e) => setQe(e.target.value)} /></div>}
        {isAdmin && dirty && <button type="button" className="ui-btn ui-btn--go" disabled={busy} onClick={() => save(s.enabled)}>{t('nc.sr.save')}</button>}
        {isAdmin && s.enabled && !dirty && <button type="button" className="ui-btn" onClick={trySim}>{t('nc.sr.try')}</button>}
      </div>
      {some && s.device_kind && <div className="ntf-dev">{devices.some((d) => d.mine) && isAdmin && s.device_kind === 'gateway' && <button type="button" className="ui-btn ui-btn--sm" onClick={() => setDev(devices.filter((d) => d.mine).map((d) => d.id))}>{t('nc.sr.pick_mine')}</button>}
        {group(t('nc.sr.g_mine'), devices.filter((d) => d.mine))}{group(t('nc.sr.g_pub'), devices.filter((d) => !d.mine))}</div>}
      {msg && <div role="status" className={`chn-m ${msg.ok ? 'ok' : 'bad'}`}>{msg.text}</div>}
    </div>
  )
}

type ChatRow = { chat_id: string; role: string; label: string }

/** Кой чат какво може (№32): роля на чата + команди и бутони в Telegram. */
function TelegramRoles({ channelId, name, onClose }: { channelId: string; name: string; onClose: () => void }) {
  useLang()
  const [rows, setRows] = useState<ChatRow[]>([])
  const [inbound, setInbound] = useState(false)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  useEffect(() => {
    api<any>(`/v1/notifications/${channelId}/chats`).then((r) => { setRows(r.chats); setInbound(r.inbound_enabled) })
      .catch((e) => setMsg({ ok: false, text: e.message }))
  }, [channelId])
  const set = (i: number, k: keyof ChatRow, v: string) => setRows((x) => x.map((r, j) => (j === i ? { ...r, [k]: v } : r)))
  async function save() {
    try {
      const r: any = await api(`/v1/notifications/${channelId}/chats`, { method: 'PUT',
        body: JSON.stringify({ inbound_enabled: inbound, chats: rows.filter((r) => r.chat_id.trim()) }) })
      setRows(r.chats); setInbound(r.inbound_enabled); setMsg({ ok: true, text: t('nc.tg.saved') })
    } catch (e: any) { setMsg({ ok: false, text: e.message }) }
  }
  return (
    <Panel title={t('nc.tg.title', { name })} subtitle={t('nc.tg.subtitle')}
      actions={<button className="ghost" style={btn} onClick={onClose}>{t('nc.tg.close')}</button>}>
      <label style={{ display: 'flex', gap: 10, alignItems: 'center', ...big }}>
        <input type="checkbox" style={{ width: 22, height: 22 }} checked={inbound} onChange={(e) => setInbound(e.target.checked)} />
        {t('nc.tg.inbound')}
      </label>
      <table style={big}>
        <thead><tr><th>chat_id</th><th>{t('nc.tg.col.role')}</th><th>{t('nc.tg.col.label')}</th><th></th></tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              <td><input value={r.chat_id} style={big} onChange={(e) => set(i, 'chat_id', e.target.value)} placeholder={t('nc.tg.chat_ph')} /></td>
              <td>
                <select value={r.role} style={big} onChange={(e) => set(i, 'role', e.target.value)}>
                  <option value="viewer">{t('nc.tg.viewer')}</option>
                  <option value="operator">{t('nc.tg.operator')}</option>
                  <option value="admin">admin</option>
                </select>
              </td>
              <td><input value={r.label} style={big} onChange={(e) => set(i, 'label', e.target.value)} /></td>
              <td><button className="ghost" style={btn} onClick={() => setRows((x) => x.filter((_, j) => j !== i))}>{t('nc.tg.remove')}</button></td>
            </tr>
          ))}
        </tbody>
      </table>
      <div style={{ display: 'flex', gap: 10, marginTop: 8 }}>
        <button className="ghost" style={btn} onClick={() => setRows((x) => [...x, { chat_id: '', role: 'viewer', label: '' }])}>{t('nc.tg.add')}</button>
        <button style={btn} onClick={save}>{t('nc.sr.save')}</button>
      </div>
      {msg && <div role="status" style={{ marginTop: 6, color: msg.ok ? 'var(--status-success)' : 'var(--status-danger)' }}>{msg.text}</div>}
    </Panel>
  )
}

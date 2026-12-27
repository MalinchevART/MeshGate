/* Bridges: една таблица (състояние + настройка), редактиране с истинска проба, защитите в 4 групи с праговете им, история на прекъсванията, проверка на тема през защитите. */
import { Fragment, useState } from 'react'
import { api } from '../../../api'
import { bridgeNameOk, topicPrefix } from '../../../core/bridgeForm'
import { liveStore, useLive } from '../../../core/live'
import type { Owner } from '../../../core/net'
import { can } from '../../../core/perms'
import { navigate } from '../../../core/router'
import { fmtDateTime, t, useLang } from '../../../i18n'
import type { Bridge as NBridge } from '../../noc/data'
import { guardName, guardWithout, modeOf, useGuards, useGuardsMany } from '../../noc/guards'
import type { Guard, Mode } from '../../noc/guards'
import type { PageProps } from '../../types'
import { useConfirm, useDo } from '../admin/common'
import { HelpQ } from '../help'
import { dur } from '../mon/common'
import { OwnerPick, OwnerTag, UpDown, n0 } from './parts'

export type Br = NBridge & { owner: Owner | null; tls_mode: string; has_password: boolean; remote_port: number; remote_username: string | null; allow_internal: boolean; topic_map: { from_prefix: string; to_prefix: string }[]; last_error?: string | null }
export const useBridges = () => useLive<Br[]>('/v1/bridges', { interval: 8000 })

export function BridgeTable({ me }: { me: PageProps['me'] }) {
  useLang()
  const run = useDo()
  const { ask, dialog } = useConfirm()
  const q = useBridges(), B = q.data ?? []
  const gs = useGuardsMany(B.map((b) => b.id), 10_000)
  const cfg = can(me.perms, 'bridges', 'configure')
  const [open, setOpen] = useState<string | null>(null)
  const toggle = async (b: Br) => { if (!b.enabled && b.direction !== 'outbound' && !(await ask(t('bridge.risky_ask')))) return; if (await run(() => api(`/v1/bridges/${b.id}/${b.enabled ? 'disable' : 'enable'}`, { method: 'POST', body: b.enabled ? undefined : JSON.stringify({ confirm_risky: true }) }), t('ui.saved'))) void q.refresh() }
  if (!q.data) return <div className="nt-empty">{q.error ? q.error.message : t('noc.loading')}</div>
  if (!B.length) return <div className="nt-empty">{t('nt.br.none')}</div>
  return (
    <div className="nt"><div className="nt-scroll"><table className="nt-table"><thead><tr><th>Bridge</th><th>{t('noc.state')}</th><th>{t('noc.direction')}</th><th>{t('nt.br.where')}</th><th>{t('nt.own.q')}<HelpQ text={t('nt.own.h')} /></th><th className="r">{t('nt.br.in')}<HelpQ text={t('nt.br.in_h')} /></th><th className="r">{t('nt.br.cut')}<HelpQ text={t('nt.br.cut_h')} /></th><th>{t('noc.guards')}<HelpQ text={t('nt.br.guards_h')} /></th><th /></tr></thead>
      <tbody>{B.map((b) => { const g = gs[b.id], c = (m: Mode) => g?.guards.filter((x) => modeOf(x) === m).length ?? 0, h = g?.totals.h24; return (
        <Fragment key={b.id}><tr className="go" onClick={() => navigate(`/bridges/${b.id}`)}><td><b>{b.name}</b></td><td>{b.enabled ? <UpDown up={b.health === 'up'} /> : <span className="nt-tag">{t('noc.off')}</span>}{b.enabled && b.health !== 'up' && b.last_error && <div className="nt-dim">{b.last_error}</div>}</td><td>{t(`noc.dir.${b.direction}`)}</td><td>{b.remote_host}:{b.remote_port}{b.tls_mode !== 'plain' && ' 🔒'}</td><td><OwnerTag o={b.owner} /></td>
          <td className="r">{n0(h?.received)}</td><td className="r">{n0(h?.blocked)}</td><td>{g ? <><b>{c('stop')}</b> {t('nt.br.stop')} · <b>{c('count')}</b> {t('nt.br.count')}{c('off') > 0 && <> · <b>{c('off')}</b> {t('nt.br.offn')}</>}</> : '—'}</td>
          <td className="r" onClick={(e) => e.stopPropagation()}>{cfg && <span className="nt-row" style={{ justifyContent: 'flex-end' }}><button type="button" className="nt-btn" aria-expanded={open === b.id} onClick={() => setOpen(open === b.id ? null : b.id)}>{t('nt.edit')}</button><button type="button" className="nt-btn" onClick={() => void toggle(b)}>{t(b.enabled ? 'noc.bridge.disable' : 'noc.bridge.enable')}</button></span>}</td></tr>
          {open === b.id && <tr><td colSpan={9}><BridgeEdit key={b.id} b={b} onClose={() => setOpen(null)} /></td></tr>}</Fragment>) })}</tbody></table></div>{dialog}</div>)
}

export function BridgeEdit({ b, onClose }: { b: Br; onClose: () => void }) {
  useLang()
  const run = useDo()
  const { ask, dialog } = useConfirm()
  const p0 = b.topic_map?.[0]?.from_prefix ?? ''
  const [f, setF] = useState({ name: b.name, direction: b.direction as string, remote_host: b.remote_host, remote_port: b.remote_port, remote_username: b.remote_username ?? '', remote_password: '', tls_mode: b.tls_mode, topic: p0, rate: b.rate_limit_per_min, owner: b.owner })
  const [pr, setPr] = useState<{ ok: boolean; reason: string | null; detail: string | null; connect_ms: number | null; messages: number; listened_s: number } | null>(null)
  const [busy, setBusy] = useState(false)
  const set = (x: Partial<typeof f>) => { setF({ ...f, ...x }); setPr(null) }
  const moved = f.remote_host.trim() !== b.remote_host || f.remote_port !== b.remote_port
  const probe = async () => { setBusy(true); await run(async () => setPr(await api('/v1/bridges/probe', { method: 'POST', body: JSON.stringify({ remote_host: f.remote_host.trim(), remote_port: f.remote_port, remote_username: f.remote_username || null, remote_password: f.remote_password || null, tls_mode: f.tls_mode, allow_internal: b.allow_internal, bridge_id: moved ? null : b.id, topic: f.direction === 'outbound' ? null : `${topicPrefix(f.topic)}/#` }) }))); setBusy(false) }
  const save = async () => {
    const d: Record<string, unknown> = {}
    if (f.name !== b.name) d.name = f.name
    if (f.direction !== b.direction) d.direction = f.direction
    if (moved) { d.remote_host = f.remote_host.trim(); d.remote_port = f.remote_port }
    if (f.remote_username !== (b.remote_username ?? '')) d.remote_username = f.remote_username || null
    if (f.remote_password) d.remote_password = f.remote_password
    if (f.tls_mode !== b.tls_mode) d.tls_mode = f.tls_mode
    if (topicPrefix(f.topic) !== p0) d.topic_map = [{ from_prefix: topicPrefix(f.topic), to_prefix: topicPrefix(f.topic) }, ...(b.topic_map ?? []).slice(1)]
    if (f.rate !== b.rate_limit_per_min) d.rate_limit_per_min = f.rate
    if (f.owner !== b.owner) d.owner = f.owner
    if (!Object.keys(d).length) { onClose(); return }
    if (d.direction && d.direction !== 'outbound' && b.direction === 'outbound') { if (!(await ask(t('bridge.risky_ask')))) return; d.confirm_risky = true }
    if (await run(() => api(`/v1/bridges/${b.id}`, { method: 'PATCH', body: JSON.stringify(d) }), t('ui.saved'))) { void liveStore.refresh('/v1/bridges'); void liveStore.refresh('/v1/endpoints'); onClose() }
  }
  const bad = !bridgeNameOk(f.name) || !f.remote_host.trim() || (moved && b.has_password && !f.remote_password)
  return (
    <div className="nt nt-box">
      <b>{t('nt.own.q')}</b><OwnerPick value={f.owner} onChange={(owner) => set({ owner })} />
      <div className="nt-form">
        <label>{t('brc.name')}<input className="nt-in" value={f.name} maxLength={64} onChange={(e) => set({ name: e.target.value })} /></label>
        <label>{t('noc.direction')}<select className="nt-in" value={f.direction} onChange={(e) => set({ direction: e.target.value })}>{['inbound', 'outbound', 'bidirectional'].map((x) => <option key={x} value={x}>{t(`brc.d.${x}`)}</option>)}</select></label>
        <label>{t('brc.host')}<input className="nt-in" value={f.remote_host} onChange={(e) => set({ remote_host: e.target.value })} /></label>
        <label>{t('brc.port')}<input className="nt-in" type="number" min={1} max={65535} value={f.remote_port || ''} onChange={(e) => set({ remote_port: Number(e.target.value) })} /></label>
        <label>{t('nt.br.tls')}<select className="nt-in" value={f.tls_mode} onChange={(e) => set({ tls_mode: e.target.value, ...(e.target.value !== 'plain' && f.remote_port === 1883 ? { remote_port: 8883 } : {}) })}>{['plain', 'verify', 'insecure'].map((x) => <option key={x} value={x}>{t(`nt.br.tls.${x}`)}</option>)}</select></label>
        <label>{t('brc.user')}<input className="nt-in" autoComplete="off" value={f.remote_username} onChange={(e) => set({ remote_username: e.target.value })} /></label>
        <label>{t('brc.pass')}<input className="nt-in" type="password" autoComplete="new-password" value={f.remote_password} placeholder={b.has_password ? t('nt.br.pass_keep') : ''} onChange={(e) => set({ remote_password: e.target.value })} />{moved && b.has_password && <small>{t('nt.br.pass_again')}</small>}</label>
        <label>{t('brc.topic')}<input className="nt-in" value={f.topic} onChange={(e) => set({ topic: e.target.value })} /></label>
        <label>{t('brc.rate')}<input className="nt-in" type="number" min={1} value={f.rate || ''} onChange={(e) => set({ rate: Number(e.target.value) })} /></label>
      </div>
      {pr && <div className={`nt-box nt-box--${pr.ok ? 'ok' : 'bad'}`} role="status"><b>{pr.ok ? t('brc.pr_ok', { ms: pr.connect_ms ?? 0 }) : t(`brc.pr.${pr.reason ?? 'unreachable'}`)}</b>{pr.ok && f.direction !== 'outbound' && <span>{pr.messages ? t('brc.pr_msgs', { n: pr.messages, s: pr.listened_s }) : t('brc.pr_quiet', { s: pr.listened_s })}</span>}{pr.detail && <span className="nt-dim">{pr.detail}</span>}</div>}
      <div className="nt-row"><button type="button" className="nt-btn nt-btn--go" disabled={bad || busy} onClick={() => void save()}>{t('ui.save')}</button><button type="button" className="nt-btn" disabled={busy || !f.remote_host.trim()} onClick={() => void probe()}>{t(busy ? 'brc.probing' : 'brc.probe')}</button><button type="button" className="nt-btn" onClick={onClose}>{t('ui.cancel')}</button></div>{dialog}
    </div>)
}

export const GUARD_GROUPS: { k: string; g: string[] }[] = [
  { k: 'loop', g: ['echo', 'own_gateway_echo', 'loop_via_mqtt', 'same_bridge_dup', 'cross_bridge_dup'] },
  { k: 'bad', g: ['malformed', 'hop_sanity', 'stale', 'size_max'] },
  { k: 'limit', g: ['rate_node', 'rate_gateway', 'rate_bridge', 'sample'] },
  { k: 'what', g: ['portnum', 'channel', 'region', 'ok_to_mqtt', 'pki_private'] }]
// защити, при които „спира“ не губи нищо полезно: повторения, цикли, повредени и стари пакети
const SAFE = new Set(['echo', 'own_gateway_echo', 'loop_via_mqtt', 'same_bridge_dup', 'malformed', 'hop_sanity', 'stale', 'size_max'])
const BODY: Record<Mode, object> = { stop: { enabled: true, mode: 'enforce' }, count: { enabled: true, mode: 'monitor' }, off: { enabled: false } }

function Params({ g, onSave }: { g: Guard; onSave: (p: Record<string, unknown>) => Promise<boolean> }) {
  const E = Object.entries(g.params ?? {}), [v, setV] = useState<Record<string, unknown>>(g.params ?? {})
  if (!E.length) return <span className="nt-dim">{t('nt.gd.noparam')}</span>
  const ch = JSON.stringify(v) !== JSON.stringify(g.params), lab = (k: string) => { const x = `nt.gp.${k}`, r = t(x); return r === x ? k : r }
  return (
    <div className="nt-row">{E.map(([k, d]) => <label key={k} className="nt-lab">{lab(k)}{typeof d === 'number' ? <input className="nt-in" type="number" style={{ width: 120 }} value={String(v[k] ?? '')} onChange={(e) => setV({ ...v, [k]: Number(e.target.value) })} />
      : typeof d === 'boolean' ? <input type="checkbox" checked={!!v[k]} onChange={(e) => setV({ ...v, [k]: e.target.checked })} />
        : <input className="nt-in" value={Array.isArray(v[k]) ? (v[k] as unknown[]).join(', ') : String(v[k] ?? '')} onChange={(e) => setV({ ...v, [k]: Array.isArray(d) || d == null ? e.target.value.split(',').map((x) => x.trim()).filter(Boolean).map((x) => (/^\d+$/.test(x) && !/chan|region/i.test(k) && g.guard !== 'channel' ? Number(x) : x)) : e.target.value })} />}</label>)}
      <button type="button" className="nt-btn nt-btn--go" disabled={!ch} onClick={() => void onSave(v)}>{t('ui.save')}</button></div>)
}

export function GuardTable({ id, me }: { id: string; me: PageProps['me'] }) {
  useLang()
  const run = useDo()
  const { ask, dialog } = useConfirm()
  const q = useGuards(id, 5000)
  const [open, setOpen] = useState<string | null>(null)
  const ok = can(me.perms, 'bridges', 'operate')
  const G = new Map((q.data?.guards ?? []).map((g) => [g.guard, g]))
  const patch = async (g: string, b: object) => { const r = await run(() => api(`/v1/bridges/${encodeURIComponent(id)}/guards/${g}`, { method: 'PATCH', body: JSON.stringify(b) }), t('ui.saved')); void q.refresh(); return r }
  const setMode = async (g: Guard, m: Mode) => { if (m === 'stop' && g.counters.h24.would_block > 0 && !(await ask(t('nt.gd.stop_ask', { g: guardName(g.guard), n: n0(g.counters.h24.would_block) })))) return; await patch(g.guard, BODY[m]) }
  const sug = [...G.values()].filter((g) => modeOf(g) === 'count' && SAFE.has(g.guard) && g.counters.h24.would_block > 0)
  if (!q.data) return <div className="nt-empty">{t('noc.loading')}</div>
  return (
    <div className="nt">
      {sug.length > 0 && <div className="nt-box nt-box--warn"><b>{t('nt.gd.sug', { n: sug.length })}</b>{sug.map((g) => <span key={g.guard} className="nt-row"><span>{guardName(g.guard)} — {t('nt.gd.sug_n', { n: n0(g.counters.h24.would_block) })}</span>{ok && <button type="button" className="nt-btn" onClick={() => void setMode(g, 'stop')}>{t('nt.gd.make_stop')}</button>}</span>)}</div>}
      <div className="nt-scroll"><table className="nt-table"><thead><tr><th>{t('noc.guards.guard')}</th><th>{t('noc.guards.mode')}</th><th className="r">{t('nt.gd.cut')}</th><th className="r">{t('noc.guards.would')}</th><th /></tr></thead>
        <tbody>{GUARD_GROUPS.map((gr) => <Fragment key={gr.k}><tr className="grp"><td colSpan={5}>{t(`nt.gg.${gr.k}`)} <span className="nt-dim">{t(`nt.gg.${gr.k}.d`)}</span></td></tr>
          {gr.g.map((k) => G.get(k)).filter((g): g is Guard => !!g).map((g) => { const m = modeOf(g); return (
            <Fragment key={g.guard}><tr><td><b>{guardName(g.guard)}</b><div className="nt-dim">{t('noc.guards.without')}: {guardWithout(g.guard)}</div></td>
              <td><span className="nt-row">{(['stop', 'count', 'off'] as Mode[]).map((x) => <button key={x} type="button" disabled={!ok} aria-pressed={m === x} className={`nt-btn${m === x ? ' on' : ''}`} onClick={() => m !== x && void setMode(g, x)}>{t(`noc.mode.${x}.short`)}</button>)}</span></td>
              <td className="r">{n0(g.counters.h24.block)}</td><td className="r">{n0(g.counters.h24.would_block)}</td><td className="r">{ok && Object.keys(g.params ?? {}).length > 0 && <button type="button" className="nt-btn" aria-expanded={open === g.guard} onClick={() => setOpen(open === g.guard ? null : g.guard)}>{t('nt.gd.params')}</button>}</td></tr>
              {open === g.guard && <tr><td colSpan={5}><Params key={JSON.stringify(g.params)} g={g} onSave={(params) => patch(g.guard, { params })} /></td></tr>}</Fragment>) })}</Fragment>)}</tbody></table></div>{dialog}
    </div>)
}

export function Outages({ id }: { id: string }) {
  useLang()
  const q = useLive<{ days: number; outages: { from: string; to: string | null; seconds: number | null; reason: string | null }[] }>(`/v1/bridges/${encodeURIComponent(id)}/uptime`, { interval: 30_000 })
  const L = q.data?.outages ?? []
  if (!q.data) return <div className="nt-empty">{t('noc.loading')}</div>
  if (!L.length) return <div className="nt-empty">{t('nt.out.none', { d: q.data.days })}</div>
  return <div className="nt-scroll"><table className="nt-table"><thead><tr><th>{t('nt.out.from')}</th><th>{t('nt.out.to')}</th><th>{t('nt.out.len')}</th><th>{t('noc.reason')}</th></tr></thead><tbody>{L.slice(0, 20).map((o) => <tr key={o.from}><td>{fmtDateTime(o.from)}</td><td>{o.to ? fmtDateTime(o.to) : <span className="nt-down">{t('nt.out.still')}</span>}</td><td>{dur(o.from, o.to ? Date.parse(o.to) : undefined)}</td><td>{o.reason ?? '—'}</td></tr>)}</tbody></table></div>
}

/** „Проверка на тема“: правилата на моста и 18-те защити, без да се праща нищо. */
export function TopicTest({ id, name, onDelete }: { id: string; name: string; onDelete?: boolean }) {
  useLang()
  const run = useDo()
  const { ask, dialog } = useConfirm()
  const [topic, setTopic] = useState('msh/EU_868/2/e/Bulgaria/!a1b2c3d4')
  const [r, setR] = useState<{ action: string; reason: string; checks: { guard: string; verdict: string; mode: string; reason: string | null }[] } | null>(null)
  const go = () => run(async () => setR(await api(`/v1/bridges/${id}/test`, { method: 'POST', body: JSON.stringify({ topic: topic.trim(), payload: '' }) })))
  const del = async () => { if (await ask(t('brc.del_ask', { n: name }))) if (await run(() => api(`/v1/bridges/${id}`, { method: 'DELETE' }), t('brc.deleted', { n: name }))) { void liveStore.refresh('/v1/bridges'); navigate('/bridges') } }
  const ok = r?.action === 'forward'
  return (
    <div className="nt"><div className="nt-row"><input className="nt-in" style={{ flex: 1 }} value={topic} maxLength={256} aria-label={t('brc.test')} onChange={(e) => { setTopic(e.target.value); setR(null) }} /><button type="button" className="nt-btn" disabled={!topic.trim()} onClick={() => void go()}>{t('brc.test_btn')}</button>{onDelete && <button type="button" className="nt-btn nt-btn--stop" onClick={() => void del()}>{t('brc.del')}</button>}</div>
      {r && <div className={`nt-box nt-box--${ok ? 'ok' : 'bad'}`} role="status"><b>{t(ok ? 'brc.test_yes' : 'brc.test_no')}</b><span>{r.reason}</span>{r.checks.filter((c) => c.verdict !== 'pass').map((c, i) => <span key={i} className="nt-dim">{guardName(c.guard)}: {c.reason ?? c.verdict}</span>)}</div>}{dialog}</div>)
}

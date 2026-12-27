import { can } from '../core/perms'
import type { Rights } from '../core/perms'
import { useEffect, useState } from 'react'
import { api, fmtTime } from '../api'
import { Panel, StatusChip } from './ui'
import { t, useLang } from '../i18n'
import { useConfirm } from '../looks/_shared/admin/common'

type Rule = {
  id: string; name: string; enabled: boolean; origin: string
  trigger: { kind: string; params: Record<string, any> }
  conditions: { field: string; op: string; value: any }[]
  actions: { type: string; params: Record<string, any> }[]
  last_run: { ts: string; status: string } | null; fires_24h: number
}
type Meta = { triggers: string[]; condition_ops: string[]; condition_fields: string[]; severities: string[]; metrics: string[]; template_vars: string[]; part_bytes: number }
type Chan = { id: string; name: string; kind: string }
type Parity = {
  mode: 'legacy' | 'new'; window_h: number; ready_to_switch: boolean; note: string
  legacy: { sent: number; failed: number }; shadow: { would_send: number }; new: { sent: number; failed: number }
  per_channel: { channel_id: string; channel: string; legacy_sent: number; shadow_would_send: number; new_sent: number; delta: number; ok: boolean }[]
}
type Rendered = { text: string; bytes: number; parts: number; unknown: string[] }

const big: React.CSSProperties = { fontSize: 'var(--fs-16)' }

/** Ф11: секция „Автоматизация“ на страница „Известия“. */
export default function AutomationPanel({ me }: { me: Rights }) {
  useLang()
  const { ask, dialog } = useConfirm()
  const isAdmin = can(me.perms, 'automation', 'configure')
  const canCreate = can(me.perms, 'automation', 'operate')
  const [rules, setRules] = useState<Rule[] | null>(null)
  const [parity, setParity] = useState<Parity | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [formOpen, setFormOpen] = useState(false)
  const [showParity, setShowParity] = useState(false)

  const load = () => {
    api<Rule[]>('/v1/automation').then((r) => { setRules(r); setErr(null) }).catch((e) => setErr(e.message))
    api<Parity>('/v1/automation/parity').then(setParity).catch(() => {})
  }
  useEffect(() => { load(); const iv = setInterval(load, 10000); return () => clearInterval(iv) }, [])

  const userRules = (rules ?? []).filter((r) => r.origin !== 'parity')
  const parityRules = (rules ?? []).filter((r) => r.origin === 'parity')

  async function toggle(r: Rule) {
    try { await api(`/v1/automation/${r.id}/${r.enabled ? 'disable' : 'enable'}`, { method: 'POST' }); load() }
    catch (e: any) { setErr(e.message) }
  }
  async function remove(r: Rule) {
    if (!(await ask(t('auto2.confirm_delete', { name: r.name })))) return
    try { await api(`/v1/automation/${r.id}`, { method: 'DELETE' }); load() } catch (e: any) { setErr(e.message) }
  }
  async function setMode(mode: 'legacy' | 'new') {
    const msg = mode === 'new'
      ? t('auto2.confirm_new_engine')
      : t('auto2.confirm_old_engine')
    if (!(await ask(msg))) return
    try { await api('/v1/automation/parity/mode', { method: 'POST', body: JSON.stringify({ mode }) }); load() }
    catch (e: any) { setErr(e.message) }
  }

  return (
    <>
      <Panel
        title={t('auto2.title')}
        subtitle={t('auto2.subtitle', { n: userRules.length })}
        actions={canCreate ? <button onClick={() => setFormOpen((v) => !v)}>{formOpen ? t('auto2.close') : t('auto2.new_rule')}</button> : undefined}
        padded={false}
      >
        <div style={{ ...big, padding: '12px 16px' }}>
          {err && <div className="error">{err}</div>}
          {formOpen && <RuleForm onDone={() => { setFormOpen(false); load() }} onCancel={() => setFormOpen(false)} />}
          {!rules ? <div className="empty">{t('auto2.loading')}</div> : !userRules.length ? (
            <div className="empty">{t('auto2.empty')}</div>
          ) : (
            <table style={big}>
              <thead>
                <tr><th>{t('auto2.col.name')}</th><th>{t('auto2.col.event')}</th><th>{t('auto2.col.last')}</th><th>{t('auto2.col.fires')}</th><th>{t('auto2.col.enabled')}</th><th></th></tr>
              </thead>
              <tbody>
                {userRules.map((r) => (
                  <tr key={r.id}>
                    <td>{r.name}</td>
                    <td><span className="tag">{r.trigger.kind}</span></td>
                    <td className="muted">
                      {r.last_run ? `${fmtTime(r.last_run.ts)} · ${r.last_run.status}` : '—'}
                    </td>
                    <td>{r.fires_24h}</td>
                    <td>
                      <span className={r.enabled ? 'tag ok' : 'tag'}>{r.enabled ? t('auto2.yes') : t('auto2.no')}</span>
                    </td>
                    <td style={{ whiteSpace: 'nowrap' }}>
                      {isAdmin && (
                        <button className="nav-btn ghost" title={r.enabled ? t('auto2.disable') : t('auto2.enable')} onClick={() => toggle(r)}>
                          {r.enabled ? '⏸' : '▶'}
                        </button>
                      )}
                      {(isAdmin || (canCreate && !r.enabled)) && (
                        <button className="nav-btn ghost" title={t('auto2.delete')} onClick={() => remove(r)}>✕</button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {!isAdmin && canCreate && (
            <div className="muted">{t('auto2.new_rules_off')}</div>
          )}
        </div>
      </Panel>

      {parity && (
        <Panel
          title={t('auto2.parity.title')}
          subtitle={t('auto2.parity.subtitle', { mode: parity.mode === 'legacy' ? t('auto2.parity.mode_legacy') : t('auto2.parity.mode_new'), h: parity.window_h })}
        >
          <div style={{ ...big, display: 'grid', gap: 12 }}>
            <div style={{ display: 'flex', gap: 32, flexWrap: 'wrap', alignItems: 'baseline' }}>
              <div><div className="muted">{t('auto2.parity.legacy_sent')}</div><div style={{ fontSize: 'var(--fs-24)' }}>{parity.legacy.sent}</div></div>
              <div><div className="muted">{t('auto2.parity.shadow_would')}</div><div style={{ fontSize: 'var(--fs-24)' }}>{parity.shadow.would_send}</div></div>
              <div><div className="muted">{t('auto2.parity.new_sent')}</div><div style={{ fontSize: 'var(--fs-24)' }}>{parity.new.sent}</div></div>
              <StatusChip tone={parity.ready_to_switch ? 'success' : 'neutral'}>
                {parity.ready_to_switch ? t('auto2.parity.ready') : parity.mode === 'new' ? t('auto2.parity.new_running') : t('auto2.parity.not_yet')}
              </StatusChip>
            </div>
            <div className="muted">{parity.note}</div>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              {isAdmin && parity.mode === 'legacy' && <button onClick={() => setMode('new')}>{t('auto2.parity.switch_new')}</button>}
              {isAdmin && parity.mode === 'new' && <button className="ghost" onClick={() => setMode('legacy')}>{t('auto2.parity.back_old')}</button>}
              <button className="ghost" onClick={() => setShowParity((v) => !v)}>
                {showParity ? t('auto2.parity.hide_channels') : t('auto2.parity.by_channel', { n: parity.per_channel.length, rules: parityRules.length })}
              </button>
            </div>
            {showParity && (
              <table style={big}>
                <thead><tr><th>{t('auto2.parity.col.channel')}</th><th>{t('auto2.parity.col.old')}</th><th>{t('auto2.parity.col.shadow')}</th><th>{t('auto2.parity.col.live')}</th><th>{t('auto2.parity.col.delta')}</th><th></th></tr></thead>
                <tbody>
                  {parity.per_channel.map((p) => (
                    <tr key={p.channel_id}>
                      <td>{p.channel}</td><td>{p.legacy_sent}</td><td>{p.shadow_would_send}</td><td>{p.new_sent}</td><td>{p.delta}</td>
                      <td><StatusChip size="sm" flat tone={p.ok ? 'success' : 'warning'}>{p.ok ? t('auto2.parity.ok') : t('auto2.parity.mismatch')}</StatusChip></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </Panel>
      )}
      {dialog}
    </>
  )
}

function RuleForm({ onDone, onCancel }: { onDone: () => void; onCancel: () => void }) {
  useLang()
  const [meta, setMeta] = useState<Meta | null>(null)
  const [chans, setChans] = useState<Chan[]>([])
  const [name, setName] = useState('')
  const [kind, setKind] = useState('mesh.telemetry')
  const [metric, setMetric] = useState('battery')
  const [op, setOp] = useState('lt')
  const [thr, setThr] = useState('20')
  const [hyst, setHyst] = useState('3')
  const [cron, setCron] = useState('0 6 * * *')
  const [conds, setConds] = useState<{ field: string; op: string; value: string }[]>([])
  const [chan, setChan] = useState('')
  const [sev, setSev] = useState('info')
  const [cooldown, setCooldown] = useState('3600')
  const [tpl, setTpl] = useState(t('auto2.tpl_default'))
  const [prev, setPrev] = useState<Rendered | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api<Meta>('/v1/automation/meta').then(setMeta).catch((e) => setErr(e.message))
    api<Chan[]>('/v1/channels').then((c) => { setChans(c); if (c[0]) setChan(c[0].id) }).catch(() => {})
  }, [])
  useEffect(() => {
    const tm = setTimeout(() => {
      api<Rendered>('/v1/automation/render', { method: 'POST', body: JSON.stringify({ template: tpl }) })
        .then(setPrev).catch(() => setPrev(null))
    }, 250)
    return () => clearTimeout(tm)
  }, [tpl])

  function params(): Record<string, any> {
    if (kind === 'mesh.telemetry') {
      return { metric, op, threshold: Number(thr), hysteresis: Number(hyst) || 0 }
    }
    if (kind === 'schedule') return { cron }
    return {}
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true); setErr(null)
    try {
      await api('/v1/automation', {
        method: 'POST',
        body: JSON.stringify({
          name, enabled: false,
          trigger: { kind, params: params() },
          conditions: conds.filter((c) => c.field).map((c) => ({ field: c.field, op: c.op, value: isNaN(Number(c.value)) || c.value === '' ? c.value : Number(c.value) })),
          actions: [{ type: 'notify', params: { channel_id: chan, severity: sev, template: tpl } }],
          limits: { cooldown_s: Number(cooldown) || 0 },
        }),
      })
      onDone()
    } catch (e: any) { setErr(e.message) } finally { setBusy(false) }
  }

  const row: React.CSSProperties = { display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', marginBottom: 8 }
  return (
    <form onSubmit={submit} style={{ ...big, border: '1px solid var(--border-default)', borderRadius: 8, padding: 16, marginBottom: 16, display: 'grid', gap: 12 }}>
      <h2>{t('auto2.form.title')}</h2>
      <div>
        <label>{t('auto2.form.name')}</label>
        <input value={name} onChange={(e) => setName(e.target.value)} required style={{ width: '100%', ...big }} />
      </div>
      <div style={row}>
        <label>{t('auto2.form.when')}</label>
        <select value={kind} onChange={(e) => setKind(e.target.value)} style={big}>
          {(meta?.triggers ?? [kind]).map((k) => <option key={k}>{k}</option>)}
        </select>
        {kind === 'mesh.telemetry' && (
          <>
            <select value={metric} onChange={(e) => setMetric(e.target.value)} style={big}>
              {(meta?.metrics ?? [metric]).map((m) => <option key={m}>{m}</option>)}
            </select>
            <select value={op} onChange={(e) => setOp(e.target.value)} style={big}>
              <option value="lt">&lt;</option><option value="gt">&gt;</option>
            </select>
            <input type="number" value={thr} onChange={(e) => setThr(e.target.value)} style={{ width: 90, ...big }} title={t('auto2.form.threshold')} />
            <span className="muted">{t('auto2.form.hysteresis')}</span>
            <input type="number" value={hyst} onChange={(e) => setHyst(e.target.value)} style={{ width: 80, ...big }} />
          </>
        )}
        {kind === 'schedule' && (
          <>
            <input value={cron} onChange={(e) => setCron(e.target.value)} style={{ width: 200, ...big }} className="mono" />
            <span className="muted">cron, Europe/Sofia</span>
          </>
        )}
      </div>
      <div>
        <label>{t('auto2.form.conditions')}</label>
        {conds.map((c, i) => (
          <div key={i} style={row}>
            <select value={c.field} onChange={(e) => setConds(conds.map((x, j) => j === i ? { ...x, field: e.target.value } : x))} style={big}>
              <option value="">{t('auto2.form.field_ph')}</option>
              {(meta?.condition_fields ?? []).map((f) => <option key={f}>{f}</option>)}
            </select>
            <select value={c.op} onChange={(e) => setConds(conds.map((x, j) => j === i ? { ...x, op: e.target.value } : x))} style={big}>
              {(meta?.condition_ops ?? ['eq']).map((o) => <option key={o}>{o}</option>)}
            </select>
            <input value={c.value} onChange={(e) => setConds(conds.map((x, j) => j === i ? { ...x, value: e.target.value } : x))} style={big} />
            <button type="button" className="ghost" onClick={() => setConds(conds.filter((_, j) => j !== i))}>✕</button>
          </div>
        ))}
        <button type="button" className="ghost" onClick={() => setConds([...conds, { field: '', op: 'eq', value: '' }])}>{t('auto2.form.add_cond')}</button>
      </div>
      <div style={row}>
        <label>{t('auto2.form.then')}</label>
        <select value={chan} onChange={(e) => setChan(e.target.value)} style={big} required>
          {!chans.length && <option value="">{t('auto2.form.no_channels')}</option>}
          {chans.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.kind})</option>)}
        </select>
        <select value={sev} onChange={(e) => setSev(e.target.value)} style={big}>
          {(meta?.severities ?? ['info']).map((s) => <option key={s}>{s}</option>)}
        </select>
        <span className="muted">{t('auto2.form.pause')}</span>
        <input type="number" min={0} value={cooldown} onChange={(e) => setCooldown(e.target.value)} style={{ width: 110, ...big }} />
      </div>
      <div>
        <label>{t('auto2.form.template')}</label>
        <textarea rows={3} value={tpl} onChange={(e) => setTpl(e.target.value)} style={{ width: '100%', ...big }} />
        <div className="muted">{t('auto2.form.vars', { vars: (meta?.template_vars ?? []).map((v) => `{${v}}`).join(' ') })}</div>
        {prev && (
          <div style={{ marginTop: 8, padding: 12, border: '1px dashed var(--border-default)', borderRadius: 8 }}>
            <div style={{ whiteSpace: 'pre-wrap' }}>{prev.text}</div>
            <div className="muted">
              {t('auto2.form.preview', { bytes: prev.bytes, parts: t(prev.parts === 1 ? 'auto2.form.part.one' : 'auto2.form.part.other', { n: prev.parts }), size: meta?.part_bytes ?? 200 })}
              {prev.unknown.length > 0 && t('auto2.form.unknown', { list: prev.unknown.join(', ') })}
            </div>
          </div>
        )}
      </div>
      {err && <div className="error">{err}</div>}
      <div style={row}>
        <button disabled={busy || !name || !chan}>{busy ? '…' : t('auto2.form.create')}</button>
        <button type="button" className="ghost" onClick={onCancel}>{t('auto2.form.cancel')}</button>
      </div>
    </form>
  )
}

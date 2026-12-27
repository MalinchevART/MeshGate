import { useEsc } from '../core/useEsc'
import { can } from '../core/perms'
import type { Rights } from '../core/perms'
import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { api } from '../api'
import { peekTitle, useNodeTitle } from '../names'
import { t, useLang } from '../i18n'

/** Ф4: „⛔ Филтрирай“ — 2 клика. Клик 1 (бутонът на реда) отваря прозорец с
 * ПРЕДВАРИТЕЛНИТЕ числа от реалния трафик; клик 2 е „Само брои“ или „Спирай“. */

export type FilterContext = {
  bridge_id?: string
  gateway_id?: string
  channel?: string
  portnum?: number
  from?: string
  gw_score_lt?: number   // №10: гейтове с оценка под N
}
type Preview = {
  would_stop_1h: number; would_stop_24h: number; unique_loss_1h: number; unique_loss_24h: number
  gateways: { gateway_id: string; name: string | null }[]
  bridges: { id: string; name: string }[]
  nodes: number; channels: string[]
  top_nodes: { node: string; messages: number }[]
}
type Draft = { rule: { id: string; name: string; stage: string }; preview: Preview }

const WHEN = [
  { v: '*', k: 'fm.when.always' },
  { v: '* 22-23,0-5 * * *', k: 'fm.when.night' },
  { v: '* 8-17 * * 1-5', k: 'fm.when.work' },
  { v: '* * * * 0,6', k: 'fm.when.weekend' },
]
const TTL = [
  { v: '1', k: 'fm.ttl.1h' }, { v: '24', k: 'fm.ttl.24h' }, { v: '168', k: 'fm.ttl.7d' }, { v: '0', k: 'fm.ttl.forever' },
]
const fmt = (n: number) => n.toLocaleString('bg-BG')
const big: React.CSSProperties = { fontSize: 'var(--fs-24)', fontWeight: 700 }

export function FilterButton({ context, me, label, small = false }:
  { context: FilterContext; me: Rights; label?: string; small?: boolean }) {
  useLang()
  const [open, setOpen] = useState(false)
  if (!can(me.perms, 'filters', 'operate')) return null  // viewer само чете
  return (
    <span onClick={(e) => e.stopPropagation()} style={{ display: 'inline-block' }}>
      <button className="nav-btn" style={small ? { fontSize: 'var(--fs-13)', padding: '1px 6px' } : undefined}
              title={t('fm.button_tip')}
              onClick={() => setOpen(true)}>{label ?? t('fm.button')}</button>
      {open && <FilterModal context={context} me={me} onClose={() => setOpen(false)} />}
    </span>
  )
}

function describe(c: FilterContext): string {
  const p: string[] = []
  if (c.gateway_id) p.push(t('fm.d.gateway', { v: peekTitle(c.gateway_id) }))
  if (c.bridge_id) p.push(c.bridge_id === 'direct' ? t('fm.d.direct') : t('fm.d.via_bridge'))
  if (c.channel) p.push(t('fm.d.channel', { v: c.channel }))
  if (c.portnum != null) p.push(t('fm.d.type', { v: c.portnum }))
  if (c.gw_score_lt != null) p.push(t('fm.d.score_lt', { v: c.gw_score_lt }))
  if (c.from) p.push(t('fm.d.from', { v: peekTitle(c.from) }))
  return p.join(' · ')
}

export function FilterModal({ context, me, onClose }: { context: FilterContext; me: Rights; onClose: () => void }) {
  useNodeTitle()
  useLang()
  const [draft, setDraft] = useState<Draft | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [ttl, setTtl] = useState('24')
  const [active, setActive] = useState('')   // №19: „Кога важи“ — cron прозорец (Europe/Sofia), празно = винаги
  const [busy, setBusy] = useState(false)
  const isAdmin = can(me.perms, 'filters', 'configure')

  useEffect(() => {
    let alive = true
    api<Draft>('/v1/filters/from-context', { method: 'POST', body: JSON.stringify({ context, action: 'deny' }) })
      .then((d) => { if (alive) setDraft(d) })
      .catch((e) => { if (alive) setErr(e.message) })
    return () => { alive = false }
  }, [])  // eslint-disable-line react-hooks/exhaustive-deps

  async function cancel() {
    if (draft) await api(`/v1/filters/${draft.rule.id}`, { method: 'DELETE' }).catch(() => {})
    onClose()
  }
  async function go(mode: 'dry_run' | 'enforce') {
    if (!draft) return
    setBusy(true)
    try {
      if (active.trim()) await api(`/v1/filters/${draft.rule.id}`, { method: 'PATCH', body: JSON.stringify({ active: active.trim() }) })
      await api(`/v1/filters/${draft.rule.id}/activate`, {
        method: 'POST', body: JSON.stringify({ mode, ttl_hours: ttl === '0' ? null : Number(ttl) }),
      })
      window.dispatchEvent(new Event('mg-filters-changed'))
      onClose()
    } catch (e: any) { setErr(e.message); setBusy(false) }
  }

  useEsc(busy ? null : () => void cancel())
  const pv = draft?.preview
  return createPortal(
    <div className="modal-back" onClick={cancel}>
      <div className="modal card" style={{ width: 'min(900px, 96vw)', fontSize: 'var(--fs-18)' }}
           onClick={(e) => e.stopPropagation()}>
        <h2 style={{ fontSize: 'var(--fs-20)' }}>{t('fm.title', { what: describe(context) })}</h2>
        {err && <div className="error">{err}</div>}
        {!draft && !err && <div className="empty">{t('fm.calculating')}</div>}
        {pv && (
          <>
            <div style={{ lineHeight: 1.5 }}>
              <div title={t('fm.would_stop_tip')}>
                {t('fm.would_stop')} <span style={big}>{fmt(pv.would_stop_1h)}</span> {t('fm.per_1h')} ·{' '}
                <span style={big}>{fmt(pv.would_stop_24h)}</span> {t('fm.per_24h')}
              </div>
              <div title={t('fm.unique_tip')}>
                {t('fm.unique')} <span style={{ ...big, color: pv.unique_loss_24h ? 'var(--danger, #e55)' : undefined }}>
                  {fmt(pv.unique_loss_1h)}</span> {t('fm.per_1h')} · <span style={{ ...big, color: pv.unique_loss_24h ? 'var(--danger, #e55)' : undefined }}>
                  {fmt(pv.unique_loss_24h)}</span> {t('fm.per_24h')}
              </div>
            </div>
            <div>
              <div>{t('fm.gateways')} <b>{pv.gateways.length ? pv.gateways.map((g) => peekTitle(g.gateway_id, g.name)).join(', ') : '—'}</b></div>
              <div>{t('fm.bridges')} <b>{pv.bridges.length ? pv.bridges.map((b) => b.name).join(', ') : '—'}</b></div>
              <div>{t('fm.nodes')} <b>{fmt(pv.nodes)}</b>{pv.channels.length > 0 && <> · {t('fm.channels')} <b>{pv.channels.join(', ')}</b></>}</div>
            </div>
            <p className="muted" style={{ margin: 0, fontSize: 'var(--fs-16)' }}>
              {t('fm.explain', { where: draft!.rule.stage === 'edge' ? t('fm.where_edge') : t('fm.where_core') })}
            </p>
            <div className="form-row" style={{ alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
              <label>{t('fm.ttl')}{' '}
                <select value={ttl} onChange={(e) => setTtl(e.target.value)} style={{ fontSize: 'var(--fs-18)' }}>
                  {TTL.map((x) => <option key={x.v} value={x.v}>{t(x.k)}</option>)}
                </select>
              </label>
              <label title={t('fm.when_tip')}>{t('fm.when_label')}{' '}
                <select value={active === '' ? '*' : WHEN.some((w) => w.v === active) ? active : '__c'} onChange={(e) => { if (e.target.value !== '__c') setActive(e.target.value === '*' ? '' : e.target.value) }} style={{ fontSize: 'var(--fs-18)' }}>
                  {WHEN.map((w) => <option key={w.v} value={w.v}>{t(w.k)}</option>)}
                  {active && !WHEN.some((w) => w.v === active) && <option value="__c">{t('fm.when.custom')}</option>}
                </select>{' '}
                <input value={active} onChange={(e) => setActive(e.target.value)} placeholder="* 22-23,0-5 * * *" aria-label={t('fm.cron_aria')} style={{ width: 200, fontSize: 'var(--fs-16)' }} />
              </label>
              <button disabled={busy} style={{ fontSize: 'var(--fs-18)' }} onClick={() => go('dry_run')}
                      title={t('fm.count_only_tip')}>{t('fm.count_only')}</button>
              <button disabled={busy || !isAdmin} className="danger" style={{ fontSize: 'var(--fs-18)' }}
                      onClick={() => go('enforce')}
                      title={isAdmin ? t('fm.stop_tip_admin') : t('fm.stop_tip_noadmin')}>
                {t('fm.stop')}
              </button>
              <button className="ghost-btn" disabled={busy} style={{ fontSize: 'var(--fs-18)' }} onClick={cancel}>{t('fm.cancel')}</button>
            </div>
          </>
        )}
        {!pv && err && <div><button className="ghost-btn" onClick={onClose}>{t('fm.close')}</button></div>}
      </div>
    </div>,
    document.body,
  )
}

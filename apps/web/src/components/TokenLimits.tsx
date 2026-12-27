/* №14: тесни токени — полета за срок / лимит заявки/мин / разрешени IP / цели на изпращане,
 * кратко описание на ограниченията и „Какво може този токен“ (живо от договора). */
import { useState } from 'react'
import { useLive } from '../core/live'
import { t, useLang } from '../i18n'
import './panels.css'

export type Limits = { days: string; rate: string; ips: string; targets: string }
export const EMPTY_LIMITS: Limits = { days: '', rate: '', ips: '', targets: '' }
export type TokLimits = { expires_at?: string | null; expired?: boolean; rate_limit_per_min?: number | null; allowed_ips?: string[] }

const list = (s: string) => s.split(/[\s,]+/).map((x) => x.trim()).filter(Boolean)

export function limitsBody(l: Limits, scopes: string[]): Record<string, unknown> {
  const b: Record<string, unknown> = {}
  if (l.days) b.expires_in_days = Number(l.days)
  if (l.rate) b.rate_limit_per_min = Number(l.rate)
  if (list(l.ips).length) b.allowed_ips = list(l.ips)
  return b
}

export function LimitsFields({ v, onChange }: { v: Limits; onChange: (l: Limits) => void }) {
  useLang()
  const set = (k: keyof Limits) => (e: { target: { value: string } }) => onChange({ ...v, [k]: e.target.value })
  return (
    <div className="mgp mgp__row" style={{ alignItems: 'flex-end' }}>
      <label>{t('tok.days')}<br /><input type="number" min={1} max={3650} value={v.days} onChange={set('days')} placeholder={t('tok.no_limit')} /></label>
      <label>{t('tok.rate')}<br /><input type="number" min={1} max={6000} value={v.rate} onChange={set('rate')} placeholder={t('tok.no_limit')} /></label>
      <label>{t('tok.ips')}<br /><input type="text" value={v.ips} onChange={set('ips')} placeholder="192.168.1.0/24, 10.0.0.5" /></label>
    </div>
  )
}

export function limitsSummary(x: TokLimits): string {
  const p: string[] = []
  p.push(x.expired ? t('tok.expired') : x.expires_at ? t('tok.until', { d: new Date(x.expires_at).toLocaleDateString() }) : t('tok.no_expiry'))
  if (x.rate_limit_per_min) p.push(t('tok.rate_s', { n: x.rate_limit_per_min }))
  if (x.allowed_ips?.length) p.push(t('tok.ips_s', { n: x.allowed_ips.length }))
  return p.join(' · ')
}

type Can = { name: string; scopes: string[]; rest: { method: string; path: string; scope: string | null; allowed: boolean; summary?: string }[]
  ws: { allowed: boolean; channels: { channel: string; scope: string; allowed: boolean }[] }; limits: TokLimits }

export function TokenCan({ id }: { id: string }) {
  useLang()
  const q = useLive<Can>(`/v1/integration/tokens/${id}/can`)
  const d = q.data
  if (!d) return <div className="mgp">{t('hist.loading')}</div>
  const yes = d.rest.filter((r) => r.allowed), no = d.rest.filter((r) => !r.allowed)
  return (
    <div className="mgp">
      <h3>{t('tok.can_title', { n: d.name })}</h3>
      <p className="mgp__hint">{limitsSummary(d.limits)}</p>
      <ul className="mgp__facts">
        {yes.map((r) => <li key={r.method + r.path} className="ok"><b>{r.method}</b> <code>{r.path}</code> <small>{r.scope ?? t('tok.any')}</small>{r.summary && <div className="mgp__hint">{r.summary}</div>}</li>)}
        {no.map((r) => <li key={r.method + r.path} className="bad"><b>{r.method}</b> <code>{r.path}</code> <small>{t('tok.missing', { s: r.scope ?? '' })}</small></li>)}
      </ul>
      <h3>{t('tok.ws')}</h3>
      {!d.ws.allowed ? <p className="mgp__hint">{t('tok.ws_off')}</p>
        : <div className="mgp__chips">{d.ws.channels.map((c) => <span key={c.channel} className={`mgp__chip${c.allowed ? ' on' : ''}`}>{c.channel}{c.allowed ? '' : ` · ${c.scope}`}</span>)}</div>}
    </div>
  )
}

export function CanButton({ id }: { id: string }) {
  useLang()
  const [open, setOpen] = useState(false)
  return (<>
    <button type="button" className="mgp__btn" aria-expanded={open} onClick={() => setOpen(!open)}>{t('tok.can')}</button>
    {open && <div style={{ gridColumn: '1 / -1' }}><TokenCan id={id} /></div>}
  </>)
}

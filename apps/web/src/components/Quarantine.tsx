/* №9: карантина за нов гейт — значка „карантина“ на реда и лента „Нови гейтове“ на таблото.
 * Нов гейт е в зона quarantine (само наблюдение, без препращане) за N часа; излиза по критерии или с един клик.
 * По подразбиране режимът е „само предложение“ (advice): гейтът се показва със значка „препоръка“, нищо не се блокира. */
import { useState } from 'react'
import { api } from '../api'
import { useLive, liveStore } from '../core/live'
import { t, useLang } from '../i18n'
import { EntityChip, Tip } from './kit'
import { useToast } from './ui'

export type QRelease = {
  ready: boolean; checks: { time: boolean; packets: boolean; anomalies: boolean; score: boolean }
  packets: number; anomalies: number; score: number | null; elapsed_h: number; remaining_h: number; min_packets: number; min_score: number
}
export type QItem = {
  gateway_id: string; name: string; state: 'suggested' | 'active' | 'released'; enforced: boolean
  first_seen: string | null; since: string | null; until: string | null; released_at: string | null; reason: string | null
  last_heard: string | null; release: QRelease | null
}
export type QSettings = { mode: 'advice' | 'auto' | 'off'; hours: number; min_packets: number; min_score: number }
export type QOverview = { settings: QSettings; items: QItem[]; counts: { active: number; suggested: number; released_24h: number } }

const EP = '/v1/gateways/quarantine'
export const useQuarantine = () => useLive<QOverview>(EP, { interval: 30_000 })

/** id → запис за карантина (само гейтове в карантина/предложение) — за значка на реда. */
export function useQuarantineMap(): Record<string, QItem> {
  const q = useQuarantine()
  const out: Record<string, QItem> = {}
  for (const i of q.data?.items ?? []) if (i.state !== 'released') out[i.gateway_id.toLowerCase()] = i
  return out
}

/** Значка на реда на гейта. state: suggested | active (всичко друго не рисува нищо). */
export function QuarantineBadge({ state, until }: { state?: string | null; until?: string | null }) {
  useLang()
  if (state !== 'active' && state !== 'suggested') return null
  const on = state === 'active'
  const c = on ? 'var(--status-warning)' : 'var(--status-info)'
  return (
    <Tip text={t(on ? 'qz.badge.active_hint' : 'qz.badge.suggested_hint', { until: until ? new Date(until).toLocaleString() : '—' })}>
      <span tabIndex={0} style={{ display: 'inline-block', marginLeft: 6, padding: '0 8px', borderRadius: 999, border: `2px solid ${c}`, color: c, fontWeight: 700, fontSize: 'var(--fs-14, 14px)', whiteSpace: 'nowrap' }}>
        {on ? '⛨ ' : '◌ '}{t(on ? 'qz.badge.active' : 'qz.badge.suggested')}
      </span>
    </Tip>
  )
}

const refresh = () => liveStore.refresh(EP)

function Ready({ r }: { r: QRelease }) {
  const ok = (b: boolean) => (b ? '✓' : '✗')
  return (
    <Tip content={<div>
      <div>{ok(r.checks.time)} {t('qz.chk.time', { h: r.remaining_h })}</div>
      <div>{ok(r.checks.packets)} {t('qz.chk.packets', { n: r.packets, m: r.min_packets })}</div>
      <div>{ok(r.checks.anomalies)} {t('qz.chk.anomalies', { n: r.anomalies })}</div>
      <div>{ok(r.checks.score)} {t('qz.chk.score', { s: r.score ?? '—', m: r.min_score })}</div>
    </div>}>
      <span tabIndex={0} style={{ opacity: 0.85 }}>
        {r.ready ? t('qz.ready') : t('qz.waiting', { n: Object.values(r.checks).filter((x) => !x).length })}
        {' · '}{t('qz.pk', { n: r.packets })}
      </span>
    </Tip>
  )
}

/** Лентата „Нови гейтове“ — съдържанието (рамката я слага облика). canAct = има право да управлява гейтове. */
export function NewGatewaysLane({ canAct, canConfigure = canAct, max = 6 }: { canAct: boolean; canConfigure?: boolean; max?: number }) {
  useLang()
  const q = useQuarantine()
  const [busy, setBusy] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const d = q.data
  async function act(gw: string, what: 'start' | 'release') {
    setBusy(gw + what); setErr(null)
    try { await api(`/v1/gateways/${encodeURIComponent(gw)}/quarantine/${what}`, { method: 'POST' }); await refresh() } catch (e: any) { setErr(e.message) } finally { setBusy(null) }
  }
  async function setMode(mode: string) {
    try { await api(`${EP}/settings`, { method: 'PUT', body: JSON.stringify({ mode }) }); await refresh() } catch (e: any) { setErr(e.message) }
  }
  if (!d) return <div className="empty">{t('qz.loading')}</div>
  const items = d.items.slice(0, max)
  return (
    <div style={{ fontSize: 'var(--fs-16, 16px)', lineHeight: 1.5 }}>
      {err && <div className="error">{err}</div>}
      {items.length === 0 ? <p className="muted" style={{ margin: 0 }}>{t('qz.none', { h: d.settings.hours })}</p> : (
        <ul style={{ listStyle: 'none', margin: 0, padding: 0, display: 'grid', gap: 8 }}>
          {items.map((i) => (
            <li key={i.gateway_id} style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8 }}>
              <EntityChip kind="gateway" id={i.gateway_id} name={i.name} />
              {i.state === 'released'
                ? <span className="muted">{t('qz.released', { r: t(`qz.reason.${i.reason ?? 'manual'}`) })}</span>
                : <><QuarantineBadge state={i.state} until={i.until} />{i.release && <Ready r={i.release} />}</>}
              {canAct && i.state === 'suggested' && <button type="button" className="nav-btn" disabled={busy !== null} onClick={() => void act(i.gateway_id, 'start')}>{t('qz.start')}</button>}
              {canAct && i.state !== 'released' && <button type="button" className="nav-btn" disabled={busy !== null} onClick={() => void act(i.gateway_id, 'release')}>{t('qz.release')}</button>}
            </li>
          ))}
        </ul>
      )}
      {d.items.length > max && <p className="muted" style={{ margin: '6px 0 0' }}>{t('qz.more', { n: d.items.length - max })}</p>}
      <p className="muted" style={{ margin: '8px 0 0' }}>
        {t('qz.mode')}:{' '}
        {canConfigure
          ? <select value={d.settings.mode} onChange={(e) => void setMode(e.target.value)} style={{ fontSize: 'var(--fs-16, 16px)' }} aria-label={t('qz.mode')}>
              {(['advice', 'auto', 'off'] as const).map((m) => <option key={m} value={m}>{t(`qz.mode.${m}`)}</option>)}
            </select>
          : <b>{t(`qz.mode.${d.settings.mode}`)}</b>}
        {' · '}{t('qz.hours', { h: d.settings.hours })}
      </p>
    </div>
  )
}


/** Карантина на гейт с един клик (от профила и от списъка): започва / пуска; резултатът се показва, „Отмени“ връща. */
export function QuarantineButton({ gw, name, trust, canAct, cls }: { gw: string; name?: string | null; trust?: string; canAct: boolean; cls: string }) {
  useLang()
  const toast = useToast()
  const qm = useQuarantineMap()
  const [busy, setBusy] = useState(false)
  const cur = qm[gw.toLowerCase()]
  // собствен (доверен) гейт не влиза в карантина — сървърът винаги отказва, затова бутон няма
  if (!canAct || (trust === 'trusted' && cur?.state !== 'active')) return null
  const inQ = cur?.state === 'active'
  async function go(what: 'start' | 'release') {
    setBusy(true)
    try {
      await api(`/v1/gateways/${encodeURIComponent(gw)}/quarantine/${what}`, { method: 'POST' })
      await liveStore.refresh(EP)
      toast.push('success', t(what === 'start' ? 'qz.did_start' : 'qz.did_release', { n: name ?? gw }), { action: { label: t('nact.undo'), onClick: () => void go(what === 'start' ? 'release' : 'start') } })
    } catch (e: any) { toast.push('danger', e.message) } finally { setBusy(false) }
  }
  return <button type="button" className={cls} disabled={busy} title={t(inQ ? 'qz.release_h' : 'qz.start_h')} onClick={() => void go(inQ ? 'release' : 'start')}>{inQ ? `⌂ ${t('qz.release')}` : `⏳ ${t('qz.start_now')}`}</button>
}

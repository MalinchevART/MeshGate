/* №11: Авто-предложения — „Предложения (n)“ на таблото. Всеки съвет: текст (BG/EN), доказателство (числа + период),
 * действие и три бутона: „Приеми“ · „Скрий“ · „Защо ми го показваш?“. Съветите само предлагат — „Приеми“ отваря вече
 * попълнения филтър (FilterModal) или, след потвърждение, сменя режима на защитата; нищо не се прави без клик. */
import { can } from '../core/perms'
import type { Rights } from '../core/perms'
import { useEffect, useState } from 'react'
import { api } from '../api'
import { useLive, liveStore } from '../core/live'
import { navigate } from '../core/router'
import { Donut } from '../looks/_shared/charts'
import { WhyButton } from '../looks/_shared/WhyButton'
import { t, useLang } from '../i18n'
import { useConfirm } from '../looks/_shared/admin/common'
import { EntityChip } from './kit'
import { FilterModal } from './FilterModal'
import type { FilterContext } from './FilterModal'

type L10n = { bg: string; en: string }
export type Advice = {
  id: number; key: string; kind: string; severity: 'info' | 'warn'; status: string
  subject: { type: 'gateway' | 'bridge'; id: string; name?: string | null } | null
  title: L10n; body: L10n; why: L10n
  evidence: { period_h: number; numbers: Record<string, number>; chart?: { key: string; value: number }[] }
  action: { type: 'filter'; context: FilterContext } | { type: 'guard_mode'; bridge_id: string; guard: string; mode: string }
    | { type: 'navigate'; to: string } | { type: 'endpoint_reset'; endpoint_id: string; to: string }
  created_at: string; last_seen: string
}
type Resp = { items: Advice[]; count: number; last_run_at: string | null }

const EP = '/v1/advisor'
export const useAdvice = () => useLive<Resp>(EP, { interval: 60_000 })
export const refreshAdvice = () => liveStore.refresh(EP)
/** Броят за заглавието „Предложения (n)“. */
export function useAdviceCount(): number { return useAdvice().data?.count ?? 0 }

const COLORS = ['var(--status-warning)', 'var(--status-info)', 'var(--status-success)', 'var(--text-muted)']

function Evidence({ a }: { a: Advice }) {
  useLang()
  const nums = Object.entries(a.evidence.numbers)
  const slices = (a.evidence.chart ?? []).map((c, i) => ({ key: c.key, label: t(`adv.ev.${c.key}`), value: c.value, color: COLORS[i % COLORS.length] }))
  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 20, alignItems: 'center', marginTop: 8 }}>
      <table style={{ borderCollapse: 'collapse', fontSize: 'var(--fs-16, 16px)' }}>
        <caption style={{ textAlign: 'left', fontWeight: 700 }}>{t('adv.evidence', { h: a.evidence.period_h })}</caption>
        <tbody>{nums.map(([k, v]) => <tr key={k}><td style={{ paddingRight: 16 }}>{t(`adv.ev.${k}`)}</td><td className="mono" style={{ textAlign: 'right' }}><b>{v.toLocaleString()}</b></td></tr>)}</tbody>
      </table>
      {slices.length > 0 && <Donut title="" sentence="" slices={slices} size={190} />}
    </div>
  )
}

function Card({ a, canAct, onAccept, busy, compact }: { a: Advice; compact?: boolean; canAct: boolean; onAccept: (a: Advice) => void; busy: boolean }) {
  const lang = useLang()
  const [why, setWhy] = useState(false)
  const pick = (o: L10n) => o[lang] || o.bg
  const [open, setOpen] = useState(false)
  async function hide() { await api(`${EP}/${a.id}/hide`, { method: 'POST' }).catch(() => {}); await refreshAdvice() }
  const body = (<>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center', margin: '6px 0' }}>
        {a.subject && <EntityChip kind={a.subject.type} id={a.subject.id} name={a.subject.name} />}
        <span>{pick(a.body)}</span>
      </div>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
        {canAct && <button type="button" className="nav-btn" disabled={busy} onClick={() => onAccept(a)}>{t(a.action.type === 'navigate' ? 'adv.open' : 'adv.accept')}</button>}
        {canAct && <button type="button" className="nav-btn" onClick={() => void hide()}>{t('adv.hide')}</button>}
        <WhyButton open={why} onToggle={() => setWhy((x) => !x)} className="nav-btn" />
      </div>
      {why && <div style={{ marginTop: 8 }}><p style={{ margin: 0 }}>{pick(a.why)}</p><Evidence a={a} /></div>}
    </>)
  if (compact) return <li><button type="button" className="db-adv__h" aria-expanded={open} onClick={() => setOpen(!open)}><span>{open ? '▾' : '▸'}</span><span>{a.severity === 'warn' ? '⚠ ' : '💡 '}{pick(a.title)}</span></button>{open && <div className="db-adv__b">{body}</div>}</li>
  return (
    <li style={{ border: `2px solid ${a.severity === 'warn' ? 'var(--status-warning)' : 'var(--border-default, #444)'}`, borderRadius: 10, padding: '10px 14px', listStyle: 'none' }}>
      <div style={{ fontWeight: 700, fontSize: 'var(--fs-18, 18px)' }}>{a.severity === 'warn' ? '⚠ ' : '💡 '}{pick(a.title)}</div>
      {body}
    </li>
  )
}

/** Списъкът със съвети (рамката я слага облика). role: viewer само чете. */
export function AdvicePanel({ me, max = 5, only, empty, footer, compact }: { me: Rights; max?: number
  /** по един ред на съвет; подробностите и бутоните — с клик */
  compact?: boolean
  /** само съветите, които минават (напр. правилата за точките) */
  only?: (a: Advice) => boolean; empty?: string; footer?: string }) {
  useLang()
  const { ask, dialog } = useConfirm()
  const r = useAdvice()
  const [modal, setModal] = useState<Advice | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const canAct = can(me.perms, 'dashboard', 'operate')
  // филтърът се активира в FilterModal → тогава съветът се отбелязва като приет
  useEffect(() => {
    if (!modal) return
    const done = () => { api(`${EP}/${modal.id}/accept`, { method: 'POST' }).catch(() => {}).finally(() => { setModal(null); void refreshAdvice() }) }
    window.addEventListener('mg-filters-changed', done, { once: true })
    return () => window.removeEventListener('mg-filters-changed', done)
  }, [modal])
  async function accept(a: Advice) {
    setErr(null)
    if (a.action.type === 'filter') { setModal(a); return }
    if (a.action.type === 'navigate') { navigate(a.action.to); return }   // приемането става там, с „Запази“
    if (a.action.type === 'endpoint_reset') {
      const ep = a.action
      if (!(await ask(t('adv.confirm_reset')))) return
      setBusy(true)
      try {
        await api(`/v1/endpoints/${ep.endpoint_id}`, { method: 'PATCH', body: JSON.stringify({ reset_trust: true }) })
        await api(`${EP}/${a.id}/accept`, { method: 'POST' })
        await refreshAdvice(); await liveStore.refresh('/v1/endpoints')
      } catch (e: any) { setErr(e.message) } finally { setBusy(false) }
      return
    }
    const ac = a.action
    if (!(await ask(t('adv.confirm_guard', { g: t(`noc.g.${ac.guard}`), m: ac.mode })))) return
    setBusy(true)
    try {
      await api(`/v1/bridges/${ac.bridge_id}/guards/${ac.guard}`, { method: 'PATCH', body: JSON.stringify({ mode: ac.mode }) })
      await api(`${EP}/${a.id}/accept`, { method: 'POST' })
      await refreshAdvice()
    } catch (e: any) { setErr(e.message) } finally { setBusy(false) }
  }
  const items = (r.data?.items ?? []).filter((a) => !only || only(a))
  if (!r.data) return <div className="empty">{t('qz.loading')}</div>
  return (
    <div style={{ fontSize: 'var(--fs-16, 16px)', lineHeight: 1.5 }}>
      {err && <div className="error">{err}</div>}
      {items.length === 0 ? <p className="muted" style={{ margin: 0 }}>{empty ?? t('adv.none')}</p> : (
        <ul className={compact ? 'db-adv' : undefined} style={{ margin: 0, padding: 0, display: 'grid', gap: compact ? 0 : 10 }}>
          {items.slice(0, max).map((a) => <Card key={a.id} a={a} compact={compact} canAct={canAct} busy={busy} onAccept={(x) => void accept(x)} />)}
        </ul>
      )}
      {items.length > max && <p className="muted" style={{ margin: '6px 0 0' }}>{t('qz.more', { n: items.length - max })}</p>}
      <p className="muted" style={{ margin: '8px 0 0' }}>{footer ?? t('adv.only_suggest')}</p>
      {modal && modal.action.type === 'filter' && <FilterModal context={modal.action.context} me={me} onClose={() => setModal(null)} />}
      {dialog}
    </div>
  )
}

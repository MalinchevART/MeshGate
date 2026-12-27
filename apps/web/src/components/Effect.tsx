/* №12: ред „Ефект“ — сравнение 1 ч преди / 1 ч след последната промяна на филтър или защита.
 * „след промяната: −34% дубликати · спрени 120“; подсказката дава всички числа преди/след. */
import { useLive } from '../core/live'
import type { ChangeMark } from '../core/marks'
import { markText } from '../core/marks'
import { t, useLang } from '../i18n'
import { dateTime } from '../looks/_shared/fmt'

interface Side { packets: number; unique: number; dups: number; stopped: number }
export interface Effect { before: Side; after: Side; change: { packets: number | null; unique: number | null; dups: number | null; stopped: number | null }
  after_minutes: number; partial: boolean; waiting: boolean; scope: 'bridge' | 'network' }
export interface EffectItem { mark: ChangeMark; effect: Effect }

export function useEffects(kind: 'filter' | 'guard' | 'bridge' | 'zone') {
  return useLive<EffectItem[]>(`/v1/timeline/effects?kind=${kind}`, { interval: 60_000 })
}

const sgn = (p: number) => `${p > 0 ? '+' : p < 0 ? '−' : '±'}${Math.abs(p).toLocaleString(undefined, { maximumFractionDigits: 0 })}%`

export function effectParts(e: Effect): string[] {
  const out: string[] = []
  const c = e.change
  if (c.dups != null && e.before.dups >= 3) out.push(t('fx.dups', { pct: sgn(c.dups) }))
  if (c.packets != null && Math.abs(c.packets) >= 1) out.push(t('fx.packets', { pct: sgn(c.packets) }))
  if (c.unique != null && Math.abs(c.unique) >= 1 && e.before.unique >= 3) out.push(t('fx.unique', { pct: sgn(c.unique) }))
  if (e.after.stopped > 0) out.push(t('fx.stopped', { n: e.after.stopped }))
  return out
}

export function EffectText({ item }: { item: EffectItem }) {
  useLang()
  const e = item.effect
  const tip = t('fx.tip', { bp: e.before.packets, bu: e.before.unique, bd: e.before.dups, bs: e.before.stopped, am: Math.round(e.after_minutes), ap: e.after.packets, au: e.after.unique, ad: e.after.dups, as: e.after.stopped })
    + ` · ${t(`fx.scope.${e.scope}`)} · ${markText(item.mark)} (${dateTime(item.mark.ts)})`
  if (e.waiting) return <span className="fx" title={tip}><b>{t('fx.label')}:</b> {t('fx.wait', { m: 0 })}</span>
  const parts = effectParts(e)
  if (!parts.length) return <span className="fx fx--dim" title={tip}><b>{t('fx.label')}:</b> {e.partial ? t('fx.wait', { m: Math.round(e.after_minutes) }) : t('fx.none')}</span>
  return <span className="fx" title={tip}><b>{t('fx.label')}:</b> {t('fx.after')} {parts.join(' · ')}{e.partial ? ` ${t('fx.partial', { m: Math.round(e.after_minutes) })}` : ''}</span>
}

/** Ред „Ефект“ за един филтър (subject = id на правилото) или за защита на мост (subject = id на моста + guard). */
export function EffectLine({ kind, subject, guard }: { kind: 'filter' | 'guard'; subject: string; guard?: string }) {
  const fx = useEffects(kind)
  const it = (fx.data ?? []).find((x) => x.mark.subject === subject && (kind !== 'guard' || x.mark.detail.guard === guard))
  if (!it) return null
  return <div className="fx-line"><EffectText item={it} /></div>
}

/** Всички последни промени на защитите на един мост с ефекта им. */
export function GuardEffects({ bridgeId }: { bridgeId: string }) {
  useLang()
  const fx = useEffects('guard')
  const L = (fx.data ?? []).filter((x) => x.mark.subject === bridgeId)
  return (
    <div className="fx-box">
      <h3 className="fx-h">{t('fx.guards_title')}</h3>
      {!L.length ? <p className="fx-line fx--dim">{t('fx.guards_empty')}</p>
        : L.map((x) => <div key={x.mark.id} className="fx-line"><b>{x.mark.detail.guard ? t(`noc.g.${x.mark.detail.guard}`) : ''}</b> · <EffectText item={x} /></div>)}
    </div>
  )
}

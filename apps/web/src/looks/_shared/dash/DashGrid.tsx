/* Е1ж — нагласяемо табло (общо за NOC и Метро).
 *  · всяка карта на таблото е елемент с id; подредбата (ред, размер ¼ ⅓ ½ ⅔ цяла, скрити) се пази в профила (prefs.dash[облик])
 *  · ред на старшинство: личната подредба → фабричната от админа (me.dash_defaults) → подредбата от кода
 *  · режим „Нагласи“: дръжка ⠿ (влачене), ◀ ▶ (без мишка), размер, „скрий“; скритите — в лента „Скрити карти“
 *  · админ (admin → configure) може да запише своята подредба като фабрична за потребителите без своя
 * Съдържанието на картите не се пипа — DashGrid само ги нарежда. Нова карта в кода, която я няма в записаната подредба, отива накрая. */
import { useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { api } from '../../../api'
import { setPref, usePrefs } from '../../../core/prefs'
import type { DashLayout, DashSize } from '../../../core/prefs'
import { can } from '../../../core/perms'
import type { Me } from '../../../core/types'
import { useToast } from '../../../components/ui'
import { t, useLang } from '../../../i18n'
import { SceneSound } from '../../../core/motion/SceneBar'
import { motionBus } from '../../../core/motion/bus'
import { openDigest } from '../AwayDigest'
import { useGuideOf } from '../RouteGuide'
import './dash.css'

export interface DashCard {
  id: string
  /** име на картата в режим „Нагласи“ и в лентата на скритите */
  title: string
  size: DashSize
  render: () => ReactNode
}

const SIZES: DashSize[] = ['q', 't', 'h', 'w', 'f']

/** Слива записана подредба с картите от кода: непознатите id отпадат, новите карти отиват накрая. Чиста функция. */
export function mergeLayout(cards: DashCard[], saved?: DashLayout | null): DashLayout {
  const ids = cards.map((c) => c.id)
  const base: DashLayout = { order: ids, size: Object.fromEntries(cards.map((c) => [c.id, c.size])), hidden: [] }
  if (!saved) return base
  const known = new Set(ids)
  const hidden = saved.hidden.filter((x) => known.has(x))
  const order = saved.order.filter((x) => known.has(x) && !hidden.includes(x))
  for (const id of ids) if (!order.includes(id) && !hidden.includes(id)) order.push(id)
  const size = { ...base.size }
  for (const [k, v] of Object.entries(saved.size)) if (known.has(k) && SIZES.includes(v)) size[k] = v
  return { order, size, hidden }
}

/** Подредба отпреди новото табло (няма „Мрежова панорама“) не важи за новите карти — тръгва се от новата фабрична. Чиста функция. */
export const fresh = (cards: { id: string }[], saved?: DashLayout | null): DashLayout | undefined => (!saved || (cards.some((c) => c.id === 'pano') && !saved.order.includes('pano') && !saved.hidden.includes('pano')) ? undefined : saved)

/** Карти, които в момента ги няма (напр. още няма данни), не губят мястото, размера и скриването си при запис. Чиста функция. */
export function keepAbsent(draft: DashLayout, prev: DashLayout | undefined, present: Record<string, unknown>): DashLayout {
  if (!prev) return draft
  const order = [...draft.order], hidden = [...draft.hidden], size = { ...draft.size }
  prev.order.forEach((id, i) => { if (!present[id] && !order.includes(id) && !hidden.includes(id)) order.splice(Math.min(i, order.length), 0, id) })
  prev.hidden.forEach((id) => { if (!present[id] && !hidden.includes(id) && !order.includes(id)) hidden.push(id) })
  Object.entries(prev.size).forEach(([id, v]) => { if (!present[id] && !(id in size)) size[id] = v })
  return { order, size, hidden }
}

export default function DashGrid({ look, me, cards, head, under }: { look: string; me: Me; cards: DashCard[]; /** най-важното, на един ред с „Help“ и „Нагласи“ */ head?: ReactNode; /** разгънатото под него */ under?: ReactNode }) {
  useLang()
  const guide = useGuideOf('dashboard')
  const prefs = usePrefs()
  const toast = useToast()
  const adminDefault = fresh(cards, me.dash_defaults?.[look]), mine = fresh(cards, prefs.dash?.[look])
  const factory = useMemo(() => mergeLayout(cards, adminDefault), [cards, adminDefault])
  const live = useMemo(() => mergeLayout(cards, mine ?? adminDefault), [cards, mine, adminDefault])
  const [draft, setDraft] = useState<DashLayout | null>(null)
  /** „Фабрично“ без други промени след него → махаме личната подредба (за да следва бъдещите промени на админа) */
  const [toFactory, setToFactory] = useState(false)
  const drag = useRef<string | null>(null)
  const [over, setOver] = useState<string | null>(null)
  const lay = draft ?? live
  const byId = Object.fromEntries(cards.map((c) => [c.id, c]))
  const isAdmin = can(me.perms, 'admin', 'configure')
  // дишане на мрежата: рамката на главната сцена пулсира по-бързо, когато пакетите са повече
  const root = useRef<HTMLDivElement | null>(null)
  useEffect(() => {
    const off = motionBus.subscribe(() => {})
    const iv = setInterval(() => { const r = motionBus.rate(); root.current?.style.setProperty('--mv-breath', `${Math.max(0.8, Math.min(6, 3 / (r + 0.3))).toFixed(2)}s`) }, 2000)
    return () => { off(); clearInterval(iv) }
  }, [])

  const move = (id: string, to: number) => { setToFactory(false); setDraft((d) => {
    const cur = d ?? live
    const order = cur.order.filter((x) => x !== id)
    order.splice(Math.max(0, Math.min(order.length, to)), 0, id)
    return { ...cur, order }
  }) }
  const drop = (target: string) => {
    const id = drag.current
    drag.current = null; setOver(null)
    if (!id || id === target) return
    const cur = draft ?? live
    move(id, cur.order.indexOf(target))
  }
  const resize = (id: string, s: DashSize) => { setToFactory(false); setDraft((d) => { const cur = d ?? live; return { ...cur, size: { ...cur.size, [id]: s } } }) }
  const hide = (id: string) => { setToFactory(false); setDraft((d) => { const cur = d ?? live; return { ...cur, order: cur.order.filter((x) => x !== id), hidden: [...cur.hidden, id] } }) }
  const unhide = (id: string) => { setToFactory(false); setDraft((d) => { const cur = d ?? live; return { ...cur, hidden: cur.hidden.filter((x) => x !== id), order: [...cur.order, id] } }) }
  const save = async () => {
    if (!draft) return
    const next = { ...(prefs.dash ?? {}) }
    if (toFactory) delete next[look]; else next[look] = keepAbsent(draft, prefs.dash?.[look], byId)
    try {
      await setPref({ dash: next }, { strict: true })
      toast.push('success', t(toFactory ? 'dash.saved_factory' : 'dash.saved'))
    } catch { toast.push('danger', t('dash.save_err')) }
    setDraft(null); setToFactory(false)
  }
  const saveFactory = async () => {
    const cur = draft ?? live
    try {
      await api('/v1/admin/dash-defaults', { method: 'PUT', body: JSON.stringify({ look, layout: cur }) })
      toast.push('success', t('dash.factory_saved'))
    } catch { toast.push('danger', t('dash.factory_err')) }
  }

  return (
    <div ref={root} className={`dash${draft ? ' dash--edit' : ''}`}>
      <div className="dash-bar">
        <SceneSound />{!draft && head && <div className="dash-lead">{head}</div>}<span className="dash-bar__b">{!draft && guide.button}{!draft && me.role !== 'viewer' && <button type="button" className="dash-btn" title={t('aw.btn_h')} onClick={openDigest}>{t('aw.btn')}</button>}
        {!draft ? (
          <button type="button" className="dash-btn" onClick={() => { setDraft(live); setToFactory(false) }} title={t('dash.edit_h')}>✎ {t('dash.edit')}</button>
        ) : (
          <>
            <span className="dash-bar__say">{t('dash.edit_say')}</span>
            <button type="button" className="dash-btn dash-btn--go" onClick={save}>✓ {t('dash.done')}</button>
            <button type="button" className="dash-btn" onClick={() => { setDraft(null); setToFactory(false) }}>{t('dash.cancel')}</button>
            <button type="button" className="dash-btn" disabled={JSON.stringify(draft) === JSON.stringify(factory)} onClick={() => { setDraft(factory); setToFactory(true) }} title={t('dash.reset_h')}>↺ {t('dash.reset')}</button>
            {isAdmin && <button type="button" className="dash-btn" onClick={saveFactory} title={t('dash.factory_h')}>★ {t('dash.factory')}</button>}
          </>
        )}</span>
      </div>
      {guide.panel}{!draft && under}
      {draft && (
        <div className="dash-tray" aria-label={t('dash.hidden')}>
          <b>{t('dash.hidden')}:</b>
          {lay.hidden.length ? lay.hidden.map((id) => byId[id] && (
            <button key={id} type="button" className="dash-chip" onClick={() => unhide(id)}>+ {byId[id].title}</button>
          )) : <span className="dash-dim">{t('dash.hidden_none')}</span>}
        </div>
      )}
      <div className="dash-grid">
        {lay.order.map((id, i) => {
          const c = byId[id]
          if (!c) return null
          const sz = lay.size[id] ?? c.size
          return (
            <div key={id} onDragEnd={draft ? () => { drag.current = null; setOver(null) } : undefined} className={`dash-item dash-item--${sz}${over === id ? ' dash-item--over' : ''}`} data-dash={id}
              onDragOver={draft ? (e) => { e.preventDefault(); if (over !== id) setOver(id) } : undefined}
              onDragLeave={draft ? () => setOver((o) => (o === id ? null : o)) : undefined}
              onDrop={draft ? (e) => { e.preventDefault(); drop(id) } : undefined}>
              {draft && (
                <div className="dash-tools">
                  <span className="dash-handle" draggable onDragStart={(e) => { drag.current = id; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', id) }}
                    title={t('dash.drag_h')} aria-hidden="true">⠿</span>
                  <b className="dash-tools__t">{c.title}</b>
                  <span className="dash-tools__g" role="group" aria-label={t('dash.size')}>
                    {SIZES.map((s) => (
                      <button key={s} type="button" className={s === sz ? 'on' : ''} aria-pressed={s === sz} onClick={() => resize(id, s)} title={t(`dash.size_${s}_h`)}>{t(`dash.size_${s}`)}</button>
                    ))}
                  </span>
                  <button type="button" onClick={() => move(id, i - 1)} disabled={i === 0} aria-label={t('dash.left')}>◀</button>
                  <button type="button" onClick={() => move(id, i + 1)} disabled={i === lay.order.length - 1} aria-label={t('dash.right')}>▶</button>
                  <button type="button" onClick={() => hide(id)}>👁 {t('dash.hide')}</button>
                </div>
              )}
              <div className="dash-item__body">{c.render()}</div>
            </div>
          )
        })}
      </div>
    </div>
  )
}

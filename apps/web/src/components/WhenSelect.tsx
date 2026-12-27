/* „Кога важи“ (№19): готов избор или свои дни и часове; записва се като прозорец в часовата зона на София. */
import { useState } from 'react'
import { WHEN_PRESETS, fromCron, toCron } from '../core/when'
import { t, useLang } from '../i18n'
import './panels.css'

const D = [1, 2, 3, 4, 5, 6, 7]
const hh = (h: number) => `${String(h).padStart(2, '0')}:00`

export function whenText(c: string | null | undefined): string {
  const p = WHEN_PRESETS.find((x) => x.v === (c ?? '').trim())
  if (p) return t(p.k)
  const w = fromCron(c)
  if (!w) return String(c)
  const days = w.days.length === 7 ? t('when.every') : w.days.map((d) => t(`when.d${d}`)).join(', ')
  return w.from === 0 && w.to === 24 ? days : `${days}, ${hh(w.from)}–${hh(w.to)}`
}

export default function WhenSelect({ value, onSave, onClose, disabled }: { value: string | null; onSave: (cron: string) => void; onClose: () => void; disabled?: boolean }) {
  useLang()
  const [v, setV] = useState((value ?? '').trim())
  const w = fromCron(v)
  const [own, setOwn] = useState(!WHEN_PRESETS.some((p) => p.v === v))
  const cur = w ?? { days: [...D], from: 0, to: 24 }
  return (
    <div className="mgp when">
      <div className="mgp__chips" role="radiogroup" aria-label={t('fm.when_label')}>
        {WHEN_PRESETS.map((p) => <button key={p.k} type="button" role="radio" aria-checked={!own && v === p.v} className={`mgp__chip${!own && v === p.v ? ' on' : ''}`} onClick={() => { setOwn(false); setV(p.v) }}>{t(p.k)}</button>)}
        <button type="button" role="radio" aria-checked={own} className={`mgp__chip${own ? ' on' : ''}`} onClick={() => setOwn(true)}>{t('when.own')}</button>
      </div>
      {own && (w ? (
        <div className="mgp__row">
          <span className="mgp__chips" role="group" aria-label={t('when.days')}>{D.map((d) => { const on = cur.days.includes(d); return <button key={d} type="button" aria-pressed={on} className={`mgp__chip${on ? ' on' : ''}`} onClick={() => { const days = on ? cur.days.filter((x) => x !== d) : [...cur.days, d].sort(); if (days.length) setV(toCron({ ...cur, days })) }}>{t(`when.d${d}`)}</button> })}</span>
          <label>{t('when.from')} <select value={cur.from} style={{ minWidth: 100 }} onChange={(e) => setV(toCron({ ...cur, from: +e.target.value }))}>{Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{hh(h)}</option>)}</select></label>
          <label>{t('when.to')} <select value={cur.to} style={{ minWidth: 100 }} onChange={(e) => setV(toCron({ ...cur, to: +e.target.value }))}>{Array.from({ length: 24 }, (_, h) => <option key={h + 1} value={h + 1}>{hh(h + 1)}</option>)}</select></label>
        </div>
      ) : <label className="mgp__f">{t('when.cron')}<input type="text" value={v} onChange={(e) => setV(e.target.value)} /></label>)}
      <p className="mgp__hint">{t('when.sum', { w: whenText(v) })}</p>
      <div className="mgp__row">
        <button type="button" className="mgp__btn mgp__btn--go" disabled={disabled} onClick={() => onSave(v.trim())}>{t('ui.save')}</button>
        <button type="button" className="mgp__btn" onClick={onClose}>{t('ui.cancel')}</button>
      </div>
    </div>
  )
}

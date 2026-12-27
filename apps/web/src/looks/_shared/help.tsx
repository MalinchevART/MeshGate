/* Помощ вътре в продукта (правилото на собственика за всички продукти):
 *  HelpQ     — видим кръгъл „?“ до всяко число, колона и настройка; тап/фокус/посочване показва обяснението.
 *  usePageGuide — „Как работи тази страница“: какво е, какво се настройва тук, как да започнеш (стъпки),
 *              какво прави системата сама. Начинаещ (първите 3 посещения) → отваря се сам и се крие при
 *              клик другаде; иначе е само „?“ до заглавието.
 * Текстовете идват от i18n (BG/EN); тук няма съдържание, само рамка. */
import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Tip } from '../../components/kit'
import { t } from '../../i18n'
import './help.css'

/* „?“ е <span role="button">, не <button>: стои и вътре в <label> (етикетът остава вързан за полето, не за „?“)
 * и до/в бутон или връзка, без да ги задейства — кликът спира тук. */
const stop = (e: { stopPropagation(): void; preventDefault(): void }) => { e.stopPropagation(); e.preventDefault() }
export function HelpQ({ text, more }: { text: string; more?: string }) {
  return (
    <Tip text={text} more={more}>
      <span role="button" tabIndex={0} className="mg-q" aria-label={t('guide.q_aria')} onClick={stop}
        onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') stop(e) }}>?</span>
    </Tip>
  )
}

/** Декоративното „?“ в плочка с подсказка (Kpi, панел): кликът по него не задейства плочката. */
export function TileQ() {
  return <span className="mg-q mg-q--kpi" aria-hidden onClick={stop}>?</span>
}

/* Поведение (решение на собственика 19.11): помощта не стои отворена. Първите BEGINNER_VISITS посещения на
 * страницата тя се отваря сама (човекът е начинаещ) и се затваря при първия клик извън нея; после
 * е само кръгче „?“ до заглавието, което я отваря при нужда. */
const BEGINNER_VISITS = 3
const KEY = (id: string) => `mg.guide.visits.${id}`
function visitOnce(id: string): number {
  try { const n = Number(localStorage.getItem(KEY(id)) || '0') + 1; localStorage.setItem(KEY(id), String(n)); return n } catch { return 1 }
}

export interface GuideSection { title: string; body?: ReactNode; steps?: ReactNode[] }

/** Връща { button, panel }: бутонът „?“ отива до заглавието на страницата, панелът — под него. */
export function usePageGuide(id: string, sections: GuideSection[], title?: string, more?: ReactNode): { button: ReactNode; panel: ReactNode } {
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLElement | null>(null)
  useEffect(() => { if (visitOnce(id) <= BEGINNER_VISITS) setOpen(true) }, [id])
  useEffect(() => {
    if (!open) return
    // затваря се СЛЕД щракването (click), не при натискането: панелът е в потока на страницата и ако се махне между
    // натискане и пускане, бутонът се измества под мишката и щракването се губи (22.12.2026 — „мъртви“ бутони)
    const close = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setTimeout(() => setOpen(false), 0) }
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    const tm = setTimeout(() => document.addEventListener('click', close, true), 400)
    document.addEventListener('keydown', esc)
    return () => { clearTimeout(tm); document.removeEventListener('click', close, true); document.removeEventListener('keydown', esc) }
  }, [open])
  const label = title ?? t('guide.title')
  const button = (
    more ? <button type="button" className={`ui-btn mg-help${open ? ' on' : ''}`} aria-expanded={open} title={label} onClick={() => setOpen((o) => !o)}>? {t('guide.help_btn')}</button>
      : <button type="button" className={`mg-q mg-q--big ${open ? 'mg-q--on' : ''}`} aria-expanded={open} aria-label={label} title={label}
      onClick={() => setOpen((o) => !o)}>?</button>
  )
  const panel = open ? (
    <section className="mg-guide mg-guide--open" ref={box} aria-label={label}>
      <div className="mg-guide__btn"><span className="mg-q mg-q--big" aria-hidden>?</span><b>{label}</b>
        {more}<button type="button" className="mg-guide__state" onClick={() => setOpen(false)}>{t('guide.hide')}</button></div>
      <div className="mg-guide__body">
        {sections.map((x, i) => (
          <div key={i} className="mg-guide__sec">
            <h3>{x.title}</h3>
            {x.body && <div className="mg-guide__text">{x.body}</div>}
            {x.steps && <ol>{x.steps.map((st, j) => <li key={j}>{st}</li>)}</ol>}
          </div>
        ))}
      </div>
    </section>
  ) : null
  return { button, panel }
}

/* Tip — подсказка при посочване/фокус (правилото на собственика: всеки знак/число обяснява себе си).
 *   <Tip text="…"><span>…</span></Tip>            — прост текст
 *   <Tip content={<>…</>} more="/help">…</Tip>    — богато съдържание + „повече“ линк
 * Достъпно: фокус с клавиатура, Esc затваря, role="tooltip", на допир — тап превключва.
 * Позиционира се във viewport-а (flip ако няма място); само една подсказка е отворена. */
import { rectOf, uiZoom } from '../../core/zoom'
import { cloneElement, isValidElement, useCallback, useEffect, useId, useRef, useState } from 'react'
import type { ReactElement, ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Link } from '../../core/router'
import { t } from '../../i18n'

let closeCurrent: (() => void) | null = null

export interface TipProps {
  text?: string
  content?: ReactNode
  /** маршрут за „повече детайли“ */
  more?: string
  delay?: number
  children: ReactElement
}

export default function Tip({ text, content, more, delay = 120, children }: TipProps) {
  const id = useId()
  const [open, setOpen] = useState(false)
  const [pos, setPos] = useState<{ x: number; y: number; flip: boolean } | null>(null)
  const ref = useRef<HTMLElement | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const hideTimer = useRef<ReturnType<typeof setTimeout> | null>(null)

  const hide = useCallback(() => {
    if (timer.current) clearTimeout(timer.current)
    setOpen(false)
  }, [])

  const show = useCallback(() => {
    if (hideTimer.current) clearTimeout(hideTimer.current)
    if (timer.current) clearTimeout(timer.current)
    timer.current = setTimeout(() => {
      const el = ref.current
      if (!el) return
      const r = rectOf(el), W = window.innerWidth / uiZoom(), H = window.innerHeight / uiZoom()
      const flip = r.bottom + 160 > H
      setPos({ x: Math.min(Math.max(r.left + r.width / 2, 170), W - 170), y: flip ? r.top : r.bottom, flip })
      closeCurrent?.()
      closeCurrent = hide
      setOpen(true)
    }, delay)
  }, [delay, hide])

  const leave = useCallback(() => {
    if (timer.current) clearTimeout(timer.current)
    // кратко забавяне — позволява мишката да стигне до „повече“ линка
    hideTimer.current = setTimeout(hide, more ? 250 : 40)
  }, [hide, more])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') hide() }
    window.addEventListener('keydown', onKey)
    window.addEventListener('scroll', hide, true)
    return () => { window.removeEventListener('keydown', onKey); window.removeEventListener('scroll', hide, true) }
  }, [open, hide])
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); if (hideTimer.current) clearTimeout(hideTimer.current) }, [])

  if (!isValidElement(children)) return children as unknown as ReactElement
  const body = content ?? text
  const child = cloneElement(children as ReactElement<any>, {
    ref: (el: HTMLElement | null) => { ref.current = el },
    onMouseEnter: (e: any) => { (children.props as any).onMouseEnter?.(e); show() },
    onMouseLeave: (e: any) => { (children.props as any).onMouseLeave?.(e); leave() },
    onFocus: (e: any) => { (children.props as any).onFocus?.(e); show() },
    onBlur: (e: any) => { (children.props as any).onBlur?.(e); hide() },
    'aria-describedby': open ? id : undefined,
  })
  return (
    <>
      {child}
      {open && pos && body != null && createPortal(
        <div id={id} role="tooltip" className={`kit-tip${pos.flip ? ' kit-tip--up' : ''}`}
             style={{ left: pos.x, top: pos.y }}
             onMouseEnter={() => { if (hideTimer.current) clearTimeout(hideTimer.current) }} onMouseLeave={hide}>
          <div>{body}</div>
          {more && <Link to={more} className="kit-tip__more" onClick={hide}>{t('kit.tip_more')}</Link>}
        </div>,
        document.body,
      )}
    </>
  )
}

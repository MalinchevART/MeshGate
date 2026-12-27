/* Горният ред. На телефон менюто е зад „☰“ и се затваря при избор. При по-едър текст, английски или тесен екран
 * надписите се свиват на стъпки (fit1 → fit3), вместо редът да излиза извън екрана. */
import { useEffect, useRef, useState } from 'react'
import { useRoute } from '../../core/router'
import { t } from '../../i18n'
import './phone.css'

const STEPS = ['fit1', 'fit2', 'fit3']
export default function PhoneMenu() {
  const [open, setOpen] = useState(false), { path } = useRoute(), btn = useRef<HTMLButtonElement>(null)
  useEffect(() => { setOpen(false) }, [path])
  useEffect(() => { document.documentElement.classList.toggle('mg-menu', open); return () => document.documentElement.classList.remove('mg-menu') }, [open])
  useEffect(() => {
    const top = btn.current?.parentElement
    if (!top) return
    let id = 0
    const over = () => { const r = top.getBoundingClientRect(); return [...top.querySelectorAll(':scope > *, :scope > * > *')].some((e) => e.getBoundingClientRect().right > Math.min(r.right, document.documentElement.clientWidth) + 1) }
    const fit = () => { top.classList.remove(...STEPS); if (innerWidth > 820) for (const s of STEPS) { if (!over()) break; top.classList.add(s) } }
    const soon = () => { cancelAnimationFrame(id); id = requestAnimationFrame(fit) }
    const ro = new ResizeObserver(soon); ro.observe(top)
    const mo = new MutationObserver(soon); mo.observe(top, { childList: true, characterData: true, subtree: true }); mo.observe(document.documentElement, { attributes: true })
    fit()
    return () => { cancelAnimationFrame(id); ro.disconnect(); mo.disconnect() }
  }, [])
  return <button ref={btn} type="button" className="ui-btn ph-menu" aria-expanded={open} aria-label={t('shell.menu')} onClick={() => setOpen(!open)}>{open ? '✕' : '☰'}</button>
}

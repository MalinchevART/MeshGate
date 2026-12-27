/* Отворената страница винаги се вижда в лявото меню: ако редът ѝ е под ръба, само менюто се превърта, не страницата. */
import { useEffect, useRef } from 'react'

export function useActiveInView<T extends HTMLElement>(key: string | undefined) {
  const box = useRef<T | null>(null)
  useEffect(() => {
    const b = box.current, a = b?.querySelector<HTMLElement>('.here a.on, .here a[aria-current="page"]') ?? b?.querySelector<HTMLElement>('a.on, a[aria-current="page"]')
    if (!b || !a || b.scrollHeight <= b.clientHeight) return
    const br = b.getBoundingClientRect(), ar = a.getBoundingClientRect(), pad = 60
    if (ar.bottom > br.bottom - pad) b.scrollTop += ar.bottom - br.bottom + pad
    else if (ar.top < br.top + pad) b.scrollTop -= br.top + pad - ar.top
  }, [key])
  return box
}

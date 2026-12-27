/* Esc затваря прозореца, който е отворен. */
import { useEffect, useRef } from 'react'
export function useEsc(close: (() => void) | null): void {
  const f = useRef(close); f.current = close
  useEffect(() => { const k = (e: KeyboardEvent) => { if (e.key === 'Escape' && f.current) { e.stopPropagation(); f.current() } }; document.addEventListener('keydown', k); return () => document.removeEventListener('keydown', k) }, [])
}

/* Състояние на Ctrl+K палитрата (отваряне отвсякъде: облик, бутон, клавиш). */
import { useSyncExternalStore } from 'react'

let open = false
const ls = new Set<() => void>()
const emit = () => ls.forEach((l) => l())

export function openPalette(): void { open = true; emit() }
export function closePalette(): void { open = false; emit() }
export function togglePalette(): void { open = !open; emit() }
export function usePaletteOpen(): boolean {
  return useSyncExternalStore((cb) => { ls.add(cb); return () => { ls.delete(cb) } }, () => open, () => open)
}

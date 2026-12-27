/* Е1ж — цвят от токен за canvas: 'var(--x)' → истинската стойност от палитрата (през общия резолвер, кеш до смяна на палитрата). */
import { tokenValue } from '../colors'
let palette = ''
const cache = new Map<string, string>()
export function cssColor(c: string): string {
  if (!c.startsWith('var(')) return c
  const p = document.documentElement.getAttribute('data-palette') ?? ''
  if (p !== palette) { palette = p; cache.clear() }
  let v = cache.get(c)
  if (!v) { v = tokenValue(c.slice(4, -1).split(',')[0].trim()); cache.set(c, v) }
  return v
}

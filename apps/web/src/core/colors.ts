/* Стабилен категориен цвят на обект (гейт / мост / канал / зона …).
 *
 * Един и същ ID дава ВИНАГИ един и същ слот (1..12) — таблица, карта, графика, профил.
 * Самите цветове са CSS променливи --cat-1..--cat-12, които всяка палитра дефинира
 * (светла палитра = по-тъмни нюанси, висок контраст = максимално различими).
 * Затова entityColor връща `var(--cat-N)`, а не hex — следва палитрата без прерисуване.
 * За canvas/SVG-атрибути, които не приемат var(): entityColorValue() чете изчисления цвят. */
export const CAT_COUNT = 12

export type EntityKind = 'gateway' | 'bridge' | 'channel' | 'zone' | 'node' | 'filter' | (string & {})

/** FNV-1a 32 bit — малък, бърз и еднакъв във всички среди. */
export function hash32(s: string): number {
  let h = 0x811c9dc5
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i)
    h = Math.imul(h, 0x01000193)
  }
  return h >>> 0
}

export function entityColorIndex(kind: EntityKind, id: string): number {
  return (hash32(`${kind}:${id}`) % CAT_COUNT) + 1
}

export function entityColor(kind: EntityKind, id: string): string {
  return `var(--cat-${entityColorIndex(kind, id)})`
}

/** Изчислен цвят (за canvas/SVG attr). Извън браузър връща '#888'. */
export function entityColorValue(kind: EntityKind, id: string): string {
  if (typeof document === 'undefined') return '#888888'
  const v = getComputedStyle(document.documentElement).getPropertyValue(`--cat-${entityColorIndex(kind, id)}`).trim()
  return v || '#888888'
}

/** Токен от палитрата като стойност (за графики): tokenValue('--accent-primary'). */
export function tokenValue(name: string, fallback = '#888888'): string {
  if (typeof document === 'undefined') return fallback
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback
}

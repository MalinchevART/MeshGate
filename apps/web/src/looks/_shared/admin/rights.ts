/* Чистата логика на правата 0–7 (както app/permissions.py): 4 = вижда, 2 = настройва, 1 = управлява. Тества се без React. */
export const VIEW = 4, SET = 2, RUN = 1
export const BITS = [VIEW, RUN, SET] as const

/** отметка: каквото и да е право включва „вижда“; без „вижда“ няма нищо */
export function toggleBit(n: number, bit: number, on: boolean): number {
  if (bit === VIEW) return on ? n | VIEW : 0
  const x = on ? n | bit : n & ~bit
  return x ? x | VIEW : 0
}
export const levelOf = (acts: string[] | undefined): number => !acts?.length ? 0 : VIEW | (acts.includes('operate') ? RUN : 0) | (acts.includes('configure') ? SET : 0)

export type Levels = Record<string, number>
export const changed = (a: Levels, b: Levels): string[] => Object.keys({ ...a, ...b }).filter((k) => (a[k] ?? 0) !== (b[k] ?? 0))

/** стълбата от app/accounts.py */
const RANK = ['viewer', 'operator', 'admin']
export const outranks = (actor: string, target: string): boolean => RANK.indexOf(actor) > RANK.indexOf(target)

export type Leaf = { path: string; before?: unknown; after?: unknown }
const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v)

/** „преди“ и „след“ → само крайните стойности, които наистина се различават */
export function leaves(before: unknown, after: unknown, path = '', depth = 0): Leaf[] {
  if (depth < 6 && (isObj(before) || isObj(after)) && (before == null || isObj(before)) && (after == null || isObj(after))) {
    const b = (before ?? {}) as Record<string, unknown>, a = (after ?? {}) as Record<string, unknown>
    return [...new Set([...Object.keys(b), ...Object.keys(a)])].flatMap((k) => leaves(b[k], a[k], path ? `${path}.${k}` : k, depth + 1))
  }
  return JSON.stringify(before) === JSON.stringify(after) ? [] : [{ path, before, after }]
}

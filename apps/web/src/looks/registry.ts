/* Регистър на облиците (два: NOC и Метро). Облик = { id, name, Shell, pages?, chartTheme? } (виж types.ts и docs/ui/looks.md).
 * Регистрацията става в looks/index.ts (един ред на облик) — тук няма импорти на облици (без цикли). */
import type { ComponentType } from 'react'
import type { Look, PageProps } from './types'

/** обликът по подразбиране (видим); към него пада и непознато id на облик от стар профил */
export const DEFAULT_LOOK = 'noc'
const registry: Look[] = []
const visible: Look[] = []

export function registerLook(look: Look): void {
  if (!/^[a-z0-9][a-z0-9-]{0,31}$/.test(look.id)) throw new Error(`invalid look id: ${look.id}`)
  const i = registry.findIndex((l) => l.id === look.id)
  if (i >= 0) registry[i] = look
  else registry.push(look)
  visible.length = 0
  visible.push(...registry.filter((l) => !l.hidden))
}

/** Видимите облици (за превключватели; само за четене). */
export const LOOKS: readonly Look[] = visible

export function getLook(id: string | undefined): Look {
  return visible.find((l) => l.id === id) ?? visible.find((l) => l.id === DEFAULT_LOOK) ?? visible[0] ?? registry[0]
}

/** Страницата за маршрут: от облика; ако липсва — от облика по подразбиране (двата облика покриват всички маршрути). */
export function resolvePage(look: Look, routeId: string): ComponentType<PageProps> | undefined {
  return look.pages?.[routeId] ?? registry.find((l) => l.id === DEFAULT_LOOK)?.pages?.[routeId]
}

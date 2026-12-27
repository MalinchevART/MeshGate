/* Менюто се извежда от таблицата на маршрутите и ПРАВАТА на потребителя — обликът само го рисува. */
import { can } from './perms.ts'
import type { Perms } from './perms.ts'
import { GROUP_ORDER, ROUTES } from './routes.ts'
import type { NavGroup, RouteDef } from './routes.ts'

export interface NavSection { group: NavGroup; titleKey: string; items: RouteDef[] }

/** modules: включените програми; без списък (помощта, търсенето на начална страница) не се крие нищо */
export function buildNav(perms: Perms | undefined | null, modules?: string[]): NavSection[] {
  return GROUP_ORDER.map((g) => ({
    group: g,
    titleKey: `nav.group.${g}`,
    items: ROUTES.filter((r) => r.nav && r.group === g && can(perms, r.module, 'view') && (!r.mod || !modules || modules.includes(r.mod))),
  })).filter((s) => s.items.length > 0)
}

/** Първата достъпна страница (ако началната е забранена). */
export function firstAllowed(perms: Perms | undefined | null): string {
  for (const s of buildNav(perms)) if (s.items.length) return s.items[0].path
  return '/me'
}

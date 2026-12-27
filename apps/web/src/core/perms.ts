/* Права от страна на клиента: огледало на матрицата от сървъра (me.perms идва от /v1/auth/me).
 * Това е САМО за показване/скриване — истинската проверка е в API (require_perm). */
export const MODULES = ['dashboard', 'bridges', 'gateways', 'zones', 'nodes', 'packets', 'map',
  'filters', 'routing', 'automation', 'integrations', 'broker', 'sessions', 'audit', 'admin', 'accounts'] as const
export const ACTIONS = ['view', 'operate', 'configure', 'admin'] as const
export type PermModule = (typeof MODULES)[number]
export type PermAction = (typeof ACTIONS)[number]
export type Perms = Record<string, string[]>

/** Кой гледа: стига за всяка проверка на право. */
export interface Rights { role: string; perms: Perms }

export function can(perms: Perms | undefined | null, module: string | undefined, action: PermAction = 'view'): boolean {
  if (!module) return true
  return !!perms?.[module]?.includes(action)
}

/** Може ли този човек да дава/управлява роля: само ако самият той има всичко от нея (огледало на _within_or_403). */
const BASE = ['viewer', 'operator', 'admin']
export function covers(me: { role: string; perms: Perms }, role: { base: string; perms: Perms } | undefined): boolean {
  if (!role) return false
  if (BASE.indexOf(role.base) > BASE.indexOf(me.role)) return false
  return Object.entries(role.perms ?? {}).every(([m, acts]) => acts.every((a) => me.perms?.[m]?.includes(a)))
}

/* Таблица на маршрутите — ЕДИН източник за URL, менюто, правата и старите ?p= връзки.
 * Чист модул (без React) — тества се с node:test. Нов екран = нов ред тук + компонент в облика.
 *
 *  id        — стабилен идентификатор; looks[].pages се ключират по него
 *  path      — шаблон: /bridges/:id (параметри → useRoute().params)
 *  module    — модул от матрицата на правата (виж apps/api/app/permissions.py); без → за всички
 *  group     — секция на менюто; nav:false → не е в менюто (дълбока връзка/детайл)
 *  titleKey  — ключ в i18n речника
 *  legacy    — стари ?p= стойности, които пренасочват тук */
export type NavGroup = 'overview' | 'monitoring' | 'network' | 'automation' | 'integrations' | 'admin' | 'tools'

export interface RouteDef {
  id: string
  path: string
  titleKey: string
  module?: string
  group: NavGroup
  nav: boolean
  icon: string
  legacy?: string[]
  /** Програма от „Съветници“ (отметката „ползвам го“): без нея екранът не се показва в менютата. */
  mod?: string
  /** За детайл-маршрути: кой елемент от менюто остава „активен“. */
  parent?: string
  /** Пази се като „внимание“ в менюто (брояч на аларми). */
  badge?: 'alarm'
}

export const ROUTES: RouteDef[] = [
  { id: 'dashboard', path: '/dashboard', titleKey: 'nav.dashboard', module: 'dashboard', group: 'overview', nav: true, icon: 'overview', legacy: ['overview', 'plan', 'ui'] },
  { id: 'stage', path: '/stage', titleKey: 'nav.stage', module: 'dashboard', group: 'overview', nav: false, parent: 'dashboard', icon: 'overview' },
  { id: 'incident', path: '/incident', titleKey: 'nav.incident', module: 'dashboard', group: 'overview', nav: false, parent: 'dashboard', icon: 'overview' },
  { id: 'anomaly', path: '/anomalies/:id', titleKey: 'nav.anomaly', module: 'dashboard', group: 'overview', nav: false, parent: 'dashboard', icon: 'overview' },
  { id: 'monitor', path: '/monitor', titleKey: 'nav.monitor', module: 'dashboard', group: 'monitoring', nav: true, icon: 'monitor', legacy: ['monitor'], badge: 'alarm' },
  { id: 'monitor-time', path: '/monitor/time', titleKey: 'nav.monitor_time', module: 'dashboard', group: 'monitoring', nav: true, icon: 'monitor-time', legacy: ['monitor-time', 'monitor-utility'] },
  { id: 'monitor-air', path: '/monitor/air', titleKey: 'nav.monitor_air', module: 'dashboard', group: 'monitoring', nav: true, icon: 'monitor-air' },
  { id: 'nodes', path: '/nodes', titleKey: 'nav.nodes', module: 'nodes', group: 'monitoring', nav: true, icon: 'devices', legacy: ['devices'] },
  { id: 'node', path: '/nodes/:id', titleKey: 'nav.node', module: 'nodes', group: 'monitoring', nav: false, parent: 'nodes', icon: 'devices' },
  { id: 'packets', path: '/packets', titleKey: 'nav.packets', module: 'packets', group: 'monitoring', nav: true, icon: 'packets', legacy: ['packets'] },
  { id: 'map', path: '/map', titleKey: 'nav.map', module: 'map', group: 'monitoring', nav: true, icon: 'map', legacy: ['map'] },
  { id: 'points', path: '/points', titleKey: 'nav.points', module: 'zones', group: 'network', nav: true, icon: 'points' },
  { id: 'point', path: '/points/:id', titleKey: 'nav.point', module: 'zones', group: 'network', nav: false, parent: 'points', icon: 'points' },
  { id: 'broker', path: '/broker', titleKey: 'nav.broker', module: 'broker', group: 'network', nav: true, icon: 'broker', legacy: ['broker'] },
  { id: 'bridges', path: '/bridges', titleKey: 'nav.bridges', module: 'bridges', group: 'network', nav: true, icon: 'bridges', legacy: ['bridges'] },
  { id: 'bridge', path: '/bridges/:id', titleKey: 'nav.bridge', module: 'bridges', group: 'network', nav: false, parent: 'bridges', icon: 'bridges' },
  { id: 'gateways', path: '/gateways', titleKey: 'nav.gateways', module: 'gateways', group: 'network', nav: true, icon: 'gateways' },
  { id: 'gateway', path: '/gateways/:gw', titleKey: 'nav.gateway', module: 'gateways', group: 'network', nav: false, parent: 'gateways', icon: 'gateways' },
  { id: 'zones', path: '/zones', titleKey: 'nav.zones', module: 'zones', group: 'network', nav: true, icon: 'zones' },
  { id: 'filters', path: '/filters', titleKey: 'nav.filters', module: 'filters', group: 'network', nav: true, icon: 'filters' },
  { id: 'routing', path: '/routing', titleKey: 'nav.routing', module: 'routing', group: 'network', nav: true, icon: 'routing', legacy: ['routing'] },
  { id: 'automation', path: '/automation', titleKey: 'nav.automation', module: 'automation', group: 'automation', nav: true, icon: 'notifications', legacy: ['notifications'] },
  { id: 'grafana', path: '/automation/grafana', titleKey: 'nav.grafana', module: 'automation', mod: 'grafana', group: 'automation', nav: true, icon: 'integrations' },
  { id: 'n8n', path: '/automation/n8n', titleKey: 'nav.n8n', module: 'automation', mod: 'n8n', group: 'automation', nav: true, icon: 'integrations', legacy: ['n8n'] },
  { id: 'int-ha', path: '/automation/home-assistant', titleKey: 'nav.int_ha', module: 'integrations', mod: 'ha', group: 'automation', nav: true, icon: 'integrations' },
  { id: 'integrations', path: '/integrations', titleKey: 'nav.integrations', module: 'integrations', group: 'integrations', nav: true, icon: 'integrations', legacy: ['integrations'] },
  { id: 'int-setup', path: '/integrations/setup', titleKey: 'nav.int_setup', module: 'integrations', group: 'integrations', nav: true, icon: 'plan' },
  { id: 'int-bridges', path: '/integrations/bridges', titleKey: 'nav.int_bridges', module: 'integrations', group: 'integrations', nav: true, icon: 'bridges' },
  { id: 'int-keys', path: '/integrations/keys', titleKey: 'nav.int_keys', module: 'accounts', group: 'integrations', nav: true, icon: 'profiles' },
  { id: 'admin-users', path: '/admin/users', titleKey: 'nav.admin_users', module: 'accounts', group: 'admin', nav: true, icon: 'profiles' },
  { id: 'admin-roles', path: '/admin/roles', titleKey: 'nav.admin_roles', module: 'accounts', group: 'admin', nav: true, icon: 'system' },
  { id: 'admin-sessions', path: '/admin/sessions', titleKey: 'nav.admin_sessions', module: 'sessions', group: 'admin', nav: true, icon: 'clock' },
  { id: 'admin-audit', path: '/admin/audit', titleKey: 'nav.admin_audit', module: 'audit', group: 'admin', nav: true, icon: 'plan' },
  { id: 'admin-security', path: '/admin/security', titleKey: 'nav.admin_security', module: 'admin', group: 'admin', nav: true, icon: 'system' },
  { id: 'admin-system', path: '/admin/system', titleKey: 'nav.admin_system', module: 'admin', group: 'admin', nav: true, icon: 'broker', legacy: ['system', 'profiles'] },
  { id: 'me', path: '/me', titleKey: 'nav.me', group: 'tools', nav: false, icon: 'profiles' },
  { id: 'help', path: '/help', titleKey: 'nav.help', group: 'tools', nav: false, icon: 'plan' },
  { id: 'nm-control', path: '/nm-control', titleKey: 'nav.nm_control', module: 'integrations', mod: 'nm', group: 'tools', nav: false, icon: 'center' },
  { id: 'wizard', path: '/start', titleKey: 'nav.wizard', group: 'tools', nav: false, icon: 'plan' },
]

export const GROUP_ORDER: NavGroup[] = ['overview', 'monitoring', 'network', 'automation', 'integrations', 'admin']

export const DEFAULT_PATH = '/dashboard'

export interface Resolved {
  route: RouteDef
  params: Record<string, string>
}

/** Шаблон срещу път: '/bridges/:id' + '/bridges/x' → {id:'x'}; без съвпадение → null. */
export function matchPath(pattern: string, path: string): Record<string, string> | null {
  const a = pattern.split('/').filter(Boolean)
  const b = path.split('/').filter(Boolean)
  if (a.length !== b.length) return null
  const params: Record<string, string> = {}
  for (let i = 0; i < a.length; i++) {
    if (a[i].startsWith(':')) {
      try {
        params[a[i].slice(1)] = decodeURIComponent(b[i])
      } catch {
        return null
      }
    } else if (a[i] !== b[i]) return null
  }
  return params
}

export function resolvePath(pathname: string): Resolved | null {
  const clean = pathname.length > 1 ? pathname.replace(/\/+$/, '') : pathname
  if (clean === '/admin') return resolvePath('/admin/users')
  for (const route of ROUTES) {
    const params = matchPath(route.path, clean)
    if (params) return { route, params }
  }
  return null
}

/** Старо ?p=<id> → нов път (запазва останалите параметри, напр. gwbridge). */
export function legacyRedirect(search: string): string | null {
  const q = new URLSearchParams(search)
  const p = q.get('p')
  if (!p) return null
  const route = ROUTES.find((r) => r.legacy?.includes(p))
  if (!route) return null
  q.delete('p')
  const rest = q.toString()
  return route.path + (rest ? `?${rest}` : '')
}

/** Стари адреси без ?p= (махнати страници) → къде водят сега. Ползва се при старт. */
export const PATH_ALIASES: Record<string, string> = {
  '/system': '/admin/system', '/profiles': '/admin/system', '/plan': '/dashboard', '/ui': '/dashboard', '/integrations/home-assistant': '/automation/home-assistant',
  '/monitor/utility': '/monitor/time', '/health': '/broker',
}
export function aliasRedirect(pathname: string): string | null {
  const clean = pathname.length > 1 ? pathname.replace(/\/+$/, '') : pathname
  return PATH_ALIASES[clean] ?? null
}

/** Път от шаблон + параметри: pathFor('bridge', {id:'a b'}) → '/bridges/a%20b'. */
export function pathFor(id: string, params: Record<string, string> = {}): string {
  const r = ROUTES.find((x) => x.id === id)
  if (!r) return DEFAULT_PATH
  return r.path.replace(/:(\w+)/g, (_m, k) => encodeURIComponent(params[k] ?? ''))
}

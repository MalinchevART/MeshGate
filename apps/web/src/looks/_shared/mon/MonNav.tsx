/* Едно меню за „Наблюдение“: същите редове, имена и ред като в лявото меню — и двете се правят от core/routes.ts. */
import { can } from '../../../core/perms'
import type { Rights } from '../../../core/perms'
import { ROUTES } from '../../../core/routes'
import type { RouteDef } from '../../../core/routes'
import { Link } from '../../../core/router'
import { t } from '../../../i18n'
import { useShell } from '../../shellContext'

export default function MonNav({ route, me }: { route: RouteDef | null; me: Rights }) {
  const n = useShell().alarm?.alarm ?? 0
  if (route?.group !== 'monitoring') return null
  const at = route.parent ?? route.id
  return (
    <nav className="ui-tabs mo-nav" aria-label={t('nav.group.monitoring')}>
      {ROUTES.filter((r) => r.group === 'monitoring' && r.nav && can(me.perms, r.module, 'view')).map((r) => (
        <Link key={r.id} to={r.path} className={at === r.id ? 'on' : ''} aria-current={at === r.id ? 'page' : undefined}>{t(r.titleKey)}{r.badge === 'alarm' && n > 0 ? ` · ${n > 99 ? '99+' : n}` : ''}</Link>))}
    </nav>)
}

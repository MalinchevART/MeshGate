/* „Как работи тази страница“ за всяка страница и в двата облика (Е4): рамката е usePageGuide, съдържанието
 * идва от речника по номера на маршрута — g.<маршрут>.what · .set1… · .start1… · .auto (по избор .title).
 * Страница без написан текст не показва нищо; подстраница без свой текст взима текста на родителя си.
 * Страниците със собствено ръководство (OWN) не получават второ. Нова страница = нови ключове в bg.ts/en.ts. */
import type { ReactNode } from 'react'
import type { RouteDef } from '../../core/routes'
import { Link } from '../../core/router'
import { hasKey, t } from '../../i18n'
import { usePageGuide } from './help'
import type { GuideSection } from './help'
import './help.css'

// Сцената е на цял екран (position: fixed) — ръководството ѝ е в самата сцена (LiveStage)
const OWN = new Set(['points', 'point', 'stage'])
const MAX_STEPS = 8

function list(base: string): string[] {
  const out: string[] = []
  for (let i = 1; i <= MAX_STEPS && hasKey(`${base}${i}`); i++) out.push(t(`${base}${i}`))
  return out
}

/** Номерът, под който е написан текстът: самият маршрут или родителят му. */
export function guideId(route: RouteDef | null): string | null {
  if (!route || OWN.has(route.id)) return null
  if (hasKey(`g.${route.id}.what`)) return route.id
  if (route.parent && !OWN.has(route.parent) && hasKey(`g.${route.parent}.what`)) return route.parent
  return null
}

export function guideSections(id: string): GuideSection[] {
  const g = `g.${id}`
  const out: GuideSection[] = [{ title: t('guide.what'), body: <p>{t(`${g}.what`)}</p> }]
  const set = list(`${g}.set`)
  if (set.length) out.push({ title: t('guide.set'), steps: set })
  const start = list(`${g}.start`)
  if (start.length) out.push({ title: t('guide.start'), steps: start })
  if (hasKey(`${g}.auto`)) out.push({ title: t('guide.auto'), body: <p>{t(`${g}.auto`)}</p> })
  return out
}

/** Същото обяснение за страница, която сама си подрежда горния ред (Табло): бутонът и панелът поотделно. */
export const useGuideOf = (id: string) => usePageGuide(id, guideSections(id), undefined, <Link to={`/help?page=${id}`} className="ui-btn ui-btn--sm">{t('guide.in_help')} →</Link>)

/** Еднакъв бутон „? Помощ“ на всяка страница: отваря обяснението на място, а „Виж в Помощ“ води до същата страница там. */
function Guide({ id, page, nav }: { id: string; page: string; nav?: ReactNode }) {
  const title = hasKey(`g.${id}.title`) ? t(`g.${id}.title`) : undefined
  const g = usePageGuide(id, guideSections(id), title, <Link to={`/help?page=${encodeURIComponent(page)}`} className="ui-btn ui-btn--sm">{t('guide.in_help')} →</Link>)
  return <div className="mg-route-guide"><div className="mg-route-guide__bar">{nav}{g.button}</div>{g.panel}</div>
}

export function RouteGuide({ route, nav }: { route: RouteDef | null; nav?: ReactNode }) {
  const id = guideId(route)
  if (!route || route.id === 'help' || route.id === 'stage') return null
  const page = route.nav ? route.id : route.parent ?? route.id
  // „Точки“ и „Тестова мрежа“ имат свое ръководство до заглавието; бутонът ги води към същия текст в „Помощ“
  if (!id) return <div className="mg-route-guide"><div className="mg-route-guide__bar"><Link to={`/help?page=${encodeURIComponent(page)}`} className="ui-btn mg-help">? {t('guide.help_btn')}</Link></div></div>
  return <Guide key={id} id={id} page={page} nav={nav} />
}

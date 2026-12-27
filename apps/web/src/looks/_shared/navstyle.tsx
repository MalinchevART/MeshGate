/* Избор на навигация (важи за NOC и Метро — НЕ е нов облик): „ляво меню“ (както досега) или „горно меню с подменю“
 * (идеята от Неон: горе са главните раздели, отстрани — подменюто на избрания). Изборът е в профила (prefs.viz['nav-style'])
 * и в менюто „Изглед“. Тук са: четене/запис на избора, превключвателят и лентата с разделите. Само токени. */
import { useEffect } from 'react'
import { Link } from '../../core/router'
import { NavIcon, Tip } from '../../components/kit'
import { getPrefs, setPref, usePrefs } from '../../core/prefs'
import type { NavSection } from '../../core/nav'
import type { RouteDef } from '../../core/routes'
import { t } from '../../i18n'
import './navstyle.css'

export type NavStyle = 'rail' | 'top'
const KEY = 'nav-style'

export function useNavStyle(): NavStyle {
  const { viz } = usePrefs()
  return viz?.[KEY] === 'top' ? 'top' : 'rail'
}
export function setNavStyle(v: NavStyle): void {
  void setPref({ viz: { ...getPrefs().viz, [KEY]: v } })
}

/** „ляво меню“ ⇄ „горно меню с подменю“ — два бутона, за профила и менюто „Изглед“ */
export function NavStylePicker({ className = '' }: { className?: string }) {
  const cur = useNavStyle()
  const o: [NavStyle, string, string][] = [['rail', t('nav2.rail'), t('nav2.rail_h')], ['top', t('nav2.top'), t('nav2.top_h')]]
  return (
    <div className={`tn-pick ${className}`.trim()} role="group" aria-label={t('nav2.title')}>
      {o.map(([v, l, h]) => <Tip key={v} text={h}><button type="button" className={v === cur ? 'on' : ''} aria-pressed={v === cur} onClick={() => setNavStyle(v)}>{l}</button></Tip>)}
    </div>)
}

/** разделът (групата) на маршрута; null за „инструменти“ (профил, помощ, съветник) */
export function groupOf(route: RouteDef | null, nav: NavSection[]): string | null {
  const g = route?.group
  return g && nav.some((s) => s.group === g) ? g : null
}

/** горната лента: по един таб на раздел (иконата на първата му страница), точка при аларми; подменюто отстрани го рисува шелът */
export function TopTabs({ nav, route, alarmCount, variant }: { nav: NavSection[]; route: RouteDef | null; alarmCount: number; variant: 'noc' | 'sp' }) {
  const g = groupOf(route, nav)
  return (
    <nav className={`tn tn--${variant}`} aria-label={t('shell.menu')}>
      {nav.map((s) => {
        const on = s.group === g, first = s.items[0]
        const alarm = alarmCount > 0 && s.items.some((i) => i.badge === 'alarm')
        return (
          <Link key={s.group} to={first.path} className={on ? 'on' : ''} aria-current={on ? 'page' : undefined}>
            <NavIcon id={first.icon} /><span>{t(s.titleKey)}</span>{alarm && <b className="tn-dot" title={t('alarm.count', { n: alarmCount, h: 24 })} />}
          </Link>)
      })}
    </nav>)
}

/* ---------- свиване на главните менюта ---------- *
 * Отворено е менюто, в което си; другите се разпъват с щракване. Изборът е в профила: viz['nav-<меню>'] = open | shut. */
const FK = (g: string) => `nav-${g}`
export function useNavFold(nav: NavSection[], cur: string | null) {
  const { viz } = usePrefs()
  const st = (g: string) => viz?.[FK(g)]
  const isOpen = (g: string) => { const s = nav.find((x) => x.group === g); return (s?.items.length ?? 0) < 2 || st(g) === 'open' || (g === cur && st(g) !== 'shut') }
  const save = (v: Record<string, string | undefined>) => { const n = { ...getPrefs().viz }; for (const [k, x] of Object.entries(v)) { if (x) n[FK(k)] = x; else delete n[FK(k)] } void setPref({ viz: n }) }
  // влязъл си в меню, което беше свито нарочно → пак се вижда къде си
  useEffect(() => { if (cur && getPrefs().viz?.[FK(cur)] === 'shut') save({ [cur]: undefined }) }, [cur])
  const all = nav.every((s) => isOpen(s.group))
  return { isOpen, all, toggle: (g: string) => save({ [g]: isOpen(g) ? (g === cur ? 'shut' : undefined) : 'open' }), setAll: (on: boolean) => save(Object.fromEntries(nav.map((s) => [s.group, on ? 'open' : undefined]))) }
}
export type NavFold = ReturnType<typeof useNavFold>
export const FoldAll = ({ f }: { f: NavFold }) => <button type="button" className="ui-btn ui-btn--sm nv-all" onClick={() => f.setAll(!f.all)}>{f.all ? `− ${t('nav.fold_all')}` : `+ ${t('nav.open_all')}`}</button>
/** заглавието на меню: бутон, който го свива; точката казва, че вътре има аларми */
export function FoldHead({ f, s, no, alarm }: { f: NavFold; s: NavSection; no?: string; alarm?: boolean }) {
  const on = f.isOpen(s.group), body = <>{no && <b>{no}</b>}<span>{t(s.titleKey)}</span></>
  if (s.items.length < 2) return <span className="nv-h">{body}</span>
  return <button type="button" className="nv-h" aria-expanded={on} onClick={() => f.toggle(s.group)}>{body}{!on && alarm && <b className="tn-dot" />}<i aria-hidden>{on ? '▾' : '▸'}</i></button>
}

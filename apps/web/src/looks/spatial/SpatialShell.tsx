/* Шел „Пространствен“: менюто е метро схема — всеки раздел е линия, всеки екран — спирка; горе е лентата с търсене и превключвателите;
 * на екраните, които зависят от времето, е „Машината на времето“. */
import { ServerTag } from '../../components/ServerTag'
import SceneBar from '../../core/motion/SceneBar'
import ScopeSwitch, { ScopeNote } from '../_shared/ScopeSwitch'
import PhoneMenu from '../_shared/PhoneMenu'
import { useActiveInView } from '../_shared/activeInView'
import IncidentButton from '../../components/IncidentButton'
import { BrandMark } from '../../components/Brand'
import { LangSwitch, LegendButton, LookSwitch, NavIcon, PaletteSwitch , BuildTag} from '../../components/kit'
import { LiveIndicator } from '../../components/ui'
import { Link, navigate } from '../../core/router'
import { can } from '../../core/perms'
import { setPref, usePrefs } from '../../core/prefs'
import type { TextSize } from '../../core/prefs'
import { entityColor } from '../../core/colors'
import { fmtDateTime, t, useLang } from '../../i18n'
import { moodClass, useMood } from '../_shared/mood'
import { useShell } from '../shellContext'
import type { ShellProps } from '../types'
import { FoldAll, FoldHead, NavStylePicker, TopTabs, groupOf, useNavFold, useNavStyle } from '../_shared/navstyle'
import { NetProvider, useNetCtx } from './net'
import { useAttention } from './attention'
import { useEffect, useRef, useState } from 'react'
import { setAt, setPlaying, useSpatial } from './store'
import { dayHhmm } from '../_shared/fmt'
import { flashTo } from '../../core/flash'


/** „Изглед ▾“ — палитра, облик, език и размер на текста в едно меню (хедърът остава на един ред и на 1366) */
function ViewMenu() {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const h = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false) }
    const k = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', h); document.addEventListener('keydown', k)
    return () => { document.removeEventListener('mousedown', h); document.removeEventListener('keydown', k) }
  }, [open])
  return (
    <div className="sp-view" ref={ref}>
      <button type="button" className="sp-btn" aria-expanded={open} onClick={() => setOpen(!open)}>◐ {t('sp2.view')} ▾</button>
      {open && (
        <div className="sp-view__pop" role="dialog" aria-label={t('sp2.view')}>
          <div><span>{t('sw.palette')}</span><PaletteSwitch /></div>
          <div><span>{t('nav2.title')}</span><NavStylePicker /></div>
          <div><span>{t('sw.look')}</span><LookSwitch /></div>
          <div><span>{t('sw.language')}</span><LangSwitch /></div>
          <div><span>{t('sp.textsize')}</span><TextSizeSw /></div>
          <div className="mv-inmenu"><span>{t('mv.scene')}</span><SceneBar /></div>
          <div><span>{t('build.title')}</span><BuildTag full /></div>
        </div>
      )}
    </div>
  )
}

/** брояч „N неща чакат теб“ → таблото (кутията на вниманието) */
function Waiting() {
  const net = useNetCtx()
  const { cards } = useAttention(net)
  const n = cards.length
  const bad = cards.filter((c) => c.tone === 'bad').length
  return (
    <button type="button" className={`sp-wait${bad ? ' sp-wait--bad' : n ? ' sp-wait--warn' : ''}`} onClick={() => { navigate('/dashboard'); setTimeout(() => flashTo('sp-att', { behavior: 'smooth', block: 'start' }), 60) }} title={t('sp2.wait_h')}>
      <b>{n}</b> {n === 1 ? t('sp2.wait_1') : t('sp2.wait_n')}
    </button>
  )
}

function Alarm() {
  const { alarm, alarmError } = useShell()
  const n = alarm?.alarm ?? 0
  const unknown = alarm == null || (alarmError != null && n === 0)
  const tone = unknown ? 'muted' : n > 0 ? 'danger' : 'ok'
  const text = unknown ? t('alarm.unknown') : n > 0 ? t('alarm.count', { n: n > 99 ? '99+' : n, h: alarm!.hours }) : t('alarm.none')
  const tip = alarm?.lastAlarmTs != null && n > 0 ? t('alarm.last', { time: fmtDateTime(new Date(alarm.lastAlarmTs).toISOString()) }) : t('alarm.click')
  return <button type="button" className={`sp-alarm sp-alarm--${tone}`} onClick={() => navigate('/monitor#events')} title={tip}><i />{text}</button>
}

function TextSizeSw() {
  const { text_size } = usePrefs()
  const o: { v: TextSize; l: string }[] = [{ v: 'small', l: 'A−' }, { v: 'normal', l: 'A' }, { v: 'large', l: 'A+' }, { v: 'xl', l: 'A++' }]
  return <div className="sp-seg" role="group" aria-label={t('sp.textsize')} title={t('sp.textsize')}>{o.map((x) => <button key={x.v} type="button" className={x.v === text_size ? 'on' : ''} onClick={() => setPref({ text_size: x.v })}>{x.l}</button>)}</div>
}

export default function SpatialShell({ route, children }: ShellProps) {
  useLang()
  const { me, nav, live, logout, openPassword, openPalette, alarm, defaultPassword } = useShell()
  const sp = useSpatial()
  const alarmCount = alarm?.alarm ?? 0
  const mood = useMood()
  const activeId = route?.parent ?? route?.id
  const topNav = useNavStyle() === 'top'
  const curGroup = groupOf(route, nav)
  const fold = useNavFold(nav, curGroup)
  const rail = useActiveInView<HTMLElement>(route?.id)
    return (
    <NetProvider>
    <div className={`sp ${moodClass(mood)}${sp.at != null ? ' sp--past' : ''}${topNav ? ' sp--topnav' : ''}`}>
      {defaultPassword && <div className="sp-banner">{t('shell.default_password')} <button type="button" onClick={openPassword}>{t('pw.title')}</button> <Link to="/start">{t('sp.wizard.open')}</Link></div>}
      <header className="sp-top">
        <PhoneMenu />
        <Link to="/dashboard" className="sp-brand" aria-label="MeshGate"><BrandMark size={36} /><span><b>Mesh<i>Gate</i></b><em>{t('sp.brand_sub')}</em></span><ServerTag /></Link>
        {sp.at != null && (
          <button type="button" className="sp-pastchip" onClick={() => { setPlaying(false); setAt(null) }} title={t('sp.time.back_now')}>⏱ {t('sp.time.past_chip')} · {dayHhmm(sp.at)} <b>{t('sp.time.back_now')} ●</b></button>
        )}
        <ScopeSwitch />
        <div className="sp-sp" />
        <div className="sp-tools">
          <span className="sp-online" title={t('shell.live_hint')}><LiveIndicator state={live.state} pulsing={live.pulsing} compact /> <em>{live.state === 'live' ? t('sp.online') : t('sp.offline')}</em></span>
          <button type="button" className="stage-open" onClick={() => navigate('/stage')} title={t('stage.open.tip')}>{t('stage.open')}</button>
            <button type="button" className="sp-btn sp-search" onClick={openPalette} title={t('pal.title')}>⌕ <span>{t('shell.search')}</span> <kbd>Ctrl K</kbd></button>
          <IncidentButton canAct={can(me.perms, 'dashboard', 'operate')} className="sp-btn" />
          <Waiting />
          <Alarm />
          <LegendButton />
          <ViewMenu />
          <Link to="/me" className="sp-user" title={t('shell.user_hint', { user: me.username, role: me.role_name })}><span className="sp-user__av">{me.username.slice(0, 1).toUpperCase()}</span><span className="sp-user__t"><b>{me.username}</b><em>{me.role_name}</em></span></Link>
          <button type="button" className="sp-btn sp-btn--icon" onClick={logout} title={t('shell.logout')} aria-label={t('shell.logout')}>⏻</button>
        </div>
      </header>
      {topNav && <TopTabs nav={nav} route={route} alarmCount={alarmCount} variant="sp" />}
      <div className="sp-body">
        <aside className="sp-side" ref={rail} aria-label={t('shell.menu')}>
          <nav>
            {!topNav && <FoldAll f={fold} />}
            {nav.map((s, si) => {
              if (topNav && s.group !== curGroup) return null
              const col = `var(--cat-${[1, 4, 2, 3, 6, 5][si % 6]})`
              return (
                <section key={s.group} className={`sp-line${s.group === curGroup ? ' here' : ''}`} style={{ ['--lc' as any]: col }}>
                  <h3><i />{topNav ? t(s.titleKey) : <FoldHead f={fold} s={s} alarm={alarmCount > 0 && s.items.some((r) => r.badge === 'alarm')} />}</h3>
                  {(topNav || fold.isOpen(s.group)) && <ul>
                    {s.items.map((r) => {
                      const on = activeId === r.id
                      return (
                        <li key={r.id}>
                          <Link to={r.path} className={on ? 'on' : ''} aria-current={on ? 'page' : undefined}>
                            <b className="sp-stop" aria-hidden="true" /><NavIcon id={r.icon} /><span>{t(r.titleKey)}</span>
                            {r.badge === 'alarm' && alarmCount > 0 && <em className="sp-bdg">{alarmCount > 99 ? '99+' : alarmCount}</em>}
                          </Link>
                        </li>
                      )
                    })}
                  </ul>}
                </section>
              )
            })}
            <section className={`sp-line sp-line--tools${route?.group === 'tools' ? ' here' : ''}`} style={{ ['--lc' as any]: entityColor('zone', 'tools') }}>
              <h3><i />{t('sp.tools')}</h3>
              <ul>
                {([['me', '/me', 'nav.me', 'profiles'], ['wizard', '/start', 'nav.wizard', 'plan'], ['help', '/help', 'nav.help', 'plan']] as const).map(([id, p, k, ic]) => (
                  <li key={id}><Link to={p} className={route?.id === id ? 'on' : ''}><b className="sp-stop" aria-hidden="true" /><NavIcon id={ic} /><span>{t(k)}</span></Link></li>
                ))}
                {can(me.perms, 'integrations') && me.modules?.includes('nm') && <li><Link to="/nm-control" className={route?.id === 'nm-control' ? 'on' : ''} title={t('shell.center_hint')}><b className="sp-stop" aria-hidden="true" /><NavIcon id="center" /><span>N&amp;M Control</span></Link></li>}
              </ul>
            </section>
          </nav>
        </aside>
        <main className="sp-main"><ScopeNote />{children}</main>
      </div>
    </div>
    </NetProvider>
  )
}

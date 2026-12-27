/* Шел „NOC“: тясна лява релса (икона + етикет), тъмна горна лента-пулт, под нея компактният „Пулс на мрежата“,
 * който важи за ВСЯКА страница (четката му е общият филтър). Стенен режим (клавиш W / F11): без релса и инструменти,
 * едър шрифт, подредба за телевизор. */
import { ServerTag } from '../../components/ServerTag'
import SceneBar from '../../core/motion/SceneBar'
import ScopeSwitch, { ScopeNote } from '../_shared/ScopeSwitch'
import PhoneMenu from '../_shared/PhoneMenu'
import { useActiveInView } from '../_shared/activeInView'
import { useEffect, useState } from 'react'
import { BrandMark } from '../../components/Brand'
import { LangSwitch, LegendButton, LookSwitch, NavIcon, PaletteSwitch, Tip , BuildTag} from '../../components/kit'
import { LiveIndicator } from '../../components/ui'
import { Link, flashWhenReady, navigate } from '../../core/router'
import { can } from '../../core/perms'
import { setPref, usePrefs } from '../../core/prefs'
import type { TextSize } from '../../core/prefs'
import { fmtDateTime, t, useLang } from '../../i18n'
import { useShell } from '../shellContext'
import { moodClass, useMood } from '../_shared/mood'
import type { ShellProps } from '../types'
import { FoldAll, FoldHead, NavStylePicker, TopTabs, groupOf, useNavFold, useNavStyle } from '../_shared/navstyle'
import IncidentButton from '../../components/IncidentButton'
import { AttentionProvider, openAtt, useAttention } from './attention'
import Pulse from './Pulse'
import Wall from './Wall'
import { nocSetFocus, nocSetWall, nocSetWin, nocTick, useNoc } from './store'
import { clock } from './viz'

function Waiting() {
  const { cards, all } = useAttention()
  const { alarm } = useShell()
  const n = cards.length
  const danger = cards.some((c) => c.sev === 'danger')
  const tone = n === 0 ? 'ok' : danger ? 'danger' : 'warn'
  const tip = `${t('noc.waiting.tip')}${alarm?.alarm ? ` · ${t('alarm.count', { n: alarm.alarm, h: alarm.hours })}` : ''}${all.length > n ? ` · ${t('noc.att.snoozed', { n: all.length - n })}` : ''}`
  return <button type="button" className={`noc-alarm noc-alarm--${tone}`} onClick={() => { openAtt(); navigate('/dashboard'); flashWhenReady('att') }} title={tip}><i />{n === 1 ? t('noc.waiting_1') : n ? t('noc.waiting', { n }) : t('noc.waiting.none')}</button>
}

function TextSize() {
  const { text_size } = usePrefs()
  const o: { v: TextSize; l: string }[] = [{ v: 'small', l: 'A−' }, { v: 'normal', l: 'A' }, { v: 'large', l: 'A+' }, { v: 'xl', l: 'A++' }]
  return <div className="noc-seg" role="group" aria-label={t('noc.textsize')} title={t('noc.textsize')}>{o.map((x) => <button key={x.v} type="button" className={x.v === text_size ? 'on' : ''} onClick={() => setPref({ text_size: x.v })}>{x.l}</button>)}</div>
}

export function toggleWall(on?: boolean) {
  const next = on ?? !document.documentElement.classList.contains('noc-wall-on')
  nocSetWall(next)
  try {
    if (next && !document.fullscreenElement) void document.documentElement.requestFullscreen?.().catch(() => {})
    if (!next && document.fullscreenElement) void document.exitFullscreen?.().catch(() => {})
  } catch { /* fullscreen is optional */ }
}

function NocShellInner({ route, children }: ShellProps) {
  const lang = useLang()
  const { me, nav, live, logout, openPassword, openPalette, alarm, defaultPassword } = useShell()
  const { wall, win, focus, now } = useNoc()
  const [sound, setSound] = useState(() => { try { return localStorage.getItem('mg_noc_sound') === '1' } catch { return false } })
  const setSnd = (v: boolean) => { setSound(v); try { localStorage.setItem('mg_noc_sound', v ? '1' : '0') } catch { /* ok */ } }
  const alarmCount = alarm?.alarm ?? 0
  const isDash = route?.id === 'dashboard'
  const navStyle = useNavStyle()
  const topNav = navStyle === 'top' && !wall
  const curGroup = groupOf(route, nav)
  const fold = useNavFold(nav, curGroup)
  const rail = useActiveInView<HTMLElement>(route?.id)
  const railNav = topNav ? nav.filter((x) => x.group === curGroup) : nav

  useEffect(() => { const id = setInterval(nocTick, 5000); return () => clearInterval(id) }, [])
  useEffect(() => { document.documentElement.classList.toggle('noc-wall-on', wall) }, [wall])
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tg = e.target as HTMLElement | null
      if (tg && /^(INPUT|TEXTAREA|SELECT)$/.test(tg.tagName)) return
      if (e.ctrlKey || e.metaKey || e.altKey) return
      if (e.key === 'w' || e.key === 'W') toggleWall()
      else if (e.key === 'f' || e.key === 'F') toggleWall()
      else if (e.key === 'Escape') { nocSetWin(null); nocSetFocus({}) }
    }
    const onFs = () => { if (!document.fullscreenElement && document.documentElement.classList.contains('noc-wall-on') && false) nocSetWall(false) }
    window.addEventListener('keydown', onKey); document.addEventListener('fullscreenchange', onFs)
    return () => { window.removeEventListener('keydown', onKey); document.removeEventListener('fullscreenchange', onFs); document.documentElement.classList.remove('noc-wall-on') }
  }, [])

  const mood = useMood()
  const focusKey = (Object.keys(focus) as (keyof typeof focus)[]).find((k) => focus[k])
  const dateLine = new Date(now).toLocaleDateString(lang === 'bg' ? 'bg-BG' : 'en-GB', { weekday: 'short', day: 'numeric', month: 'short' })

  return (
    <div className={`noc-shell ${moodClass(mood)}${wall ? ' noc-shell--wall' : ''}${topNav ? ' noc-shell--topnav' : ''}`}>
      {defaultPassword && !wall && <div className="noc-banner">{t('shell.default_password')} <button onClick={openPassword}>{t('pw.title')}</button></div>}
      <header className="noc-top">
        {!wall && <PhoneMenu />}
        <Link to="/dashboard" className="noc-brand" aria-label="MeshGate"><BrandMark size={28} /><span>Mesh<b>Gate</b></span><em>NOC</em><ServerTag /></Link>
        <div className="noc-clock" title={t('shell.live_hint')}>
          <strong>{clock(now, true)}</strong><span>{dateLine}</span>
          <LiveIndicator state={live.state} pulsing={live.pulsing} compact />
        </div>
        {(win || focusKey) && (
          <div className="noc-filters" aria-live="polite">
            <span className="noc-dim">{t('noc.crossfilter')}</span>
            {win && <button type="button" className="noc-chip noc-chip--on" onClick={() => nocSetWin(null)}>⏱ {clock(win.from)}–{clock(win.to)} ×</button>}
            {focusKey && <button type="button" className="noc-chip noc-chip--on" onClick={() => nocSetFocus({})}>◎ {t(`noc.f.${focusKey}`)}: {focus[focusKey]!.length > 14 ? `${focus[focusKey]!.slice(0, 8)}…` : focus[focusKey]} ×</button>}
          </div>
        )}
        <ScopeSwitch />
        <div className="noc-sp" />
        {!wall && (
          <div className="noc-tools">
            <button type="button" className="stage-open" onClick={() => navigate('/stage')} title={t('stage.open.tip')}>{t('stage.open')}</button>
            <button type="button" className="noc-btn" onClick={openPalette} title={t('pal.title')}>{t('shell.search')} <kbd>Ctrl K</kbd></button>
            <IncidentButton canAct={can(me.perms, 'dashboard', 'operate')} className="noc-btn" />
            <Waiting />
            <LegendButton />
            <ViewMenu />
            <Tip text={t('noc.wall.hint')}><button type="button" className="noc-btn noc-btn--wall" onClick={() => toggleWall()}>▣ {t('noc.wall')}</button></Tip>
            <Link to="/me" className="noc-user" title={t('shell.user_hint', { user: me.username, role: me.role_name })}>{me.username}<span>{me.role_name}</span></Link>
            <button type="button" className="noc-btn" onClick={logout}>{t('shell.logout')}</button>
          </div>
        )}
        {wall && (<div className="noc-tools"><Waiting /><button type="button" className="noc-btn" onClick={() => toggleWall(false)}>✕ {t('noc.wall.exit')}</button></div>)}
      </header>
      {topNav && <TopTabs nav={nav} route={route} alarmCount={alarmCount} variant="noc" />}
      <div className="noc-body">
        {!wall && (
          <aside className="noc-rail" ref={rail}>
            <nav aria-label={t('shell.menu')}>
              {!topNav && <FoldAll f={fold} />}
              {railNav.map((s, si) => (
                <section key={s.group} className={`noc-rail__sec${s.group === curGroup ? ' here' : ''}`}>
                  <h3>{topNav ? t(s.titleKey) : <FoldHead f={fold} s={s} no={String(si + 1).padStart(2, '0')} alarm={alarmCount > 0 && s.items.some((r) => r.badge === 'alarm')} />}</h3>
                  {(topNav || fold.isOpen(s.group)) && s.items.map((r) => {
                    const active = route?.id === r.id || route?.parent === r.id
                    return (
                      <Link key={r.id} to={r.path} className={active ? 'on' : ''} aria-current={active ? 'page' : undefined}>
                        <NavIcon id={r.icon} /><span>{t(r.titleKey)}</span>
                        {r.badge === 'alarm' && alarmCount > 0 && <b className="noc-rail__badge">{alarmCount > 99 ? '99+' : alarmCount}</b>}
                      </Link>
                    )
                  })}
                </section>
              ))}
              <section className="noc-rail__sec">
                <Link to="/help" className={route?.id === 'help' ? 'on' : ''}><NavIcon id="plan" /><span>{t('nav.help')}</span></Link>
                {can(me.perms, 'integrations') && me.modules?.includes('nm') && <Link to="/nm-control" className={route?.id === 'nm-control' ? 'on' : ''} title={t('shell.center_hint')}><NavIcon id="center" /><span>N&amp;M Control</span></Link>}
              </section>
            </nav>
          </aside>
        )}
        <main className="noc-main">
          {wall ? <Wall sound={sound} onSound={setSnd} /> : (
            <>
              <ScopeNote />
              {!isDash && <Pulse kind="page" />}
              {children}
            </>
          )}
        </main>
      </div>
    </div>
  )
}

/** Изглед: език, палитра, облик, размер на текста — под един бутон, за да се побере горната лента на 1366 px */
function ViewMenu() {
  const [open, setOpen] = useState(false)
  useEffect(() => {
    if (!open) return
    const off = (e: MouseEvent) => { if (!(e.target as HTMLElement).closest('.noc-view')) setOpen(false) }
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', off); document.addEventListener('keydown', esc)
    return () => { document.removeEventListener('mousedown', off); document.removeEventListener('keydown', esc) }
  }, [open])
  return (
    <div className="noc-view">
      <button type="button" className="noc-btn" aria-expanded={open} onClick={() => setOpen(!open)}>◐ {t('noc.view')} ▾</button>
      {open && (
        <div className="noc-view__pop" role="dialog" aria-label={t('noc.view')}>
          <div><span>{t('noc.textsize')}</span><TextSize /></div>
          <div><span>{t('me.palette')}</span><PaletteSwitch /></div>
          <div><span>{t('nav2.title')}</span><NavStylePicker /></div>
          <div><span>{t('me.look')}</span><LookSwitch /></div>
          <div><span>{t('me.language')}</span><LangSwitch /></div>
          <div className="mv-inmenu"><span>{t('mv.scene')}</span><SceneBar /></div>
          <div><span>{t('build.title')}</span><BuildTag full /></div>
        </div>
      )}
    </div>
  )
}

export default function NocShell(p: ShellProps) {
  const { me } = useShell()
  return <AttentionProvider me={me}><NocShellInner {...p} /></AttentionProvider>
}

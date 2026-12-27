// MeshGate — built by the N&M Control team.
// Корен: сесия (вход / изтичане → вход), предпочитания, router, облик (look) и Ctrl+K.
import { RouteGuide } from './looks/_shared/RouteGuide'
import MonNav from './looks/_shared/mon/MonNav'
import { Component, Suspense, useCallback, useEffect, useMemo, useState } from 'react'
import { api, UNAUTHORIZED_EVENT } from './api'
import { usePacketStream } from './components/ui'
import CommandPalette from './components/kit/CommandPalette'
import ProfileAlerts from './components/ProfileAlerts'
import { buildNav, firstAllowed } from './core/nav'
import { openPalette } from './core/palette'
import { can } from './core/perms'
import { loadServerPrefs, onLogout, usePrefs } from './core/prefs'
import { Link, navigate, useBootRedirect, useRoute } from './core/router'
import type { Me } from './core/types'
import { useAnomalyCount } from './hooks/useAnomalyCount'
import AwayDigest from './looks/_shared/AwayDigest'
import { getLook, resolvePage } from './looks'
import { ShellContext } from './looks/shellContext'
import type { ShellData } from './looks/shellContext'
import ChangePassword from './pages/ChangePassword'
import { serverTitle, useServerName } from './core/server'
import Login from './pages/Login'
import SetupJournal from './looks/_shared/SetupJournal'
import { t, useLang } from './i18n'
import { refreshNames } from './names'

// Me живее в core/types.ts — ре-експорт, за да останат страниците с `import type { Me } from '../App'`
export type { Me }

/** Авариен кожух: грешка в ЕДНА страница не бели целия интерфейс. */
class PageBoundary extends Component<{ children: React.ReactNode }, { err: string | null }> {
  state = { err: null as string | null }
  static getDerivedStateFromError(e: any) { return { err: String(e?.message || e) } }
  render() {
    if (this.state.err) {
      return (
        <div className="panel">
          <div className="error">{t('ui.page_error', { err: this.state.err })}</div>
          <button onClick={() => location.reload()}>{t('ui.reload')}</button>
        </div>
      )
    }
    return this.props.children
  }
}

export default function App() {
  const [me, setMe] = useState<Me | null | 'loading'>('loading')

  const refreshMe = useCallback(async () => {
    try {
      const m = await api<Me>('/v1/auth/me')
      loadServerPrefs(m.prefs)
      void refreshNames()   // имената са готови преди първата таблица (етикет вместо ID)
      setMe(m)
    } catch {
      onLogout()
      setMe(null)
    }
  }, [])

  useEffect(() => { refreshMe() }, [refreshMe])
  // сесията изтече / е прекратена (от всяка заявка) → екран за вход; адресът остава и след вход се връща там
  useEffect(() => {
    const h = () => { onLogout(); setMe(null) }
    window.addEventListener(UNAUTHORIZED_EVENT, h)
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, h)
  }, [])
  const lang = useLang()

  if (me === 'loading') return <div className="center muted">{t('ui.loading')}</div>
  if (!me) return <Login onOk={refreshMe} />
  // при смяна на езика страниците се зареждат наново — и текстовете от сървъра идват на новия език
  return <Authed key={lang} me={me} refreshMe={refreshMe} />
}

function Authed({ me, refreshMe }: { me: Me; refreshMe: () => Promise<void> }) {
  const lang = useLang()
  const server = useServerName()
  const prefs = usePrefs()
  const rt = useRoute()
  const [pwOpen, setPwOpen] = useState(false)

  const home = prefs.start_page && matchAllowed(prefs.start_page, me) ? prefs.start_page : firstAllowed(me.perms)
  useBootRedirect(home)

  const live = usePacketStream()
  const { summary: alarm, error: alarmError } = useAnomalyCount({ hours: 24, intervalMs: 10_000, source: 'critical-events' })
  const nav = useMemo(() => buildNav(me.perms, me.modules), [me.perms, me.modules])

  const logout = useCallback(async () => {
    try { await api('/v1/auth/logout', { method: 'POST' }) } catch { /* вече няма сесия */ }
    onLogout()
    navigate('/', { replace: true })
    location.reload()
  }, [])

  const shell: ShellData = useMemo(() => ({
    me, refreshMe, nav, alarm, alarmError, live: { state: live.state, pulsing: live.pulsing }, logout,
    openPassword: () => setPwOpen(true), openPalette, defaultPassword: me.default_password,
  }), [me, refreshMe, nav, alarm, alarmError, live.state, live.pulsing, logout])

  useEffect(() => {
    document.title = rt.route ? `${t(rt.route.titleKey)} · ${serverTitle()}` : serverTitle()
  }, [rt.route, lang, server])

  const look = getLook(prefs.look)
  const route = rt.route
  let page: React.ReactNode
  if (!route) {
    page = <div className="panel"><h1 className="h-page">404</h1><p>{t('ui.not_found', { path: rt.path })}</p><Link to={home}>{t('ui.go_home')}</Link></div>
  } else if (!can(me.perms, route.module)) {
    page = <div className="panel"><h1 className="h-page">403</h1><p>{t('ui.forbidden', { module: route.module ?? '' })}</p><Link to={home}>{t('ui.go_home')}</Link></div>
  } else {
    const Page = resolvePage(look, route.id)
    page = Page ? <Page me={me} route={route} params={rt.params} query={rt.query} /> : null
  }

  return (
    <ShellContext.Provider value={shell}>
      <look.Shell route={route} params={rt.params}>
        <PageBoundary key={rt.path}>
          <Suspense fallback={<div className="muted">{t('ui.loading')}</div>}>
            <div key={lang}>{route && route.id !== 'dashboard' && can(me.perms, route.module) && <RouteGuide route={route} nav={<MonNav route={route} me={me} />} />}{page}</div>
          </Suspense>
        </PageBoundary>
      </look.Shell>
      <AwayDigest me={me} look={look.id} onSeen={() => void refreshMe()} />
      <CommandPalette me={me} />
      <ProfileAlerts me={me} />
      {me.must_change_password && <ChangePassword forced onClose={() => {}} onDone={refreshMe} />}
      {pwOpen && !me.must_change_password && <ChangePassword onClose={() => setPwOpen(false)} onDone={refreshMe} />}
      <SetupJournal me={me} look={look.id} />
    </ShellContext.Provider>
  )
}

function matchAllowed(path: string, me: Me): boolean {
  return buildNav(me.perms).some((s) => s.items.some((r) => r.path === path))
}

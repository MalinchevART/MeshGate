/* Малък history-базиран router (без зависимост): реални пътища, назад/напред, дълбоки връзки.
 *   navigate('/bridges/abc')            — нова история
 *   navigate('/map', { replace: true }) — без нов запис
 *   <Link to="/packets">…</Link>        — <a href> с прихващане на клика (Ctrl/средно копче работят)
 *   useRoute() → { path, query, route, params }
 * Старите ?p=… връзки се пренасочват веднъж при старт (legacyRedirect в routes.ts). */
import { forwardRef } from 'react'
import { useEffect, useSyncExternalStore } from 'react'
import type { AnchorHTMLAttributes, MouseEvent } from 'react'
import { DEFAULT_PATH, aliasRedirect, legacyRedirect, resolvePath } from './routes.ts'
import type { Resolved, RouteDef } from './routes.ts'

import { EVT, navigate, snapshot } from './go.ts'
export { flashWhenReady, navigate } from './go.ts'

function subscribe(cb: () => void): () => void {
  window.addEventListener('popstate', cb)
  window.addEventListener(EVT, cb)
  return () => {
    window.removeEventListener('popstate', cb)
    window.removeEventListener(EVT, cb)
  }
}

export interface RouteState {
  path: string
  query: URLSearchParams
  route: RouteDef | null
  params: Record<string, string>
}

export function useRoute(): RouteState {
  const snap = useSyncExternalStore(subscribe, snapshot, snapshot)
  const [path, search = ''] = [snap.split('?')[0], snap.includes('?') ? snap.slice(snap.indexOf('?')) : '']
  const r: Resolved | null = resolvePath(path)
  return { path, query: new URLSearchParams(search), route: r?.route ?? null, params: r?.params ?? {} }
}

/** Монтира се веднъж в корена: ?p= пренасочване и "/" → начална страница. */
export function useBootRedirect(home: string): void {
  useEffect(() => {
    const legacy = legacyRedirect(location.search)
    const alias = aliasRedirect(location.pathname)
    if (legacy) navigate(legacy, { replace: true })
    else if (alias) navigate(alias + location.search, { replace: true })
    else if (location.pathname === '/' || location.pathname === '') navigate(home || DEFAULT_PATH, { replace: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
}

export const Link = forwardRef<HTMLAnchorElement, { to: string } & AnchorHTMLAttributes<HTMLAnchorElement>>(function Link({ to, onClick, children, ...rest }, ref) {
  const click = (e: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(e)
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
    if (rest.target && rest.target !== '_self') return
    e.preventDefault()
    navigate(to)
  }
  return <a ref={ref} href={to} onClick={click} {...rest}>{children}</a>
})

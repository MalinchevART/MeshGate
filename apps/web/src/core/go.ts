/* Навигация без React (тества се с node:test): navigate() + котва след # → превърта и осветява раздела на целевата
 * страница, щом се появи. Повод — обходът 04.12: връзки към раздел далеч надолу (ядро, пренасочване, изход към ефира)
 * отваряха страницата отгоре и кликът изглеждаше мъртъв. */
import { flashTo } from './flash.ts'

export const EVT = 'mg:navigate'

export function snapshot(): string {
  return location.pathname + location.search
}

/** Котва след # = раздел на целевата страница: превърта и го осветява, щом се появи (данните идват след рендера). */
export function flashWhenReady(id: string, tries = 60): void {   // до ~9 с — профилите се зареждат бавно
  if (typeof document === 'undefined' || !id) return
  // първият опит е СЛЕД рендера на новата страница: иначе при /gateways/A → /gateways/B#gw-mode
  // би светнал разделът на старата страница, който след миг изчезва
  window.setTimeout(() => tryFlash(id, tries), 60)
}
function tryFlash(id: string, tries: number): void {
  const el = document.getElementById(id)
  if (el && el.isConnected !== false) { flashTo(id, { behavior: 'smooth', block: 'center' }); return }
  if (tries > 0) window.setTimeout(() => tryFlash(id, tries - 1), 150)
}

export function navigate(to: string, opts: { replace?: boolean; keepScroll?: boolean } = {}): void {
  const at = to.indexOf('#')
  const hash = at >= 0 ? to.slice(at + 1) : ''
  const bare = at >= 0 ? to.slice(0, at) : to
  if (bare === snapshot()) { if (hash) flashWhenReady(decodeURIComponent(hash)); return }
  if (opts.replace) history.replaceState(null, '', bare)
  else history.pushState(null, '', bare)
  window.dispatchEvent(new Event(EVT))
  if (hash) flashWhenReady(decodeURIComponent(hash))
  else if (!opts.keepScroll) window.scrollTo?.(0, 0)
}

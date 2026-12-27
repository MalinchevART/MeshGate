import { motionAttr } from './motion/level'
import type { MotionPref } from './motion/level'
/* Предпочитания на потребителя: език, палитра, облик, начална страница, известия, размер на текста.
 * Малък глобален стор (без контекст): usePrefs() в компонент, setPref() навсякъде.
 *  · преди вход се пазят в localStorage (за екрана за вход)
 *  · след вход идват от /v1/auth/me (prefs) и всяка промяна се записва в профила (PUT /v1/auth/prefs)
 *  · ефекти: език → i18n, палитра → <html data-palette>, размер на текста → zoom */
import { useSyncExternalStore } from 'react'
import { api } from '../api'
import { setLang } from '../i18n'
import type { Lang } from '../i18n'
import { PALETTE_IDS, paletteCss } from '../theme/palettes.ts'
import type { PaletteId } from '../theme/palettes.ts'

export type TextSize = 'small' | 'normal' | 'large' | 'xl'
/** Е1ж: колко движение и колко обяснения (живият език на графиките) */
/** auto — като Windows (при „намалено движение“ = спокойно); full — живо ВИНАГИ, и при „намалено движение“ (изричен избор) */
export type Motion = MotionPref
export type Explain = 'beginner' | 'expert'
/** Е1ж: подредба на нагласяемото табло за един облик (q=¼, t=⅓, h=½, f=цяла) */
export type DashSize = 'q' | 't' | 'h' | 'w' | 'f'
export interface DashLayout { order: string[]; size: Record<string, DashSize>; hidden: string[] }
export interface Prefs {
  language: Lang
  palette: PaletteId
  look: string
  start_page: string
  text_size: TextSize
  /** избран изглед на VizSwitch по id на визуализацията */
  viz: Record<string, string>
  /** Е1ж: подредбата на таблото по облик; липсващ облик = фабричната */
  dash: Record<string, DashLayout>
  /** Е1ж: закачени обекти на Панорамата — ключ (core, g:!id, b:id) → [x, y] като дял от ширината/височината */
  pano: Record<string, [number, number]>
  /** хъбът на „Интеграции“: местата на квадратчетата, дял от ширината/височината */
  hub: Record<string, [number, number]>
  motion: Motion
  explain: Explain
  notifications: { critical: boolean; anomalies: boolean; digest: boolean; sound: boolean }
}

const LS = 'mg_prefs'
const DEFAULTS: Prefs = {
  language: 'bg', palette: 'nm-dark', look: 'noc', start_page: '/dashboard', text_size: 'normal', viz: {}, dash: {}, pano: {}, hub: {}, motion: 'auto', explain: 'beginner',
  notifications: { critical: true, anomalies: true, digest: false, sound: false },
}
const ZOOM: Record<TextSize, string> = { small: '0.88', normal: '1', large: '1.15', xl: '1.3' }

let state: Prefs = { ...DEFAULTS }
let loggedIn = false
/** език, избран на екрана за вход: важи и след влизането (иначе профилът го връща обратно) */
let pickedLang: Lang | null = null
const listeners = new Set<() => void>()

function readLocal(): Partial<Prefs> {
  try {
    const p = JSON.parse(localStorage.getItem(LS) || '{}') as Partial<Prefs> & { _v?: number }
    // Е1ж: преди „Като Windows“ локално се пазеше подразбиращото се motion 'full' — то не е изричен избор → махаме го веднъж
    if (!p._v) { if (p.motion === 'full') delete p.motion; p._v = 2; try { localStorage.setItem(LS, JSON.stringify(p)) } catch { /* private mode */ } }
    delete p._v
    return p
  } catch { return {} }
}
function writeLocal(p: Prefs) {
  try { localStorage.setItem(LS, JSON.stringify({ ...p, _v: 2 })) } catch { /* private mode */ }
}

function applyEffects(p: Prefs) {
  setLang(p.language)
  const root = document.documentElement
  root.setAttribute('data-palette', PALETTE_IDS.includes(p.palette) ? p.palette : 'nm-dark')
  root.setAttribute('data-look', p.look)
  // Е1ж: „намалено движение“ на Windows/браузъра прави „пълно“ на „спокойно“
  const reduce = typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches
  root.setAttribute('data-motion', motionAttr(p.motion, reduce))
  ;(document.body.style as any).zoom = ZOOM[p.text_size] ?? '1'
  root.style.setProperty('--z', ZOOM[p.text_size] ?? '1')   // височините „колкото екрана“ в стиловете се делят на него
}

function commit(next: Prefs) {
  state = next
  applyEffects(next)
  writeLocal(next)
  listeners.forEach((l) => l())
}

/** Веднъж при старт (преди рендера): инжектира палитрите и прилага последните локални предпочитания. */
export function initTheme(): void {
  if (!document.getElementById('mg-palettes')) {
    const st = document.createElement('style')
    st.id = 'mg-palettes'
    st.textContent = paletteCss()
    document.head.appendChild(st)
  }
  const local = readLocal()
  const lang = local.language ?? (navigator.language?.toLowerCase().startsWith('bg') ? 'bg' : 'en')
  commit({ ...DEFAULTS, ...local, language: lang as Lang, notifications: { ...DEFAULTS.notifications, ...(local.notifications ?? {}) } })
}

/** Идва от /v1/auth/me след вход: сървърните предпочитания са по-силни от локалните. */
export function loadServerPrefs(serverPrefs: Partial<Prefs> | undefined): void {
  loggedIn = true
  const sp = { ...(serverPrefs ?? {}) }
  const picked = pickedLang
  pickedLang = null
  const save = picked !== null && picked !== sp.language
  if (picked) sp.language = picked
  commit({ ...state, ...sp, text_size: (sp.text_size as TextSize) ?? state.text_size,
    notifications: { ...state.notifications, ...(sp.notifications ?? {}) } })
  if (save) void setPref({ language: picked as Lang })
}

export function onLogout(): void { loggedIn = false }

// Е1ж: смяна на „намалено движение“ в Windows се вижда веднага, без презареждане
if (typeof matchMedia === 'function') {
  try { matchMedia('(prefers-reduced-motion: reduce)').addEventListener('change', () => { applyEffects(state); state = { ...state }; listeners.forEach((l) => l()) /* нов обект → React ререндерира (Панорама, слоевете с частици) */ }) } catch { /* стар браузър */ }
}

export function getPrefs(): Prefs { return state }

/** Промяна (и запис в профила, ако си вписан). Връща promise само за обработка на грешка. */
export async function setPref(patch: Partial<Prefs>, opts?: { strict?: boolean }): Promise<void> {
  commit({ ...state, ...patch, notifications: { ...state.notifications, ...(patch.notifications ?? {}) } })
  if (!loggedIn) { if (patch.language) pickedLang = patch.language; return }
  try {
    await api('/v1/auth/prefs', { method: 'PUT', body: JSON.stringify(patch) })
  } catch (err) {
    /* остава локално; следващата промяна ще опита пак. strict (Е1ж: табло, Панорама) — грешката стига до екрана */
    if (opts?.strict) throw err
  }
}

export function usePrefs(): Prefs {
  return useSyncExternalStore((cb) => { listeners.add(cb); return () => { listeners.delete(cb) } }, getPrefs, getPrefs)
}

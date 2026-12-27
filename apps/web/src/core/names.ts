/* ============================================================================
 * Етикет на възел — ЧИСТА логика (без React/мрежа), еднаква с бекенда
 * (apps/api/app/names.py :: resolve_entry). Правилото на собственика: „да виждам
 * имена на нодове, не айдита — навсякъде“.
 *
 * Ред на предимство (origin):
 *   alias ✎ > nodeinfo > mapreport ≈ > old 🕓 > external 🌐 > самото ID (безименен).
 *   Измислени имена НЯМА — безименният възел се показва с номера си (решение 15.11).
 * Фабрично име („Meshtastic 3d5a“, quality=default) = „няма име“.
 * Готовият етикет може да дойде от API-то (/v1/names: title/origin/…, вкл. съставения
 * „Непознат до <гейт> · модел · роля“); за ID, което API-то не знае, етикетът се смята
 * тук — временно име от две думи, ДЕТЕРМИНИРАНО от ID-то (същият хеш и списъци като бекенда).
 * ID-то е само за подсказка/профил — тук никога не става заглавие.
 * ========================================================================== */


import { translate } from '../i18n/core.ts'
import type { Lang } from '../i18n/core.ts'

export type NameOrigin = 'alias' | 'nodeinfo' | 'mapreport' | 'old' | 'external' | 'unnamed' | 'none'

/** Ред от /v1/names (всички полета освен short/long/quality/alias са по избор — стар сървър). */
export interface NameEntry {
  short: string | null
  long: string | null
  quality?: string | null
  alias?: string | null
  title?: string
  origin?: NameOrigin
  mark?: string
  note?: string | null
  temporary?: boolean
  short_id?: string
  badge?: string
  hw?: string | null
  role?: string | null
  old_days?: number | null
}

export interface NodeLabel {
  id: string
  /** готовото име за показване (никога голо ID за възел) */
  title: string
  badge: string
  origin: NameOrigin
  /** знак за произхода: ✎ ≈ 🕓 🌐 или '' */
  mark: string
  temporary: boolean
  /** „от преди N дни“ (само за origin=old) */
  note: string | null
  shortId: string
  short: string | null
  long: string | null
  alias: string | null
  quality: string
  hw: string | null
  role: string | null
  /** подсказка: произход + ID (единственото място за ID освен профила) */
  tip: string
  /** има ли истинско име (а не измислен етикет) */
  real: boolean
}

export const NODE_ID_RE = /^![0-9a-f]{8}$/
const DEFAULT_RE = /^meshtastic [0-9a-f]{4}$/i

export function fnv1a32(s: string): number {
  let h = 0x811c9dc5
  const bytes = new TextEncoder().encode(s)
  for (let i = 0; i < bytes.length; i++) {
    h ^= bytes[i]
    h = Math.imul(h, 0x01000193)
  }
  return h >>> 0
}

export function shortIdOf(id: string): string {
  return (id ?? '').toLowerCase().replace(/^!/, '').slice(-4)
}

const MARKS: Partial<Record<NameOrigin, string>> = { alias: '✎', mapreport: '≈', old: '🕓', external: '🌐' }

function badgeOf(src: string): string {
  const enc = new TextEncoder()
  let out = ''
  let used = 0
  const seg = typeof Intl !== 'undefined' && 'Segmenter' in Intl
    ? Array.from(new (Intl as any).Segmenter(undefined, { granularity: 'grapheme' }).segment(src), (x: any) => x.segment as string)
    : Array.from(src)
  for (const g of seg) {
    const b = enc.encode(g).length
    if (used + b > 4) break
    out += g
    used += b
  }
  return out || '?'
}

/** Етикет на възел. `e` е редът от /v1/names (или undefined за непознат ID). */
export function labelFor(idIn: string | null | undefined, e: NameEntry | undefined, lang: Lang): NodeLabel {
  const id = (idIn ?? '').toLowerCase()
  const t = (k: string, v?: Record<string, string | number>) => translate(lang, k, v)
  const alias = e?.alias ?? null
  const isDefault = e?.quality === 'default' || (!!e?.long && DEFAULT_RE.test(e.long) && !e?.origin)
  const own = isDefault ? null : (e?.long || e?.short || null)
  let origin: NameOrigin
  let title: string
  let note: string | null = null
  if (e?.origin) {
    // готов етикет от сървъра (знае гейта, модела, ролята, историята)
    origin = e.origin
    title = e.title ?? id
    if (origin === 'old' && e.old_days != null) note = t('name.old_days', { n: e.old_days })
  } else if (alias) { origin = 'alias'; title = alias }
  else if (own) { origin = 'nodeinfo'; title = own }
  else if (!NODE_ID_RE.test(id)) { origin = 'none'; title = idIn ?? '—' }
  else { origin = 'unnamed'; title = idIn ?? id }
  const real = origin !== 'unnamed' && origin !== 'none'
  const bare = idIn ?? '—'
  const tip = real
    ? `${t(`name.origin.${origin}`)} · ${bare}`
    : `${t(`name.origin.${origin}`)} · ${bare}`
  return {
    id: bare, title, badge: real ? (e?.badge && e.badge !== '?' ? e.badge : badgeOf(e?.short || title)) : '?',
    origin, mark: MARKS[origin] ?? '', temporary: false, note,
    shortId: shortIdOf(id), short: e?.short ?? null, long: e?.long ?? null, alias,
    quality: e?.quality ?? (own ? 'ok' : 'unknown'), hw: e?.hw ?? null, role: e?.role ?? null, tip, real,
  }
}

/** Текст с „гол“ възел-ID: `!` + 8 hex (за тестове и за useNodeText). */
export const BARE_ID_RE = /![0-9a-fA-F]{8}\b/g

/** Всяко `!xxxxxxxx` в текста става име (titleOf), а „Име (!id)“ не се превръща в „Име (Име)“:
 *  скоба, чието съдържание вече стои непосредствено преди нея, се маха. */
export function idsToNames(s: string | null | undefined, titleOf: (id: string) => string): string {
  const out = (s ?? '').replace(BARE_ID_RE, (m) => titleOf(m))
  return out.replace(/\s*\(([^()]+)\)/g, (m, inner: string, off: number) => (out.slice(0, off).endsWith(inner.trim()) ? '' : m))
}

/** Какво се показва, когато викащият подава и собствено име (напр. от API-то за гейтове).
 *  Истинско име от резолвера печели; иначе подаденото име — но само ако не е голо ID и не е
 *  фабрично („Meshtastic 3d5a“); иначе етикетът на резолвера. */
export function pickName(L: NodeLabel, given: string | null | undefined, id: string): { text: string; mark: string; temp: boolean } {
  const g = given && given.toLowerCase() !== (id ?? '').toLowerCase() && !DEFAULT_RE.test(given) && !NODE_ID_RE.test(given.toLowerCase()) ? given : null
  if (L.real || !g) return { text: L.title, mark: L.mark, temp: false }
  return { text: g, mark: '', temp: false }
}

/* ============================================================================
 * MeshGate · Т36: имена на възлите — ОБОБЩЕНО през целия фронтенд.
 * ----------------------------------------------------------------------------
 * За ЧОВЕКА името е главното (кратко → дълго), ID-то (!hex) е второстепенно.
 * Една карта, кеширана на ниво модул (споделена между всички страници,
 * refresh на 60s от първия консуматор); няма prop-drilling.
 * ========================================================================== */
import { useEffect, useState } from 'react'
import { api } from './api'
import { getLang, subscribeLang } from './i18n/core.ts'
import { idsToNames, labelFor, pickName } from './core/names'
import type { NameEntry, NodeLabel } from './core/names'

type NameMap = Record<string, NameEntry>

let cache: NameMap = {}
let cacheAt = 0
let cacheLang = ''
let lastErrorAt = 0
let inflight: Promise<void> | null = null

const TTL_MS = 60_000
const ERROR_COOLDOWN_MS = 5_000

async function ensure() {
  // свеж кеш → нищо; скорошна грешка → кратка пауза (без hammering),
  // НО не 60 s — иначе след login имената чакат минута (живо установено)
  if (cacheAt && cacheLang === getLang() && Date.now() - cacheAt < TTL_MS) return
  if (lastErrorAt && Date.now() - lastErrorAt < ERROR_COOLDOWN_MS) return
  if (inflight) return inflight
  const lang = getLang()
  inflight = api<NameMap>(`/v1/names?lang=${lang}&all=1`)
    .then((m: NameMap) => { cache = m ?? {}; cacheAt = Date.now(); cacheLang = lang; lastErrorAt = 0 })
    .catch(() => { lastErrorAt = Date.now() }) // transient — пазим старата карта
    .finally(() => { inflight = null })
  return inflight
}

/** Единственото място, което решава КАК се показва възел (виж core/names.ts).
 *  title = готовото име (никога голо ID), badge = значка („?“ за измислен етикет),
 *  ID-то е само в tip / профила. main/sub — съвместимост със старите страници. */
export type NodeName = {
  badge: string
  title: string
  id: string
  quality: string
  alias: string | null
  // съвместимост със съществуващите страници
  main: string
  sub: string | null
  tip: string
  /** целият етикет: origin, mark (✎ ≈ 🕓 🌐), temporary, note, shortId … */
  label: NodeLabel
  mark: string
  origin: NodeLabel['origin']
  temporary: boolean
}

export function resolveNode(id: string | null | undefined, e: NameEntry | undefined): NodeName {
  const L = labelFor(id, e, getLang())
  const main = L.real && L.origin === 'nodeinfo' ? (L.short ?? L.title) : L.title
  const sub = L.origin === 'nodeinfo' && L.short && L.long && L.long !== L.short ? L.long : null
  return { badge: L.badge, title: L.title, id: L.id, quality: L.quality, alias: L.alias,
           main, sub, tip: L.tip, label: L, mark: L.mark, origin: L.origin, temporary: L.temporary }
}

/** Непрехвърлим към hook: етикет по ID от споделения кеш (без прерисуване при пристигане на кеша). */
export function peekLabel(id: string | null | undefined): NodeLabel {
  return labelFor(id, cache[(id ?? '').toLowerCase()], getLang())
}

const subs = new Set<() => void>()

function useNamesRefresh() {
  const [, bump] = useState(0)
  useEffect(() => {
    void ensure().then(() => bump((n) => n + 1))
    const t = setInterval(() => { void ensure().then(() => bump((n) => n + 1)) }, TTL_MS)
    // смяна на езика → ново зареждане (етикетите са по език) и прерисуване
    const sub = () => bump((n) => n + 1)
    subs.add(sub)
    const off = subscribeLang(() => { void ensure().then(() => bump((n) => n + 1)); bump((n) => n + 1) })
    return () => { clearInterval(t); off(); subs.delete(sub) }
  }, [])
}

/** hook: id → {badge,title,id,quality,alias,label,…} (+ main/sub/tip за старите страници). */
export function useNodeNames(): (id: string | null | undefined) => NodeName {
  useNamesRefresh()
  return (id) => resolveNode(id, cache[(id ?? '').toLowerCase()])
}

/** hook: id → NodeLabel (етикетът без остатъци от старото API). */
export function useNodeLabel(): (id: string | null | undefined) => NodeLabel {
  useNamesRefresh()
  return (id) => labelFor(id, cache[(id ?? '').toLowerCase()], getLang())
}

/** hook: текст → същия текст, в който всяко !xxxxxxxx става име (временно, ако няма
 *  истинско). Чиста текстова замяна за теми/съобщения/журнали; ID-то остава само в профила. */
export function useNodeText(): (s: string | null | undefined) => string {
  useNamesRefresh()
  return (s) => idsToNames(s, (m) => labelFor(m, cache[m.toLowerCase()], getLang()).title)
}

/** Име за показване като ТЕКСТ: (id, подадено име?) → етикет. Хук — прерисува при пристигане на кеша. */
export function useNodeTitle(): (id: string | null | undefined, given?: string | null) => string {
  useNamesRefresh()
  return (id, given) => pickName(labelFor(id, cache[(id ?? '').toLowerCase()], getLang()), given, id ?? '').text
}

/** След запис (прякор) — презареди кеша на имената и прерисувай всички потребители. */
export async function refreshNames(): Promise<void> {
  cacheAt = 0
  await ensure()
  subs.forEach((f) => f())
}

/** Не-hook вариант (за помощни функции на модулно ниво): викащият компонент трябва да е абониран
 *  (извикай useNodeTitle()/useNodeLabel() в него), иначе имената пристигат при следващия рендер. */
export function peekTitle(id: string | null | undefined, given?: string | null): string {
  return pickName(labelFor(id, cache[(id ?? '').toLowerCase()], getLang()), given, id ?? '').text
}

/** Не-hook: текст със !xxxxxxxx -> с имена (за помощни функции; виж peekTitle за абонирането). */
export function peekText(s: string | null | undefined): string {
  return idsToNames(s, (m) => labelFor(m, cache[m.toLowerCase()], getLang()).title)
}

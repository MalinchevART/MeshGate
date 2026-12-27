/* CommandPalette (Ctrl+K): търсене в страници, обекти (гейтове, мостове, възли), помощ и команди
 * (език, палитра, облик). Монтира се ВЕДНЪЖ в приложението — обликът не се грижи за нея, само може
 * да извика openPalette() от свой бутон. */
import { useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { HELP, helpHay } from '../../core/help'
import { useLive } from '../../core/live'
import { closePalette, togglePalette, usePaletteOpen } from '../../core/palette'
import { can } from '../../core/perms'
import { setPref } from '../../core/prefs'
import { navigate } from '../../core/router'
import { pathFor, ROUTES } from '../../core/routes'
import type { Me } from '../../core/types'
import { LOOKS } from '../../looks/registry'
import { t, useLang } from '../../i18n'
import { PALETTE_IDS, PALETTES } from '../../theme/palettes'
import { profilePath } from './EntityChip'
import { peekTitle, peekLabel, useNodeTitle } from '../../names'

interface Item { key: string; group: string; title: string; sub?: string; run: () => void; hay: string }

/** Прост подреден скор: всички думи трябва да присъстват; ранно съвпадение и начало на дума печелят. */
export function score(hay: string, q: string): number {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean)
  if (!words.length) return 1
  const h = hay.toLowerCase()
  let s = 0
  for (const w of words) {
    const i = h.indexOf(w)
    if (i < 0) return 0
    s += 10 - Math.min(i, 9) + (i === 0 || h[i - 1] === ' ' ? 5 : 0)
  }
  return s
}

export default function CommandPalette({ me }: { me: Me }) {
  const open = usePaletteOpen()
  const lang = useLang()
  const [q, setQ] = useState('')
  const [idx, setIdx] = useState(0)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); togglePalette() }
    }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [])
  useEffect(() => { if (open) { setQ(''); setIdx(0); setTimeout(() => inputRef.current?.focus(), 0) } }, [open])

  // обекти — само докато палитрата е отворена и само ако имаш право за модула
  const gws = useLive<any>('/v1/gateways', { enabled: open && can(me.perms, 'gateways'), maxAge: 60_000 })
  const brs = useLive<any[]>('/v1/bridges', { enabled: open && can(me.perms, 'bridges'), maxAge: 60_000 })
  const devs = useLive<any[]>('/v1/devices', { enabled: open && can(me.perms, 'nodes'), maxAge: 60_000 })

  const items: Item[] = useMemo(() => {
    const out: Item[] = []
    const go = (p: string) => () => { closePalette(); navigate(p) }
    for (const r of ROUTES) {
      if (r.path.includes(':') || !can(me.perms, r.module) || (r.mod && me.modules && !me.modules.includes(r.mod))) continue
      out.push({ key: `r:${r.id}`, group: t('pal.pages'), title: t(r.titleKey), sub: r.path, run: go(r.path), hay: `${t(r.titleKey)} ${r.path}` })
    }
    for (const g of gws.data?.gateways ?? []) {
      const nm = g.name || g.long_name || ''
      out.push({ key: `g:${g.gateway_id}`, group: t('pal.gateways'), title: peekTitle(g.gateway_id, nm), sub: peekLabel(g.gateway_id).tip.split(' · ')[0], run: go(profilePath('gateway', g.gateway_id)!), hay: `${nm} ${g.gateway_id}` })
    }
    for (const b of brs.data ?? []) {
      out.push({ key: `b:${b.id}`, group: t('pal.bridges'), title: b.name, sub: b.remote_host, run: go(profilePath('bridge', b.id)!), hay: `${b.name} ${b.remote_host}` })
    }
    for (const d of devs.data ?? []) {
      const nm = d.long_name || d.short_name || ''
      if (!nm && !String(d.external_id).startsWith('!')) continue
      out.push({ key: `n:${d.id}`, group: t('pal.nodes'), title: peekTitle(d.external_id, nm), sub: peekLabel(d.external_id).tip.split(' · ')[0], run: go(profilePath('node', d.external_id)!), hay: `${nm} ${d.external_id}` })
    }
    for (const h of HELP) {
      out.push({ key: `h:${h.id}`, group: t('pal.help'), title: t(h.titleKey), sub: t(h.bodyKey).slice(0, 90), run: go(`${pathFor('help')}?topic=${h.id}`), hay: helpHay(h, t) })
    }
    // i18n-ignore: думите за търсене са на двата езика
    out.push({ key: 'c:lang', group: t('pal.commands'), title: t('pal.switch_lang'), run: () => { closePalette(); setPref({ language: lang === 'bg' ? 'en' : 'bg' }) }, hay: 'език language bg en' })
    for (const p of PALETTE_IDS) {
      // i18n-ignore
      out.push({ key: `c:pal:${p}`, group: t('pal.commands'), title: t('pal.palette', { name: PALETTES[p].name[lang] }), run: () => { closePalette(); setPref({ palette: p }) }, hay: `палитра palette ${PALETTES[p].name.bg} ${PALETTES[p].name.en}` })
    }
    for (const l of LOOKS) {
      // i18n-ignore
      out.push({ key: `c:look:${l.id}`, group: t('pal.commands'), title: t('pal.look', { name: l.name[lang] }), run: () => { closePalette(); setPref({ look: l.id }) }, hay: `облик look ${l.name.bg} ${l.name.en}` })
    }
    return out
  }, [me.perms, gws.data, brs.data, devs.data, lang]) // eslint-disable-line react-hooks/exhaustive-deps

  const results = useMemo(() => {
    if (!q.trim()) return items.filter((i) => i.key.startsWith('r:')).slice(0, 12)
    return items.map((i) => ({ i, s: score(i.hay, q) })).filter((x) => x.s > 0).sort((a, b) => b.s - a.s).slice(0, 30).map((x) => x.i)
  }, [items, q])

  if (!open) return null
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape') closePalette()
    else if (e.key === 'ArrowDown') { e.preventDefault(); setIdx((i) => Math.min(i + 1, results.length - 1)) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setIdx((i) => Math.max(i - 1, 0)) }
    else if (e.key === 'Enter') { results[idx]?.run() }
  }
  let lastGroup = ''
  return createPortal(
    <div className="kit-pal-back" onClick={closePalette}>
      <div className="kit-pal" role="dialog" aria-modal="true" aria-label={t('pal.title')} onClick={(e) => e.stopPropagation()} onKeyDown={onKey}>
        <input ref={inputRef} className="kit-pal__input" value={q} placeholder={t('pal.placeholder')}
               onChange={(e) => { setQ(e.target.value); setIdx(0) }} aria-label={t('pal.title')} />
        <ul className="kit-pal__list" role="listbox">
          {results.length === 0 && <li className="kit-pal__empty">{t('pal.empty')}</li>}
          {results.map((r, i) => {
            const head = r.group !== lastGroup ? r.group : null
            lastGroup = r.group
            return (
              <li key={r.key} role="option" aria-selected={i === idx}>
                {head && <div className="kit-pal__group">{head}</div>}
                <button type="button" className={i === idx ? 'kit-pal__row active' : 'kit-pal__row'} onMouseEnter={() => setIdx(i)} onClick={r.run}>
                  <span>{r.title}</span>{r.sub && <span className="kit-pal__sub mono">{r.sub}</span>}
                </button>
              </li>
            )
          })}
        </ul>
        <footer className="kit-pal__foot">{t('pal.hint')}</footer>
      </div>
    </div>,
    document.body,
  )
}

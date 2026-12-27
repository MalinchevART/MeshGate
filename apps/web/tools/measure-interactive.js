/* Е1ж — мярка „колко от видимото се пипа“ (цел ≥ 30 %). Пуска се в конзолата на браузъра на страница с табло.
 * Брои видимите „единици“ в областта на съдържанието (без лявото меню и горната лента):
 *   · фигури в графиките (svg circle / rect / path / polygon / line с размер ≥ 6 px), без декоративните (pointer-events: none)
 *   · текстови листа (елемент без деца с текст), числа, бутони
 * „Пипа се“ = при посочване показалецът е ръка/хващане/местене, или е бутон/връзка/поле, или има подсказка (title/?) —
 * т.е. клик, влачене или обяснение при посочване правят нещо. Връща { total, interactive, pct, byKind }. */
(() => {
  const root = document.querySelector('.dash-grid') || document.querySelector('main') || document.body
  const vis = (el) => { const r = el.getBoundingClientRect(); const cs = getComputedStyle(el); return r.width >= 6 && r.height >= 6 && cs.visibility !== 'hidden' && cs.display !== 'none' && Number(cs.opacity) > 0.05 }
  const decorative = (el) => getComputedStyle(el).pointerEvents === 'none' || el.closest('[aria-hidden="true"]')
  const units = []
  root.querySelectorAll('svg circle, svg rect, svg path, svg polygon, svg line').forEach((el) => { if (vis(el) && !decorative(el)) units.push(['shape', el]) })
  root.querySelectorAll('*').forEach((el) => {
    if (el.closest('svg')) return
    if (el.children.length === 0 && (el.textContent || '').trim() && vis(el)) units.push(['text', el])
  })
  const isInter = (el) => {
    for (let n = el; n && n !== root.parentElement; n = n.parentElement) {
      if (n.matches?.('button, a[href], input, select, textarea, [role="button"], [role="tab"], [role="radio"], [tabindex]:not([tabindex="-1"]), [title], [draggable="true"]')) return true
      const c = getComputedStyle(n).cursor
      if (c === 'pointer' || c === 'grab' || c === 'move' || c === 'help') return true
    }
    return false
  }
  const byKind = {}
  let inter = 0
  for (const [k, el] of units) { const i = isInter(el); inter += i ? 1 : 0; byKind[k] = byKind[k] || { total: 0, interactive: 0 }; byKind[k].total++; if (i) byKind[k].interactive++ }
  return { total: units.length, interactive: inter, pct: units.length ? Math.round((inter / units.length) * 1000) / 10 : 0, byKind }
})()

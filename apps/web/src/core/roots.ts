/* Панорама: кои гейтове са отпред и кои на задната планина, и къде под гейта стоят възлите му. Чиста логика (node:test). */
export interface RPeak { id: string; x: number; w: number }
export interface RNode { id: string; n: number; via: { gw: string; n: number }[] }
export interface RItem { id: string; pk: string; x: number; y: number; many: boolean; last: boolean }
export interface RStem { pk: string; x: number; y1: number }
export interface Roots { items: RItem[]; stems: RStem[]; more: { pk: string; n: number; x: number; y: number }[]; colW: number }

/** Възел се рисува веднъж: под гейта, който го чува най-много. Чутите от 2+ гейта са най-горе, после най-активните. Каквото не се побира, се брои. */
export function layoutRoots(peaks: RPeak[], nodes: RNode[], y0: number, y1: number, row = 18, minCol = 104): Roots {
  const by = new Map<string, { n: RNode; many: boolean }[]>(peaks.map((p) => [p.id, []]))
  for (const n of nodes) {
    const v = n.via.filter((x) => by.has(x.gw)).sort((a, b) => b.n - a.n || (a.gw < b.gw ? -1 : 1))
    if (v.length) by.get(v[0].gw)!.push({ n, many: n.via.length > 1 })
  }
  const items: RItem[] = [], stems: RStem[] = [], more: Roots['more'] = [], rows = Math.max(1, Math.floor((y1 - y0) / row))
  let colW = minCol
  for (const p of peaks) {
    const L = by.get(p.id)!.sort((a, b) => Number(b.many) - Number(a.many) || b.n.n - a.n.n || (a.n.id < b.n.id ? -1 : 1))
    if (!L.length) continue
    const most = Math.max(1, Math.floor(p.w / minCol)), cols = Math.min(most, Math.ceil(L.length / rows)), over = L.length > cols * rows
    const cap = over ? cols * rows - 1 : L.length, shown = L.slice(0, cap), cw = Math.min(p.w / cols, 190), x0 = p.x - (cw * cols) / 2
    colW = Math.max(minCol, p.w / most)
    shown.forEach(({ n, many }, i) => { const c = Math.floor(i / rows), r = i % rows; items.push({ id: n.id, pk: p.id, x: x0 + c * cw + 9, y: y0 + r * row, many, last: r === rows - 1 || i === shown.length - 1 }) })
    for (let c = 0; c < cols; c++) { const k = Math.min(rows, cap - c * rows); if (k > 0) stems.push({ pk: p.id, x: x0 + c * cw + 9, y1: y0 + (k - 1) * row }) }
    if (over) more.push({ pk: p.id, n: L.length - cap, x: x0 + (cols - 1) * cw + 9, y: y0 + (rows - 1) * row })
  }
  return { items, stems, more, colW }
}

/** Отпред: моите до 60 % от местата, останалите поравно по брой; отворената зона взима почти всичко. Извиканият отзад гейт винаги е отпред. */
export function frontRow<T extends { id: string }>(groups: { z: string; list: T[] }[], max: number, open: string | null, call: string | null): { front: { z: string; list: T[] }[]; back: { z: string; list: T[] }[] } {
  const all = groups.reduce((a, g) => a + g.list.length, 0)
  if (all <= max) return { front: groups, back: [] }
  const own = groups.find((g) => g.z === 'own'), ownN = open || !own ? 0 : Math.min(own.list.length, Math.ceil(max * .6)), rest = all - (ownN ? own!.list.length : 0)
  const front: { z: string; list: T[] }[] = [], back: { z: string; list: T[] }[] = []
  for (const g of groups) {
    const n = Math.min(g.list.length, open ? (open === g.z ? Math.max(1, max - groups.length + 1) : 1) : g === own ? ownN : Math.max(1, Math.floor(((max - ownN) * g.list.length) / rest)))
    const f = g.list.slice(0, n), i = g.list.findIndex((x) => x.id === call)
    if (i >= n) f[n - 1] = g.list[i]
    front.push({ z: g.z, list: f }); const b = g.list.filter((x) => !f.includes(x)); if (b.length) back.push({ z: g.z, list: b })
  }
  return { front, back }
}

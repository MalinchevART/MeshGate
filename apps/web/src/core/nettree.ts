/* Подредбата на дървото MeshGate → bridge → гейт → възел (чиста логика, node:test): всичко наведнъж, без застъпване.
 * Ширината се търси така, че рисунката да се събира в прозореца с най-едри надписи. Гейт и възел се слагат близо до тези, с които са свързани. */
export interface TBranch { id: string; gws: string[] }
export interface TNode { id: string; via: string[] }
/** Размерите са на облика: клетка за гейт, клетка за възел, точка (възел само от един гейт), височина до гейтовете. */
export interface TCell { gw: number; gh: number; nw: number; nh: number; dot: number; dots: number; top: number; gap: number; pad: number }
export interface TPos { x: number; y: number }
export interface TGw extends TPos { id: string; b: string; row: number }
export interface TItem extends TPos { id: string; gw?: string }
export interface TLayout { W: number; H: number; k: number; core: TPos; br: (TPos & { id: string; x0: number; x1: number })[]; gws: TGw[]; nodes: TItem[]; dots: TItem[]; more: { gw: string; b: string; x: number; y: number; n: number }[]; rows: number; yN: number }

const mean = (a: number[]) => a.reduce((x, y) => x + y, 0) / a.length
export function layoutTree(bs: TBranch[], ns: TNode[], c: TCell, vw: number, vh: number, full = false): TLayout {
  const seen = new Set<string>(), B = bs.map((b) => ({ id: b.id, gws: b.gws.filter((g) => !seen.has(g) && !!seen.add(g)) }))   // гейт в два клона се рисува веднъж, с линия към двата
  const N = ns.map((n) => ({ id: n.id, via: n.via.filter((v) => seen.has(v)) })).filter((n) => n.via.length)
  const named = N.filter((n) => full || n.via.length > 1), solo = N.filter((n) => !full && n.via.length === 1)
  const share = (W: number) => { const tot = B.reduce((a, b) => a + Math.max(b.gws.length, 2), 0) || 1; let x = 0; return B.map((b) => { const w = Math.max(c.gw + c.pad, 240, (W * Math.max(b.gws.length, 2)) / tot), r = { x0: x, x1: x + w }; x += w; return r }) }
  const need = (n: number, w: number, cell: number) => (w - cell < 1 ? n : Math.max(1, Math.min(n, Math.ceil(((n - 1) * cell) / (w - cell) - 1e-6))))   // колко реда, за да има място за клетка
  const size = (W: number) => {
    const s = share(W), RW = Math.max(W, s.at(-1)?.x1 ?? W)
    const rows = Math.max(1, ...B.map((b, i) => need(b.gws.length, s[i].x1 - s[i].x0 - c.pad, c.gw)))
    const nr = named.length ? need(named.length, RW - c.pad, c.nw) : 0
    return { s, W: RW, rows, nr, H: c.top + rows * c.gh + (nr ? c.gap + nr * c.nh : 0) + 8 }
  }
  let best = size(900), bk = 0
  for (let W = 640; W < 14000; W *= 1.06) { const z = size(W), k = Math.min(vw / z.W, vh / z.H); if (k > bk * 1.002) { best = z; bk = k } }
  const { s, W, H, rows, nr } = best
  const gx = new Map<string, number>(), adj = new Map<string, number[]>()
  named.forEach((n, i) => n.via.forEach((v) => { const a = adj.get(v); if (a) a.push(i); else adj.set(v, [i]) }))
  const place = () => B.forEach((b, i) => { const w = s[i].x1 - s[i].x0 - c.pad - c.gw, x0 = s[i].x0 + c.pad / 2 + c.gw / 2; b.gws.forEach((g, j) => gx.set(g, b.gws.length > 1 ? x0 + (w * j) / (b.gws.length - 1) : (s[i].x0 + s[i].x1) / 2)) })
  place()
  const nt: number[] = named.map(() => 0)
  for (let q = 0; q < 24; q++) {
    named.forEach((n, i) => { nt[i] = mean(n.via.map((v) => gx.get(v)!)) })
    B.forEach((b) => { const w = new Map(b.gws.map((g) => { const a = adj.get(g); return [g, a ? mean(a.map((i) => nt[i])) : gx.get(g)!] })); b.gws.sort((x, y) => w.get(x)! - w.get(y)! || (x < y ? -1 : 1)) })
    place()
  }
  const order = named.map((n, i) => ({ n, t: nt[i] })).sort((a, b) => a.t - b.t || (a.n.id < b.n.id ? -1 : 1))
  const yN = c.top + rows * c.gh + c.gap, inW = W - c.pad - c.nw
  // последният ред е пълен само ако броят се дели — „стълбичката“ държи съседите един до друг и линиите къси
  const gws: TGw[] = B.flatMap((b) => { const r = Math.min(rows, Math.max(1, b.gws.length)); return b.gws.map((g, j) => ({ id: g, b: b.id, row: j % r, x: gx.get(g)!, y: c.top + (j % r) * c.gh })) })
  const at = new Map(gws.map((g) => [g.id, g]))
  const per = Math.max(1, Math.floor((c.gw - 8) / c.dot)), cap = per * c.dots, dots: TItem[] = [], more: TLayout['more'] = [], cnt = new Map<string, number>()
  for (const n of solo) { const g = at.get(n.via[0])!, i = cnt.get(g.id) ?? 0; cnt.set(g.id, i + 1); if (i < cap) dots.push({ id: n.id, gw: g.id, x: g.x - c.gw / 2 + 4 + c.dot * ((i % per) + .5), y: g.y + c.gh - c.dot * (c.dots - Math.floor(i / per)) - 6 }) }
  cnt.forEach((n, id) => { if (n > cap) { const g = at.get(id)!; more.push({ gw: id, b: g.b, x: g.x, y: g.y, n: n - cap }) } })
  return { W, H, k: Math.min(vw / W, vh / H), rows, yN, core: { x: W / 2, y: 0 }, br: B.map((b, i) => ({ id: b.id, x: (s[i].x0 + s[i].x1) / 2, y: 0, ...s[i] })), gws, dots, more,
    nodes: order.map(({ n }, i) => ({ id: n.id, x: c.pad / 2 + c.nw / 2 + (order.length > 1 ? (inW * i) / (order.length - 1) : inW / 2), y: yN + (i % nr) * c.nh })) }
}

/* ---------- мащабът ---------- */
export interface View { k: number; x: number; y: number }
export const clampK = (k: number, fit: number): number => Math.min(6, Math.max(Math.min(fit, 1) * .5, k))
/** Приближаване около точка: точката под мишката не мърда. */
export function zoomAt(v: View, f: number, px: number, py: number, fit: number): View { const k = clampK(v.k * f, fit), r = k / v.k; return { k, x: px - (px - v.x) * r, y: py - (py - v.y) * r } }
export const fitView = (W: number, H: number, vw: number, vh: number, max = 1.7): View => { const k = Math.min(vw / W, vh / H, max); return { k, x: (vw - W * k) / 2, y: Math.max(0, (vh - H * k) / 2) } }
/** Рисунката не може да излезе извън прозореца. */
export const keepIn = (v: View, W: number, H: number, vw: number, vh: number): View => { const m = 80; return { k: v.k, x: Math.min(vw - m, Math.max(m - W * v.k, v.x)), y: Math.min(vh - m, Math.max(m - H * v.k, v.y)) } }

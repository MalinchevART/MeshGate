/** Скъсяване по видима ширина: емоджи и флаг са около две букви и не се режат наполовина. */
const seg = typeof Intl !== 'undefined' && 'Segmenter' in Intl ? new Intl.Segmenter(undefined, { granularity: 'grapheme' }) : null
export function fitText(s: string, n: number): string {
  let u = 0, r = ''
  for (const c of seg ? Array.from(seg.segment(s), (x) => x.segment) : Array.from(s)) { u += c.codePointAt(0)! > 0x2300 ? 2.2 : 1; if (u > n) return `${r.trimEnd()}…`; r += c }
  return r
}

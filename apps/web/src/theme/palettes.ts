/* Палитри — ЕДИН източник (токени → CSS, графики, тест за контраст, документация).
 *
 *  nm-dark  — по подразбиране: бранд токените на N&M Control (design/brand-tokens.css)
 *  warm     — досегашната топла палитра на MeshGate (лилаво-въглена база)
 *  light    — светла
 *  contrast — висок контраст (текстове ≥ 7:1 = WCAG AAA; бордюри ≥ 3:1)
 *  cold     — студен navy/циан от концепт картините
 *
 * Всеки облик/екран чете ЦВЕТОВЕТЕ само през var(--токен) (или tokenValue() за canvas) — така
 * смяната на палитра е безплатна. Нов токен се добавя във ВСИЧКИ палитри (тестът го пази). */
export type PaletteId = 'nm-dark' | 'warm' | 'light' | 'contrast' | 'cold'
export const PALETTE_IDS: PaletteId[] = ['nm-dark', 'warm', 'light', 'contrast', 'cold']

/** Задължителните токени на всяка палитра. */
export const TOKEN_NAMES = [
  '--bg-canvas', '--bg-surface', '--bg-panel',
  '--text-primary', '--text-muted', '--border-default',
  '--accent-primary', '--on-accent',
  '--status-success', '--status-warning', '--status-danger', '--status-info',
  '--chart-grid', '--chart-axis',
  ...Array.from({ length: 12 }, (_v, i) => `--cat-${i + 1}`),
] as const

export interface Palette {
  id: PaletteId
  name: { bg: string; en: string }
  scheme: 'dark' | 'light'
  /** Мин. контраст, който тестът изисква за text/muted/accent/status върху panel. */
  minContrast: number
  tokens: Record<string, string>
}

const CAT_DARK = ['#22D3EE', '#F59E0B', '#A78BFA', '#34D399', '#F472B6', '#60A5FA', '#FB923C', '#A3E635', '#E879F9', '#2DD4BF', '#FACC15', '#F87171']
const CAT_LIGHT = ['#0E7490', '#B45309', '#6D28D9', '#047857', '#BE185D', '#1D4ED8', '#C2410C', '#4D7C0F', '#A21CAF', '#0F766E', '#A16207', '#B91C1C']
const CAT_CONTRAST = ['#00E5FF', '#FFD400', '#C79BFF', '#33FF99', '#FF6EC7', '#66B2FF', '#FF9F40', '#C8FF3D', '#FF7AFF', '#00FFD5', '#FFFF66', '#FF6666']

const cat = (arr: string[]) => Object.fromEntries(arr.map((c, i) => [`--cat-${i + 1}`, c]))

export const PALETTES: Record<PaletteId, Palette> = {
  'nm-dark': {
    id: 'nm-dark', name: { bg: 'N&M тъмна', en: 'N&M dark' }, scheme: 'dark', minContrast: 4.5,
    tokens: {
      '--bg-canvas': '#0F1216', '--bg-surface': '#1A1D21', '--bg-panel': '#20242A',
      '--text-primary': '#E5E7EB', '--text-muted': '#AEB6C2', '--border-default': '#3A424C',
      '--accent-primary': '#00E5FF', '--on-accent': '#0F1216',
      '--status-success': '#22C55E', '--status-warning': '#F5B300', '--status-danger': '#FF6B63', '--status-info': '#4DA3FF',
      '--chart-grid': '#2E343B', '--chart-axis': '#8A929E', ...cat(CAT_DARK),
    },
  },
  warm: {
    id: 'warm', name: { bg: 'Топла', en: 'Warm' }, scheme: 'dark', minContrast: 4.5,
    tokens: {
      '--bg-canvas': '#100D14', '--bg-surface': '#171221', '--bg-panel': '#1E1828',
      '--text-primary': '#F0EAF4', '--text-muted': '#A79DB5', '--border-default': '#352B44',
      '--accent-primary': '#22D3D9', '--on-accent': '#100D14',
      '--status-success': '#57C98A', '--status-warning': '#F0A848', '--status-danger': '#E2504E', '--status-info': '#7BA6E8',
      '--chart-grid': '#2A2236', '--chart-axis': '#8D839B', ...cat(CAT_DARK),
    },
  },
  light: {
    id: 'light', name: { bg: 'Светла', en: 'Light' }, scheme: 'light', minContrast: 4.5,
    tokens: {
      '--bg-canvas': '#EEF1F5', '--bg-surface': '#FFFFFF', '--bg-panel': '#F7F9FB',
      '--text-primary': '#15191E', '--text-muted': '#475262', '--border-default': '#B9C1CC',
      '--accent-primary': '#0A6A9E', '--on-accent': '#FFFFFF',
      '--status-success': '#126B33', '--status-warning': '#955300', '--status-danger': '#C62828', '--status-info': '#1F5FBF',
      '--chart-grid': '#D5DBE3', '--chart-axis': '#5B6675', ...cat(CAT_LIGHT),
    },
  },
  contrast: {
    id: 'contrast', name: { bg: 'Висок контраст', en: 'High contrast' }, scheme: 'dark', minContrast: 7,
    tokens: {
      '--bg-canvas': '#000000', '--bg-surface': '#0A0A0A', '--bg-panel': '#121212',
      '--text-primary': '#FFFFFF', '--text-muted': '#D9D9D9', '--border-default': '#9A9A9A',
      '--accent-primary': '#00E5FF', '--on-accent': '#000000',
      '--status-success': '#3DFF8F', '--status-warning': '#FFD60A', '--status-danger': '#FF7B7B', '--status-info': '#8CC2FF',
      '--chart-grid': '#4A4A4A', '--chart-axis': '#CFCFCF', ...cat(CAT_CONTRAST),
    },
  },
  cold: {
    id: 'cold', name: { bg: 'Студена (navy)', en: 'Cold (navy)' }, scheme: 'dark', minContrast: 4.5,
    tokens: {
      '--bg-canvas': '#07131F', '--bg-surface': '#0B1B2A', '--bg-panel': '#102437',
      '--text-primary': '#E6F1FA', '--text-muted': '#93ABC0', '--border-default': '#27465E',
      '--accent-primary': '#18D4F2', '--on-accent': '#07131F',
      '--status-success': '#2FD28A', '--status-warning': '#F2B53A', '--status-danger': '#FF6B6B', '--status-info': '#5AA9FF',
      '--chart-grid': '#1B3348', '--chart-axis': '#7F98AE', ...cat(CAT_DARK),
    },
  },
}

/** CSS на всички палитри. nm-dark е и :root по подразбиране. */
export function paletteCss(): string {
  return PALETTE_IDS.map((id) => {
    const p = PALETTES[id]
    const sel = id === 'nm-dark' ? ':root, :root[data-palette="nm-dark"]' : `:root[data-palette="${id}"]`
    const body = Object.entries(p.tokens).map(([k, v]) => `${k}:${v};`).join('')
    return `${sel}{${body}color-scheme:${p.scheme};}`
  }).join('\n')
}

/* ---- контраст (WCAG 2.x) — за теста и за документацията ---- */
function lin(c: number): number {
  const s = c / 255
  return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
}
export function luminance(hex: string): number {
  const h = hex.replace('#', '')
  const n = parseInt(h.length === 3 ? h.split('').map((x) => x + x).join('') : h, 16)
  return 0.2126 * lin((n >> 16) & 255) + 0.7152 * lin((n >> 8) & 255) + 0.0722 * lin(n & 255)
}
export function contrastRatio(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}

#!/usr/bin/env node
/* npm run i18n:check [-- --list] [-- --all]
 *
 * 1. Ключовете, които кодът ползва (t('…'), tn('…'), titleKey/bodyKey/labelKey: '…'), трябва да са в bg.ts И en.ts.
 * 2. bg.ts и en.ts трябва да имат ЕДНАКВИ ключове.
 * 3. Сурови кирилски низове в изходния код (извън речниците):
 *      · „строги“ файлове (шел, kit, админ, профил, общи компоненти) → ГРЕШКА (изход 1)
 *      · останалите страници → само списък „за довършване“ (екипите ги превеждат; --all ги прави грешка)
 * Ред с `i18n-ignore` (или предходният) се пропуска — за собствени имена/данни, напр. „Български“.
 * --list показва всеки ред, а не само броя. Речниците на знаците (core/glyphs.ts) и палитрите са двуезични по замисъл. */
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

const SRC = new URL('../src/', import.meta.url).pathname
const LIST = process.argv.includes('--list')
const ALL = process.argv.includes('--all')

const STRICT = [
  'core/', 'components/kit/', 'looks/', 'App.tsx', 'main.tsx', 'pages/admin/', 'pages/Me.tsx', 'pages/Help.tsx', 'pages/Login.tsx',
  'pages/ChangePassword.tsx', 'pages/Onboarding.tsx', 'components/ui.tsx', 'components/Table.tsx', 'components/Brand.tsx',
  'components/AutomationPanel.tsx', 'components/ChannelForm.tsx', 'components/ExtTokensPanel.tsx', 'components/FilterModal.tsx',
  'components/GatewayMode.tsx', 'components/NodeProfile.tsx', 'components/NotifyCenter.tsx', 'components/NotifyHealth.tsx',
  'components/OutboundPanel.tsx', 'components/OwnerReport.tsx',
]
const SKIP = ['i18n/', 'core/glyphs.ts', 'core/releases.ts', 'core/actions.ts', 'core/nameWords.ts', 'theme/palettes.ts', 'looks/_shared/measure.tsx'] // measure.tsx: двуезичен по замисъл — L('бг', 'en') на място
const SKIP_RE = [/^looks\/[^/]+\/index\.ts$/] // облик = двуезични данни (name/description)

function walk(dir) {
  return readdirSync(dir).flatMap((f) => {
    const p = join(dir, f)
    return statSync(p).isDirectory() ? walk(p) : /\.(ts|tsx)$/.test(f) ? [p] : []
  })
}
// ключовете са в единични ИЛИ двойни кавички (част от речника е добавян с JSON-стил)
const keysOf = (file) => new Set([...readFileSync(SRC + file, 'utf8').matchAll(/^\s*(?:'([^']+)'|"([^"]+)"):/gm)].map((m) => m[1] ?? m[2]))
const bg = keysOf('i18n/bg.ts'), en = keysOf('i18n/en.ts')

const files = walk(SRC).map((p) => relative(SRC, p)).filter((f) => !SKIP.some((s) => f.startsWith(s) || f === s) && !SKIP_RE.some((r) => r.test(f)))
const used = new Map()      // ключ → [файл]
const prefixes = new Map()  // динамичен префикс → [файл]
const cyr = new Map()       // файл → [ред]

function strip(src) {
  return src.replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, ' ')).split('\n').map((l) => l.replace(/(^|[^:'"`\\])\/\/.*$/, '$1')).join('\n')
}

for (const f of files) {
  const raw = readFileSync(SRC + f, 'utf8')
  const code = strip(raw)
  for (const m of code.matchAll(/\b(?:t|tn)\(\s*(['"`])([^'"`]+)\1/g)) {
    const k = m[2]
    if (k.includes('${')) continue
    ;(used.get(k) ?? used.set(k, []).get(k)).push(f)
  }
  for (const m of code.matchAll(/\b(?:t|tn)\(\s*`([^`$]*)\$\{/g)) {
    ;(prefixes.get(m[1]) ?? prefixes.set(m[1], []).get(m[1])).push(f)
  }
  for (const m of code.matchAll(/\b(?:titleKey|bodyKey|labelKey)\s*:\s*['"]([^'"]+)['"]/g)) {
    ;(used.get(m[1]) ?? used.set(m[1], []).get(m[1])).push(f)
  }
  const rawLines = raw.split('\n')
  code.split('\n').forEach((line, i) => {
    if (rawLines[i].includes('i18n-ignore') || (rawLines[i - 1] ?? '').includes('i18n-ignore')) return
    if (/[А-Яа-я]/.test(line)) (cyr.get(f) ?? cyr.set(f, []).get(f)).push(`${i + 1}: ${line.trim().slice(0, 110)}`)
  })
}

let errors = 0
const out = (s = '') => console.log(s)

const missing = [...used.keys()].filter((k) => !bg.has(k) || !en.has(k)).sort()
if (missing.length) {
  errors += missing.length
  out(`✗ Липсват в речника (${missing.length}):`)
  for (const k of missing) out(`   ${k}  [${!bg.has(k) ? 'bg ' : ''}${!en.has(k) ? 'en' : ''}]  ← ${used.get(k)[0]}`)
}
const onlyBg = [...bg].filter((k) => !en.has(k)), onlyEn = [...en].filter((k) => !bg.has(k))
if (onlyBg.length || onlyEn.length) {
  errors += onlyBg.length + onlyEn.length
  out(`✗ Различни ключове: само в bg: ${onlyBg.join(', ') || '—'} · само в en: ${onlyEn.join(', ') || '—'}`)
}
for (const [p, fs] of prefixes) {
  if (![...bg].some((k) => k.startsWith(p))) { errors++; out(`✗ Динамичен ключ „${p}…“ няма нито един запис в речника ← ${fs[0]}`) }
}
const unused = [...bg].filter((k) => !used.has(k) && ![...prefixes.keys()].some((p) => k.startsWith(p)))
if (unused.length) out(`ⓘ Ключове без явно използване (може да са динамични): ${unused.length}`)

const strict = [], todo = []
for (const [f, lines] of cyr) (ALL || STRICT.some((s) => f.startsWith(s) || f === s) ? strict : todo).push([f, lines])
if (strict.length) {
  out(`✗ Сурови кирилски низове в ПРЕВЕДЕНИ файлове:`)
  for (const [f, l] of strict) { errors += l.length; out(`   ${f} (${l.length})`); if (LIST || l.length <= 3) l.forEach((x) => out(`      ${x}`)) }
}
if (todo.length) {
  const n = todo.reduce((a, [, l]) => a + l.length, 0)
  out(`… За довършване от екипите: ${n} реда в ${todo.length} файла (npm run i18n:check -- --list за подробности)`)
  for (const [f, l] of todo.sort((a, b) => b[1].length - a[1].length)) { out(`   ${String(l.length).padStart(4)}  ${f}`); if (LIST) l.forEach((x) => out(`           ${x}`)) }
}
out(errors ? `\n✗ ${errors} проблема` : `\n✓ речниците са пълни (bg ${bg.size} / en ${en.size} ключа), преведените файлове нямат сурови низове`)
process.exit(errors ? 1 : 0)

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { PALETTES, PALETTE_IDS, TOKEN_NAMES, contrastRatio, paletteCss } from '../src/theme/palettes.ts'

test('всяка палитра има всички токени', () => {
  for (const id of PALETTE_IDS) {
    for (const tok of TOKEN_NAMES) assert.ok(PALETTES[id].tokens[tok], `${id} без ${tok}`)
  }
})

test('контраст: текст, приглушен текст, акцент и статуси върху панела', () => {
  for (const id of PALETTE_IDS) {
    const p = PALETTES[id], tk = p.tokens
    for (const bgTok of ['--bg-canvas', '--bg-surface', '--bg-panel']) {
      for (const fg of ['--text-primary', '--text-muted', '--accent-primary', '--status-success', '--status-warning', '--status-danger', '--status-info']) {
        const r = contrastRatio(tk[fg], tk[bgTok])
        assert.ok(r >= p.minContrast, `${id}: ${fg} на ${bgTok} = ${r.toFixed(2)} < ${p.minContrast}`)
      }
    }
    assert.ok(contrastRatio(tk['--on-accent'], tk['--accent-primary']) >= p.minContrast, `${id}: on-accent`)
    assert.ok(contrastRatio(tk['--border-default'], tk['--bg-canvas']) >= (id === 'contrast' ? 3 : 1.3), `${id}: border`)
  }
})

test('категорийните цветове са различими и четими върху фона', () => {
  for (const id of PALETTE_IDS) {
    const tk = PALETTES[id].tokens
    const cats = Array.from({ length: 12 }, (_v, i) => tk[`--cat-${i + 1}`])
    assert.equal(new Set(cats).size, 12, `${id}: повтарящи се --cat`)
    for (const c of cats) assert.ok(contrastRatio(c, tk['--bg-panel']) >= 3, `${id}: ${c} < 3:1`)
  }
})

test('CSS съдържа всяка палитра', () => {
  const css = paletteCss()
  for (const id of PALETTE_IDS) assert.ok(css.includes(id === 'nm-dark' ? ':root,' : `data-palette="${id}"`))
})

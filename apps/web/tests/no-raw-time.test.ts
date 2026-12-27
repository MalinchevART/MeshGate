/* В src/looks/ няма пряк toLocaleTimeString (12-часов AM/PM при BG) — само през looks/_shared/fmt.ts */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'

function walk(dir: string, out: string[] = []): string[] {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n)
    if (statSync(p).isDirectory()) walk(p, out)
    else if (/\.tsx?$/.test(n)) out.push(p)
  }
  return out
}

test('looks/: няма пряк toLocaleTimeString', () => {
  const bad = walk('src/looks').filter((f) => !f.endsWith('_shared/fmt.ts') && /toLocaleTimeString/.test(readFileSync(f, 'utf8')))
  assert.deepEqual(bad, [])
})
test('looks/: няма toLocaleString() без локал върху дата', () => {
  const bad = walk('src/looks').filter((f) => /toLocaleString\((undefined|\[\])[,)]/.test(readFileSync(f, 'utf8')))
  assert.deepEqual(bad, [])
})

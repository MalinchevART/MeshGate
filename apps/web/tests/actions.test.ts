// Всеки код на действие, който API-то пише в одита, има човешко име на двата езика („gateway.trust“ не е текст за оператор).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { actName } from '../src/core/actions.ts'

const API = new URL('../../api/app/', import.meta.url).pathname
const walk = (d: string): string[] => readdirSync(d).flatMap((f) => { const p = join(d, f); return statSync(p).isDirectory() ? walk(p) : p.endsWith('.py') ? [p] : [] })

test('действията в одита имат имена', () => {
  const codes = new Set<string>()
  for (const f of walk(API)) for (const m of readFileSync(f, 'utf8').matchAll(/\baudit\(\s*[^,"]+,\s*[^,"]+,\s*"([a-z_0-9]+\.[a-z_0-9.]+)"/g)) codes.add(m[1])
  assert.ok(codes.size > 100, `намерени само ${codes.size}`)
  for (const c of ['advisor.accepted', 'advisor.hidden', 'analytics.ack', 'analytics.resolve', 'center.deploy', 'center.stop', 'device.mute', 'device.unmute', 'device.block', 'device.unblock']) codes.add(c)
  const raw = [...codes].filter((c) => actName(c, 'bg') === c || actName(c, 'en') === c)
  assert.deepEqual(raw, [])
})

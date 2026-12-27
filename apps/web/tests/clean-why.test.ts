import { test } from 'node:test'
import assert from 'node:assert/strict'
import { cleanWhy, isUuid } from '../src/looks/_shared/text.ts'

test('cleanWhy маха UUID в скоби и голи UUID', () => {
  const u = '70388857-176f-4c1a-9b2e-0123456789ab'
  assert.equal(cleanWhy(`Мостът (${u}) спря`), 'Мостът спря')
  assert.ok(!cleanWhy(`линия ${u} мълчи`).includes(u))
  assert.ok(isUuid(u) && !isUuid('EU-Public'))
})

import { humanize } from '../src/looks/_shared/text.ts'
test('humanize маха z= и .0 и превежда полета', () => {
  assert.equal(humanize('≈19800.0/ч при обичайни ≈0.1/ч, z=19799.9'), '≈20 хил./ч при обичайни ≈0.1/ч')
  assert.equal(humanize('липсват name, hw_model, role'), 'липсват име, модел и роля')
})

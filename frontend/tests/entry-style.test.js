import test from 'node:test'
import assert from 'node:assert/strict'
import { ensureEntryStyle } from '../src/lib/entryStyle.js'

const baseURI = 'http://127.0.0.1:8771/'
const href = baseURI + 'assets/index-a_1-3.css'
function page(links, value = '') {
  const defaultView = { getComputedStyle: () => ({ getPropertyValue: key => key === '--wb-text-body' ? value : '' }) }
  return { baseURI, defaultView, querySelectorAll: () => links }
}

test('leave installed, development and third-party styles alone', async () => {
  await ensureEntryStyle(page([{ href, sheet: {} }], '13px'))
  await ensureEntryStyle(page([{ href: 'https://outside.invalid/assets/index-css.css' }]))
  await ensureEntryStyle(page([]))
})

for (const success of [true, false]) test('a lost entry style retries once before mounting, success=' + success, async () => {
  let count = 0
  const link = {
    href, sheet: {},
    cloneNode: () => ({}),
    replaceWith(node) {
      count++
      assert.equal(node.href, href + '?retry=1')
      if (success) node.onload()
      else node.onerror()
    },
  }
  const result = ensureEntryStyle(page([link]))
  if (success) await result
  else await assert.rejects(result, /styles could not load/)
  assert.equal(count, 1)
})

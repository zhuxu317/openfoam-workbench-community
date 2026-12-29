import test from 'node:test'
import assert from 'node:assert/strict'
import { nextVisibleFrame } from '../src/utils/renderReadiness.js'

test('hidden pages do not fabricate a display frame', async () => {
  globalThis.document = { visibilityState: 'hidden' }
  assert.equal(await nextVisibleFrame(), false)
  delete globalThis.document
})
test('a visible frame is required and a suspended frame times out safely', async () => {
  globalThis.document = { visibilityState: 'visible' }
  let frame, cancelled = null
  globalThis.requestAnimationFrame = fn => { frame = fn; return 1 }
  globalThis.cancelAnimationFrame = id => { cancelled = id }
  const shown = nextVisibleFrame(); frame()
  assert.equal(await shown, true)
  assert.equal(await nextVisibleFrame(5), false)
  assert.equal(cancelled, 1)
  const hiddenDuringRender = nextVisibleFrame()
  document.visibilityState = 'hidden'; frame()
  assert.equal(await hiddenDuringRender, false)
  delete globalThis.document; delete globalThis.requestAnimationFrame; delete globalThis.cancelAnimationFrame
})

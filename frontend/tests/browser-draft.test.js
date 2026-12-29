import { describe, it } from 'node:test'
import assert from 'node:assert/strict'
import { readBrowserDraft, writeBrowserDraft } from '../src/utils/browserDraft.js'

function storage() {
  const entries = new Map()
  return {
    getItem: key => entries.get(key) ?? null,
    setItem: (key, value) => entries.set(key, value),
    removeItem: key => entries.delete(key),
  }
}

describe('per-tab engineering draft recovery', () => {
  it('restores only a dirty draft for its exact Case and preserves its base revision', () => {
    const tab = storage()
    const draft = { baseRevision: 'revision-a', baseText: '{"value":1}', text: '{"value":2}' }
    assert.equal(writeBrowserDraft(tab, 'case-a', draft), true)
    assert.deepEqual(readBrowserDraft(tab, 'case-a'), { version: 1, ...draft })
    assert.equal(readBrowserDraft(tab, 'case-b'), null)
    assert.equal(writeBrowserDraft(tab, 'case-a', { ...draft, text: draft.baseText }), true)
    assert.equal(readBrowserDraft(tab, 'case-a'), null)
  })

  it('rejects corrupt or oversized storage without accepting a fake saved state', () => {
    const tab = storage()
    tab.setItem('ofw:configuration-draft:v1:case-a', 'not-json')
    assert.equal(readBrowserDraft(tab, 'case-a'), null)
    assert.equal(writeBrowserDraft(tab, 'case-a', { baseRevision: 'x', baseText: '', text: 'x'.repeat(1_000_001) }), false)
  })
})

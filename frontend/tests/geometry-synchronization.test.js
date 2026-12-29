import test from 'node:test'
import assert from 'node:assert/strict'
import { createGeometrySynchronization, publishGeometryRevision } from '../src/lib/geometrySynchronization.js'

const deferred = () => { let resolve; const promise = new Promise(done => { resolve = done }); return { resolve, promise } }
function fixture() {
  const events = [], listeners = new Map(), channels = []
  const state = { casePath: '/cases/A', generation: 1, revision: 'r000001', dirty: false, busy: false, active: 'r000002' }
  class Channel {
    constructor(name) { this.name = name; channels.push(this) }
    postMessage(data) { events.push(['published', data]) }
    close() { this.closed = true }
  }
  const host = { BroadcastChannel: Channel, document: { visibilityState: 'visible',
    addEventListener: (key, fn) => listeners.set(key, fn), removeEventListener: key => listeners.delete(key) },
    addEventListener: (key, fn) => listeners.set(key, fn), removeEventListener: key => listeners.delete(key) }
  const hooks = {}
  const controller = createGeometrySynchronization({ host, scope: () => ({ ...state }),
    hasDrafts: () => state.dirty, loading: () => state.busy,
    readCurrent: async path => { events.push(['read', path]); return hooks.read ? hooks.read() : { revision: state.active } },
    refresh: async (path, canApply) => {
      events.push(['refresh', path]); await hooks.beforeApply?.()
      if (!canApply()) return null
      state.revision = state.active; events.push(['applied', path]); return { has_mesh: false }
    }, onPending: data => events.push(['pending', data]), onFresh: data => events.push(['fresh', data]),
    onError: error => events.push(['error', error.message]) })
  return { controller, state, events, hooks, host, channels, listeners }
}

test('clean receivers reload authoritative saved geometry; notification payload never becomes Case data', async () => {
  const f = fixture()
  f.channels[0].onmessage({ data: { type: 'geometry-adopted', case_path: '/cases/A', revision: 'r000099' } })
  await f.controller.check()
  assert.equal(f.state.revision, 'r000002')
  assert.ok(f.events.some(([type]) => type === 'read'))
  assert.equal(f.events.filter(([type]) => type === 'applied').length, 1)
  f.controller.dispose()
})

test('local drafts and drafts created during refresh are retained until explicitly reviewed', async () => {
  for (const duringRequest of [false, true]) {
    const f = fixture()
    f.state.dirty = !duringRequest
    if (duringRequest) f.hooks.beforeApply = async () => { f.state.dirty = true }
    await f.controller.check()
    assert.equal(f.state.revision, 'r000001')
    assert.ok(!f.events.some(([type]) => type === 'applied'))
    assert.deepEqual(f.events.at(-1), ['pending', { casePath: '/cases/A', revision: 'r000002' }])
    f.state.dirty = false; delete f.hooks.beforeApply; await f.controller.check()
    assert.equal(f.state.revision, 'r000002')
    f.controller.dispose()
  }
})

test('Case generation changes and disposal suppress obsolete responses and errors', async () => {
  for (const action of ['generation', 'dispose', 'display']) {
    const f = fixture(), pending = deferred()
    f.hooks.read = () => pending.promise
    const task = f.controller.check()
    if (action === 'generation') f.state.generation++
    else if (action === 'dispose') f.controller.dispose()
    else f.state.revision = 'r000003'
    pending.resolve({ revision: 'r000002' }); await task
    assert.deepEqual(f.events.map(([type]) => type), ['read'])
    f.controller.dispose()
  }
})

test('focus checks work without BroadcastChannel; irrelevant messages are ignored and listeners released', async () => {
  const f = fixture()
  for (const data of [{}, { type: 'geometry-adopted', case_path: '/cases/B', revision: 'r000002' },
    { type: 'geometry-adopted', case_path: '/cases/A', revision: '../anything' }]) f.channels[0].onmessage({ data })
  assert.equal(f.events.length, 0)
  f.listeners.get('focus')(); await f.controller.check()
  assert.equal(f.state.revision, 'r000002')
  f.controller.dispose(); assert.equal(f.listeners.size, 0); assert.equal(f.channels[0].closed, true)
  publishGeometryRevision(f.host, '/cases/A', 'r000002')
  assert.deepEqual(f.events.at(-1), ['published', { type: 'geometry-adopted', case_path: '/cases/A', revision: 'r000002' }])
  assert.equal(f.channels.at(-1).closed, true)
  publishGeometryRevision({}, '/cases/A', 'r000002')
})

test('request failures remain observable without clearing drafts or re-running native tasks', async () => {
  const f = fixture(); f.state.dirty = true
  f.hooks.read = () => { throw Error('offline') }
  await f.controller.check()
  assert.deepEqual(f.events.at(-1), ['error', 'offline'])
  assert.equal(f.state.dirty, true); assert.equal(f.state.revision, 'r000001')
  assert.ok(!f.events.some(([type]) => type === 'refresh'))
  f.controller.dispose()
})

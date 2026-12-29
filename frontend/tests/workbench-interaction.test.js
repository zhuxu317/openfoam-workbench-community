import test from 'node:test'
import assert from 'node:assert/strict'
import { displayKey, observedDisplayRevision, pageIdentity, reservePageIdentity, WorkbenchInteraction } from '../src/lib/workbenchInteraction.js'

const snapshot = (revision = 'r1', version = 1) => ({ binding: { client_session_id: 'task', binding_version: version },
  saved: { case_id: 'case-a', revision }, event: { sequence: version, type: 'case_changed' } })
test('optional visual publication uses only an acknowledged display revision, never current server or workflow state', () => {
  const observed = { ...snapshot('rendered-r1'), status: 'synced' }
  assert.equal(observedDisplayRevision(observed, 'case-a'), 'rendered-r1')
  assert.equal(observedDisplayRevision(observed, 'case-b'), null)
  assert.equal(observedDisplayRevision(observed, 'case-a', true), null)
  assert.equal(observedDisplayRevision(null, 'case-a'), null)
  for (const status of ['pending', 'failed', 'offline', 'conflict']) {
    assert.equal(observedDisplayRevision({ ...observed, status }, 'case-a'), null)
  }
})
function controller({ apply = async () => ({ status: 'ready' }), dirty = () => false, settingsContext } = {}) {
  const calls = [], notifications = []
  let value = snapshot()
  const api = { post: async (url, data) => {
    calls.push({ url, data })
    return { data: url.endsWith('/poll') ? value : url.endsWith('/select') ? { ...value.binding, case_id: data.case_id, binding_version: 2 } : {} }
  } }
  const client = new WorkbenchInteraction({ api, page: { ui_session_id: 'page', page_instance: 'document' }, apply, dirty, settingsContext, notify: v => notifications.push(v) })
  return { client, calls, notifications, setSnapshot: v => { value = v } }
}
test('page identity is task scoped and contains no authorization', () => {
  let stored = null, counter = 0
  const storage = { getItem: () => stored, setItem: (_, v) => { stored = v } }
  const first = pageIdentity(storage, '#workbench-session=task-a', () => `id-${++counter}`)
  const second = pageIdentity(storage, '#workbench-session=task-a', () => `id-${++counter}`)
  assert.equal(second.ui_session_id, first.ui_session_id)
  assert.equal(second.previous_page_instance, first.page_instance)
  assert.notEqual(second.page_instance, first.page_instance)
  assert.equal(second.client_session_id, 'task-a')
  assert.deepEqual(Object.keys(JSON.parse(stored)), ['ui_session_id', 'page_instance'])
})
test('homepage registers without screenshots and only acknowledges actual display', async () => {
  const ctx = controller()
  await ctx.client.tick()
  assert.deepEqual(ctx.calls.map(c => c.url.split('/').pop()), ['register', 'poll', 'ack'])
  assert.equal(ctx.calls[2].data.revision, 'r1')
  assert.equal(ctx.notifications.at(-1).status, 'synced')
  await ctx.client.tick()
  assert.equal(ctx.calls.filter(c => c.url.endsWith('/ack')).length, 1)
})
test('dirty and unfinished geometry never claim display complete', async () => {
  let dirty = true, displays = 0
  const ctx = controller({ dirty: () => dirty, apply: async () => { displays++; return { status: 'pending' } } })
  await ctx.client.tick()
  assert.equal(displays, 0); assert.equal(ctx.notifications.at(-1).status, 'conflict')
  dirty = false; await ctx.client.tick()
  assert.equal(displays, 1)
  assert.equal(ctx.calls.some(c => c.url.endsWith('/ack')), false)
})
test('manual selection invalidates late display completion', async () => {
  let finish
  const ctx = controller({ apply: () => new Promise(resolve => { finish = resolve }) })
  const tick = ctx.client.tick()
  await new Promise(resolve => setImmediate(resolve))
  await ctx.client.select('case-b')
  finish({ status: 'ready' }); await tick
  assert.equal(ctx.calls.some(c => c.url.endsWith('/ack')), false)
  assert.equal(ctx.client.binding.case_id, 'case-b')
})
test('geometry failures are reported, not turned into synced or retried saves', async () => {
  const ctx = controller({ apply: async () => { throw Error('Missing CAD face') } })
  await ctx.client.tick()
  assert.equal(ctx.calls.at(-1).data.ui_status, 'failed')
  assert.equal(ctx.notifications.at(-1).status, 'failed')
  assert.ok(ctx.calls.every(c => !c.url.includes('/execute')))
})
test('a changed snapshot causes a new exact-revision display acknowledgement', async () => {
  const ctx = controller(); await ctx.client.tick()
  ctx.setSnapshot(snapshot('r2', 2)); await ctx.client.tick()
  assert.equal(ctx.calls.at(-1).data.revision, 'r2')
  assert.equal(ctx.calls.at(-1).data.sequence, 2)
})
test('a resumed page re-applies the same revision before acknowledging it again', async () => {
  let renders = 0
  const ctx = controller({ apply: async () => { renders++; return { status: 'ready' } } })
  await ctx.client.tick()
  assert.equal(renders, 1)
  ctx.setSnapshot({ ...snapshot(), resume_required: true })
  await ctx.client.tick()
  assert.equal(renders, 2)
  assert.equal(ctx.calls.filter(c => c.url.endsWith('/ack')).length, 2)
})
test('failed or partial mutation evidence requires review without automatic display success', async () => {
  const ctx = controller(); ctx.setSnapshot({ ...snapshot(), event: { type: 'case_requires_review' } })
  await ctx.client.tick()
  assert.equal(ctx.notifications.at(-1).status, 'failed')
  assert.equal(ctx.calls.some(c => c.url.endsWith('/ack')), false)
})
test('out of order notifications cannot roll a displayed revision backwards', async () => {
  const ctx = controller(); ctx.setSnapshot(snapshot('latest', 3)); await ctx.client.tick()
  ctx.setSnapshot(snapshot('older', 2)); await ctx.client.tick()
  assert.equal(ctx.calls.filter(c => c.url.endsWith('/ack')).length, 1)
  assert.equal(ctx.notifications.at(-1).saved.revision, 'latest')
})
test('a duplicated live tab gets a separate unbound identity', async () => {
  let stored = JSON.stringify({ ui_session_id: 'existing', page_instance: 'old' })
  const storage = { getItem: () => stored, setItem: (_, v) => { stored = v }, removeItem: () => { stored = null } }
  const locks = { request: (name, options, callback) => callback(name.endsWith('existing') ? null : {}) }
  const result = await reservePageIdentity(storage, '#workbench-session=task-a', locks)
  assert.notEqual(result.page.ui_session_id, 'existing')
  assert.equal(result.page.client_session_id, null)
  assert.equal(result.duplicated, true)
  result.release()
})
test('editing while a frame loads cannot produce a synced acknowledgement', async () => {
  let dirty = false
  const ctx = controller({ dirty: () => dirty, apply: async () => { dirty = true; return { status: 'ready' } } })
  await ctx.client.tick()
  assert.equal(ctx.calls.at(-1).data.ui_status, 'conflict')
})

test('bound settings heartbeat attests exact configuration and dirty state, failed capture never invents a fingerprint', async () => {
  const exact = { case_id: 'case-a', base_revision: 'a'.repeat(64), draft_hash: 'b'.repeat(64) }
  let dirty = false, failed = false
  const ctx = controller({ dirty: () => dirty, settingsContext: async () => { if (failed) throw Error('Draft capture pending'); return exact } })
  await ctx.client.tick()
  assert.equal(ctx.calls.find(call => call.url.endsWith('/poll')).data.settings_context, null)
  await ctx.client.tick()
  assert.deepEqual(ctx.calls.filter(call => call.url.endsWith('/poll')).at(-1).data.settings_context, exact)
  dirty = true; ctx.client.invalidate(); await ctx.client.tick()
  assert.equal(ctx.calls.filter(call => call.url.endsWith('/poll')).at(-1).data.dirty, true)
  assert.equal(ctx.notifications.at(-1).status, 'conflict')
  failed = true; await ctx.client.tick()
  assert.equal(ctx.calls.filter(call => call.url.endsWith('/poll')).at(-1).data.settings_context, null)
})


test('unchanged failed display is attempted once while polling retains its original failure detail', async () => {
  let displays = 0
  const ctx = controller({ apply: async () => { displays++; return { status: 'failed', detail: 'Load failed: disk I/O error' } } })
  await ctx.client.tick(); await ctx.client.tick(); await ctx.client.tick()
  assert.equal(displays, 1)
  assert.equal(ctx.calls.filter(c => c.url.endsWith('/poll')).length, 3)
  assert.equal(ctx.notifications.at(-1).status, 'failed')
  assert.equal(ctx.notifications.at(-1).detail, 'Load failed: disk I/O error')
  assert.equal(ctx.calls.filter(c => c.url.endsWith('/ack')).length, 1)
})

test('explicit retry clears the failed display and can acknowledge the same identity as synced', async () => {
  let displays = 0, repaired = false
  const ctx = controller({ apply: async () => { displays++; return repaired ? { status: 'ready' } : { status: 'failed', detail: 'Storage unavailable' } } })
  await ctx.client.tick(); repaired = true
  await ctx.client.tick(); assert.equal(displays, 1)
  await ctx.client.retry()
  assert.equal(displays, 2); assert.equal(ctx.notifications.at(-1).status, 'synced')
  assert.equal(ctx.calls.at(-1).data.ui_status, 'synced')
  await ctx.client.tick(); assert.equal(displays, 2)
})

test('resume and network failure preserve the failed snapshot rather than implicitly retrying it', async () => {
  let displays = 0
  const ctx = controller({ apply: async () => { displays++; throw Error('Original Load failure') } })
  await ctx.client.tick()
  const post = ctx.client.api.post
  ctx.client.api.post = async (url, body) => { if (url.endsWith('/poll')) throw Error('Network unavailable'); return post(url, body) }
  await ctx.client.tick(); assert.equal(ctx.notifications.at(-1).status, 'offline')
  ctx.client.api.post = post
  ctx.setSnapshot({ ...snapshot(), resume_required: true })
  await ctx.client.tick(); await ctx.client.tick()
  assert.equal(displays, 1)
  assert.equal(ctx.notifications.at(-1).status, 'failed')
  assert.equal(ctx.notifications.at(-1).detail, 'Original Load failure')
  assert.equal(ctx.notifications.at(-1).retryable, true)
})

test('changed revision, event, binding, Case and task identities can each attempt a new display', async () => {
  let displays = 0
  const ctx = controller({ apply: async () => { displays++; return { status: 'failed', detail: 'Display unavailable' } } })
  let value = snapshot(); await ctx.client.tick()
  const values = [
    { ...value, saved: { ...value.saved, revision: 'r2' } },
    { ...value, event: { ...value.event, sequence: 2 } },
    snapshot('r1', 2),
    { ...snapshot('r1', 2), saved: { case_id: 'case-b', revision: 'r1' } },
    { ...snapshot('r1', 2), saved: { case_id: 'case-b', revision: 'r1' }, binding: { ...snapshot('r1', 2).binding, client_session_id: 'new-task' } },
  ]
  // Preserve monotonic sequence when testing revision and event within one binding.
  values[1].saved.revision = 'r2'
  for (const next of values) { ctx.setSnapshot(next); await ctx.client.tick(); await ctx.client.tick() }
  assert.equal(displays, values.length + 1)
  assert.equal(ctx.calls.filter(c => c.url.endsWith('/ack')).length, values.length + 1)
})

test('manual same-Case selection explicitly releases a failed load', async () => {
  let displays = 0
  const ctx = controller({ apply: async () => { displays++; return { status: 'failed', detail: 'Load failure' } } })
  await ctx.client.tick(); await ctx.client.select('case-a')
  ctx.setSnapshot(snapshot('r1', 2)); await ctx.client.tick()
  assert.equal(displays, 2)
  assert.equal(ctx.notifications.at(-1).status, 'failed')
})

test('dirty invalidation retains the failed latch and explicit retry cannot replace a local draft', async () => {
  let dirty = false, displays = 0
  const ctx = controller({ dirty: () => dirty, apply: async () => { displays++; return { status: 'failed', detail: 'Load failure' } } })
  await ctx.client.tick(); dirty = true; ctx.client.invalidate(); await ctx.client.tick()
  assert.equal(ctx.notifications.at(-1).status, 'conflict'); assert.equal(displays, 1)
  dirty = false; ctx.client.invalidate(); await ctx.client.tick()
  assert.equal(ctx.notifications.at(-1).detail, 'Load failure'); assert.equal(displays, 1)
  dirty = true; await ctx.client.retry()
  assert.equal(ctx.notifications.at(-1).status, 'conflict'); assert.equal(displays, 1)
  assert.ok(ctx.calls.every(c => !c.url.includes('/execute')))
})

test('an old A-B-A failure cannot relatch or acknowledge after manual selection and a fresh display', async () => {
  let finish, displays = 0
  const ctx = controller({ apply: () => ++displays === 1 ? new Promise(resolve => { finish = resolve }) : Promise.resolve({ status: 'ready' }) })
  const old = ctx.client.tick(); await new Promise(resolve => setImmediate(resolve))
  await ctx.client.select('case-b'); await ctx.client.select('case-a')
  finish({ status: 'failed', detail: 'Obsolete A failure' }); await old
  ctx.setSnapshot(snapshot('r1', 2))
  assert.equal(ctx.calls.some(c => c.url.endsWith('/ack')), false)
  await ctx.client.tick(); await ctx.client.tick()
  assert.equal(displays, 2); assert.equal(ctx.notifications.at(-1).status, 'synced')
  assert.equal(ctx.client.failedDisplay, null)
})

test('lost failed acknowledgement and disposal cannot trigger another failed load or a stale notification', async () => {
  let displays = 0
  const ctx = controller({ apply: async () => { displays++; return { status: 'failed', detail: 'Load failed' } } })
  const post = ctx.client.api.post
  ctx.client.api.post = async (url, body) => { if (url.endsWith('/ack')) throw Error('Acknowledgement lost'); return post(url, body) }
  await ctx.client.tick(); ctx.client.api.post = post; await ctx.client.tick()
  assert.equal(displays, 1); assert.equal(ctx.notifications.at(-1).detail, 'Load failed')
  let finish
  const pending = controller({ apply: () => new Promise(resolve => { finish = resolve }) })
  const tick = pending.client.tick(); await new Promise(resolve => setImmediate(resolve))
  const count = pending.notifications.length; pending.client.stop()
  finish({ status: 'failed', detail: 'Disposed failure' }); await tick
  await pending.client.retry(); await pending.client.tick()
  assert.equal(pending.notifications.length, count)
  assert.equal(pending.calls.some(c => c.url.endsWith('/ack')), false)
  assert.equal(pending.client.failedDisplay, null)
})


test('distinct tasks with the same normal display key do not inherit another task failure latch', async () => {
  const first = snapshot(), second = { ...snapshot(), binding: { ...snapshot().binding, client_session_id: 'other-task' } }
  assert.equal(displayKey(first), displayKey(second))
  assert.equal(displayKey(first), '1:case-a:r1:1')
  const displayed = []
  const ctx = controller({ apply: async value => {
    displayed.push(value.binding.client_session_id)
    return value.binding.client_session_id === 'task' ? { status: 'failed', detail: 'Only the first task failed' } : { status: 'ready' }
  } })
  await ctx.client.tick(); await ctx.client.tick()
  assert.deepEqual(displayed, ['task'])
  assert.equal(ctx.notifications.at(-1).detail, 'Only the first task failed')
  ctx.setSnapshot(second); await ctx.client.tick(); await ctx.client.tick()
  assert.deepEqual(displayed, ['task', 'other-task'])
  assert.equal(ctx.notifications.at(-1).binding.client_session_id, 'other-task')
  assert.equal(ctx.notifications.at(-1).status, 'synced')
  assert.notEqual(ctx.notifications.at(-1).detail, 'Only the first task failed')
  assert.equal(ctx.client.failedDisplay, null)
  assert.deepEqual(ctx.calls.filter(c => c.url.endsWith('/ack')).map(c => c.data.ui_status), ['failed', 'synced'])
})

function guided(mode, version = 1) {
  const state = snapshot('r1', version)
  state.binding.follow = { mode }
  state.binding.command = { step: { revision: 'r1', intent: 'Inspect blade', field: 'U' } }
  return state
}

test('waiting for a supervised step never navigates, acknowledged step reports the rendered set', async () => {
  const selection = { node: 'bc_blade', view: 'geometry', patch: 'blade', face_ids: ['a','b'], field: 'U', path: '0/U', patch_type: 'fixedValue' }
  let renders = 0
  const ctx = controller({ apply: async () => { renders++; return { status: 'ready', selection } } })
  ctx.setSnapshot(guided('paused'))
  await ctx.client.tick()
  assert.equal(renders, 0)
  assert.equal(ctx.notifications.at(-1).status, 'paused')
  ctx.setSnapshot(guided('once', 2))
  await ctx.client.tick()
  assert.equal(renders, 1)
  const ack = ctx.calls.at(-1)
  assert.ok(ack.url.endsWith('/ack'))
  assert.deepEqual(ack.data.selection, selection)
  assert.equal(ack.data.ui_status, 'synced')
})

test('takeover and pause invalidate pending frames immediately', async () => {
  for (const action of ['takeover', 'pause']) {
    let finish
    const ctx = controller({ apply: () => new Promise(resolve => { finish = resolve }) })
    ctx.setSnapshot(guided('auto'))
    const tick = ctx.client.tick()
    await new Promise(resolve => setImmediate(resolve))
    const decision = ctx.client.decide(action)
    finish({ status: 'pending' })
    await Promise.all([tick, decision])
    assert.equal(ctx.calls.find(c => c.url.endsWith('/follow')).data.action, action)
    assert.equal(ctx.calls.some(c => c.url.endsWith('/ack')), false)
  }
})

test('a step with a different revision fails before it can touch the tree', async () => {
  const state = guided('auto')
  state.saved.revision = 'r2'
  let touched = false
  const ctx = controller({ apply: () => { touched = true } })
  ctx.setSnapshot(state)
  await ctx.client.tick()
  assert.equal(touched, false)
  assert.equal(ctx.calls.at(-1).data.ui_status, 'failed')
})

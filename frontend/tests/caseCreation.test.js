import test from 'node:test'
import assert from 'node:assert/strict'
import { useCaseCreation } from '../src/lib/caseCreation.js'

function memory() {
  const values = new Map()
  return { getItem: key => values.get(key), setItem: (key, value) => values.set(key, value), removeItem: key => values.delete(key) }
}
const input = { name: 'new_case', preset: 'backward-step-teaching' }
const applied = { status: 'applied', name: 'new_case', path: '/cases/new_case' }

test('lost creation response survives remount and replays the frozen request', async () => {
  const storage = memory(), requests = [], opened = []
  let lose = true
  const api = { post: async (_url, body) => {
    requests.push(structuredClone(body))
    if (lose) { lose = false; throw new Error('Network Error') }
    return { data: applied }
  } }
  const options = { api, storage, key: 'creation', requestId: () => 'same-id', onCreated: data => opened.push(data.path) }
  const first = useCaseCreation(options)
  await first.create(input)
  assert.equal(first.pending.value.request_id, 'same-id')
  const second = useCaseCreation({ ...options, requestId: () => 'wrong-id' })
  assert.equal(await second.create(input), true)
  assert.deepEqual(requests[0], requests[1])
  assert.deepEqual(opened, ['/cases/new_case'])
  assert.equal(storage.getItem('creation'), undefined)
})

test('a pending request rejects a different preset or name without another POST', async () => {
  let posts = 0
  const creation = useCaseCreation({ api: { post: async () => { posts++; throw new Error('lost') } },
    storage: memory(), key: 'pending', onCreated: () => {} })
  await creation.create(input)
  await creation.create({ ...input, preset: 'blank' })
  await creation.create({ ...input, name: 'other' })
  assert.equal(posts, 1)
  assert.match(creation.error.value, /earlier creation/)
})

test('failure to hydrate an applied Case retains its request for a read-only recovery', async () => {
  let open = false, posts = 0
  const creation = useCaseCreation({ api: {
    post: async () => { posts++; return { data: applied } },
    get: async () => ({ data: applied }),
  }, storage: memory(), key: 'hydrate', onCreated: (_data, context) => open && context === 'current' })
  assert.equal(await creation.create(input, 'obsolete'), false)
  assert.ok(creation.pending.value)
  open = true
  assert.equal(await creation.check('current'), true)
  assert.equal(posts, 1)
  assert.equal(creation.pending.value, null)
})

test('creation validation rejection clears identity; conflicts and unknown outcomes retain it', async () => {
  for (const [status, retained] of [[422, false], [409, true], [503, true]]) {
    const creation = useCaseCreation({ api: { post: async () => {
      throw Object.assign(new Error('rejected'), { response: { status } })
    } }, storage: memory(), key: 'reject', onCreated: () => {} })
    await creation.create(input)
    assert.equal(Boolean(creation.pending.value), retained)
  }
})

test('creation errors include HTTP status and the review or server reason', async () => {
  for (const [status, detail, cause] of [
    [405, 'Creation is disabled in this review workspace.', 'Creation is disabled in this review workspace.'],
    [409, { code: 'case_exists', message: 'No existing Case is overwritten.' }, 'No existing Case is overwritten.'],
    [422, [{ loc: ['body', 'name'], msg: 'Use a valid Case name.' }], 'Use a valid Case name.'],
  ]) {
    const creation = useCaseCreation({ api: { post: async () => {
      throw Object.assign(new Error(`Request failed with status code ${status}`), { response: { status, data: { detail } } })
    } }, storage: memory(), key: 'reject', onCreated: () => {} })
    await creation.create(input)
    assert.equal(creation.error.value, `HTTP ${status} · ${cause}`)
    assert.equal(creation.pending.value, null)
  }
})

test('double submit cannot dispatch a second Case creation', async () => {
  let finish, posts = 0
  const creation = useCaseCreation({ api: { post: () => { posts++; return new Promise(resolve => { finish = resolve }) } },
    storage: memory(), key: 'double', onCreated: () => true })
  const first = creation.create(input)
  assert.equal(await creation.create(input), false)
  finish({ data: applied })
  await first
  assert.equal(posts, 1)
})

test('a hydration validation error cannot erase an already applied creation identity', async () => {
  const creation = useCaseCreation({ api: { post: async () => ({ data: applied }) },
    storage: memory(), key: 'applied-but-unopened', onCreated: async () => {
      throw Object.assign(new Error('Case display rejected'), { response: { status: 422 } })
    } })
  assert.equal(await creation.create(input), false)
  assert.ok(creation.pending.value)
  assert.equal(creation.error.value, 'HTTP 422 · Case display rejected')
})

import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createCaseClient } from '../src/lib/caseClient.js'

test('Case client centralizes revision and import endpoint contracts', () => {
  const calls = []
  const http = {
    post(url, payload, config) {
      calls.push({ method: 'post', url, payload, config })
      return { data: {} }
    },
    get(url, config) {
      calls.push({ method: 'get', url, config })
      return { data: {} }
    },
  }
  const client = createCaseClient(http)
  client.load('/cases/demo')
  client.saveServer({ case_path: '/cases/demo' })
  client.exportArchive({ case_path: '/cases/demo' }, { responseType: 'blob' })
  client.openFolder({ case_path: '/cases/demo' })
  client.checkpoint({ case_path: '/cases/demo' })
  client.revisions('/cases/demo')
  client.restoreRevision('/cases/demo', 'rev-1')
  client.importCase(new FormData())
  client.importCase(new FormData(), { timeout: 1_000, headers: { 'X-Test': '1' } })

  assert.deepEqual(calls.map(call => call.url), [
    '/api/case/load',
    '/api/case/save_server',
    '/api/case/export',
    '/api/case/open_folder',
    '/api/case/checkpoint',
    '/api/case/revisions',
    '/api/case/restore_revision',
    '/api/case/import',
    '/api/case/import',
  ])
  assert.equal(calls[0].config.timeout, 30_000)
  assert.equal(calls[1].config.timeout, 600_000)
  assert.equal(calls[2].config.timeout, 600_000)
  assert.equal(calls[3].config.timeout, 30_000)
  assert.equal(calls[4].config.timeout, 30_000)
  assert.deepEqual(calls[5].config.params, { case_path: '/cases/demo' })
  assert.deepEqual(calls[6].config.params, {
    case_path: '/cases/demo',
    revision_id: 'rev-1',
  })
  assert.deepEqual(calls[7].config, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 600_000,
  })
  assert.deepEqual(calls[8].config, {
    headers: { 'Content-Type': 'multipart/form-data', 'X-Test': '1' },
    timeout: 1_000,
  })
})

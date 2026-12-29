import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { InMemoryTransport } from '@modelcontextprotocol/sdk/inMemory.js'
import { createServer } from '../scripts/server.mjs'
import { registerLauncher } from '../scripts/launcher.mjs'

const origin = 'http://127.0.0.1:17820'
const workspace = 'workspace-a'
const item = { case_id: 'id', name: 'A # & 流', path: '/cases/A # & 流' }
const local = { id: 'mac', name: 'Mac', mode: 'local', configuration: 'saved', browser_url: origin }
const remote = { id: 'default', name: 'pserver', mode: 'ssh', host: 'pserver', configuration: 'saved' }

function connection() {
  const requests = []
  return {
    requests,
    config: async () => ({ mode: 'local', frontend_port: 17820 }),
    status: async () => ({ state: 'connected', workspace_id: workspace, address: { web: origin } }),
    fetch: async (url, opts) => {
      requests.push([opts.method || 'GET', url])
      return Response.json({ protocol: 2, workspace_id: workspace })
    },
    forWorkspace(id) {
      assert.equal(id, workspace)
      return this
    },
    request: async (endpoint, body) => {
      assert.equal(body, undefined)
      requests.push(['GET', endpoint])
      if (endpoint === 'cases') return { workspace_id: workspace, cases: [item] }
      assert.equal(endpoint, 'cases/id/plan')
      return { case_id: item.case_id, case_path: item.path }
    },
  }
}

test('MCP launch opens home without reading Cases and resolves exact encoded project and Plan links', async t => {
  const client = connection()
  client.home = await mkdtemp(path.join(tmpdir(), 'ofw-launch-'))
  const server = createServer(client), consumer = new Client({ name: 'launch', version: '1' })
  const [a, b] = InMemoryTransport.createLinkedPair()
  await server.connect(a)
  await consumer.connect(b)
  t.after(async () => { await consumer.close(); await server.close(); await rm(client.home, { recursive: true, force: true }) })
  const call = async args => {
    const reply = await consumer.callTool({ name: 'workbench_launch', arguments: args })
    return JSON.parse(reply.content[0].text)
  }
  assert.equal((await call({})).browser_url, origin + '/')
  assert.deepEqual(client.requests, [['HEAD', origin + '/'], ['GET', origin + '/api/codex-bridge/info']])
  assert.equal((await call({ view: 'plan' })).code, 'case_required')
  assert.equal((await call({ case_name: 'A' })).code, 'case_not_found')
  for (const [view, key] of [['project', 'project_case'], ['plan', 'flow_plan']]) {
    const result = await call({ server: 'local', case_name: item.name, view })
    assert.equal(result.case_id, 'id')
    const url = new URL(result.browser_url)
    assert.equal(url.origin, origin)
    assert.equal(url.hash, '')
    assert.deepEqual([...url.searchParams], [[key, item.path]])
  }
  assert.equal(client.requests.filter(([, url]) => url.endsWith('/plan')).length, 1)
})

function fixture(servers = [remote, local]) {
  const client = connection(), used = []
  let launch
  registerLauncher((name, description, schema, fn) => { launch = fn }, {
    list: async () => ({ selected: remote.id, servers }),
    clientFor(id) { used.push(id); return client },
  })
  return { client, launch, used }
}

test('one-off server choice never changes selection or falls through to another profile', async () => {
  const { launch, used } = fixture([remote, local, { ...remote, id: 'review', name: 'Review' }])
  for (const server of ['local', undefined, 'mac', 'pserver', 'review', 'Mac', undefined])
    await launch({ server })
  assert.deepEqual(used, ['mac', 'default', 'mac', 'default', 'review', 'mac', 'default'])
  await assert.rejects(launch({ server: 'https://unknown.example' }), { code: 'server_not_found' })
  const other = fixture([local, { ...local, id: 'second' }])
  await assert.rejects(other.launch({ server: 'local' }), { code: 'ambiguous_server' })
  assert.deepEqual(other.used, [])
  await assert.rejects(fixture([]).launch({}), { code: 'setup_required' })
})

test('unpaired local profile offers the verified homepage only', async () => {
  const { client, launch } = fixture([{ ...local, configuration: 'needs_setup' }])
  client.status = client.request = async () => assert.fail('unexpected private request')
  const result = await launch({ server: 'local', case_name: item.name, view: 'plan' })
  assert.equal(result.state, 'browser_only')
  assert.equal(result.browser_url, origin + '/')
  assert.equal(result.pairing_required, true)
})

test('a wrong workspace, invalid page, missing service or mismatched Plan yields no link', async () => {
  const { client, launch } = fixture()
  const args = { case_name: item.name, view: 'plan' }
  client.request = async () => ({ workspace_id: 'other', cases: [item] })
  await assert.rejects(launch(args), { code: 'workbench_workspace_mismatch' })
  client.request = async endpoint => endpoint === 'cases' ? { workspace_id: workspace, cases: [item] }
    : { case_id: item.case_id, case_path: '/different' }
  await assert.rejects(launch(args), { code: 'plan_target_missing' })
  client.fetch = async () => Response.json({ protocol: 2, workspace_id: 'other' })
  await assert.rejects(launch(args), { code: 'different_workspace' })
  client.fetch = async () => Response.json({ protocol: 1 })
  await assert.rejects(launch(args), { code: 'wrong_service' })
  client.fetch = async () => { throw new Error('offline') }
  await assert.rejects(launch(args), { code: 'browser_unreachable' })
  client.status = async () => ({ state: 'connected', address: { web: 'https://user:secret@example.com' } })
  await assert.rejects(launch(args), { code: 'invalid_browser_url' })
})

test('SSH failure can offer one healthy local home only for an empty launch', async () => {
  const { client, launch, used } = fixture()
  client.status = async () => ({ state: 'authorization_required', address: { web: origin } })
  for (const args of [{ server: 'pserver' }, { case_name: item.name }, { view: 'plan', case_name: item.name }])
    await assert.rejects(launch(args), { code: 'authorization_required' })
  assert.deepEqual(used, ['default', 'default', 'default'])
  assert.deepEqual(client.requests, [])
  assert.deepEqual(await launch({}), {
    state: 'browser_only', view: 'home', server_id: 'mac', browser_url: origin + '/',
    fallback_from: 'default', fallback_reason: 'authorization_required',
  })
  assert.deepEqual(client.requests, [['HEAD', origin + '/'], ['GET', origin + '/api/codex-bridge/info']])
  client.fetch = async () => Response.json({ protocol: 1 })
  await assert.rejects(launch({}), { code: 'authorization_required' })
  for (const servers of [[remote], [remote, local, { ...local, id: 'second' }],
    [remote, { ...local, browser_url: 'https://other.example' }]]) {
    const other = fixture(servers)
    other.client.status = client.status
    await assert.rejects(other.launch({}), { code: 'authorization_required' })
    assert.deepEqual(other.client.requests, [])
  }
})

import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, readFile, rm, stat, chmod, symlink } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import http from 'node:http'
import net from 'node:net'
import { EventEmitter } from 'node:events'
import { randomBytes, generateKeyPairSync, verify } from 'node:crypto'
import { WorkspaceClient, BridgeError, saveJSON, loadJSON, validateConfig, sshArgs, sshFailure } from '../scripts/connection.mjs'
import { createGateway, ownerProof } from '../scripts/gateway.mjs'
import { serverProfileRegistry } from '../scripts/serverProfiles.mjs'
import { presentCase } from '../scripts/toolProtocol.mjs'
import { createServer } from '../scripts/server.mjs'
import { setupWizard } from '../scripts/setup.mjs'
import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { InMemoryTransport } from '@modelcontextprotocol/sdk/inMemory.js'
import { ElicitRequestSchema } from '@modelcontextprotocol/sdk/types.js'

test('checking a fresh installation reports setup without making a request', async t => {
  const { client } = await context(t, async () => assert.fail('unexpected request'))
  const info = await serverProfileRegistry(client).check('default')
  assert.equal(info.compute.state, 'setup_required')
  assert.equal(info.browser.state, 'not_checked')
})

async function context(t, fetchImpl) {
  const home = await mkdtemp(path.join(tmpdir(), 'ofw-client-'))
  const client = new WorkspaceClient({ home, fetchImpl })
  t.after(async () => { await client.close(); await rm(home, { recursive: true, force: true }) })
  return { home, client }
}
const response = (value, status = 200) => new Response(JSON.stringify(value), { status })
test('unconfigured MCP launches and status guides setup', async t => {
  const { client } = await context(t)
  const server = createServer(client), consumer = new Client({ name: 'test', version: '1' })
  const [a, b] = InMemoryTransport.createLinkedPair(); await server.connect(a); await consumer.connect(b)
  t.after(async () => { await consumer.close(); await server.close() })
  const version = JSON.parse(await readFile(new URL('../package.json', import.meta.url), 'utf8')).version
  assert.equal(consumer.getServerVersion().version, version)
  for (const name of ['plugin.json', '.codex-plugin/plugin.json', 'package-lock.json']) {
    assert.equal(JSON.parse(await readFile(new URL(`../${name}`, import.meta.url), 'utf8')).version, version)
  }
  const tools = (await consumer.listTools()).tools
  assert.equal(tools.length, 50)
  const progress = tools.find(t => t.name === 'workbench_report_project_progress')
  assert.equal(progress.annotations.readOnlyHint, false)
  for (const key of ['browser_origin','workspace_id','page_id','revision','message'])
    assert.ok(progress.inputSchema.required.includes(key))
  assert.equal(progress.inputSchema.properties.message.maxLength, 160)
  assert.ok(tools.some(tool=>tool.name==='workbench_read_project_draft' && tool.annotations.readOnlyHint))
  const stage = tools.find(tool => tool.name === 'workbench_stage_project_draft')
  assert.equal(stage.annotations.readOnlyHint, false)
  // Codex drops the entire tool if JSON Schema uses positional tuple items.
  const section = stage.inputSchema.properties.plan.properties.section.anyOf.find(item => item.type === 'object')
  const pair = section.properties.points.items
  assert.equal(pair.items.type, 'number')
  assert.equal(pair.minItems, 2)
  assert.equal(pair.maxItems, 2)
  assert.ok(tools.some(tool => tool.name === 'workbench_launch' && tool.annotations.readOnlyHint))
  assert.ok(tools.some(tool => tool.name === 'workbench_open_plan' && tool.annotations.readOnlyHint))
  assert.ok(tools.some(tool => tool.name === 'workbench_read_reference'))
  assert.ok(tools.some(tool => tool.name === 'workbench_open_geometry_studio'))
  const result = await consumer.callTool({ name: 'workbench_status', arguments: {} })
  assert.equal(JSON.parse(result.content[0].text).state, 'setup_required')
  const questions = await consumer.callTool({name: 'workbench_sampling_questions', arguments: { kind: 'point' }})
  assert.equal(JSON.parse(questions.content[0].text).status, 'choose_in_chat')
})
test('sampling asks the current MCP client for placement before contacting a workspace', async t => {
  const { client } = await context(t, () => assert.fail('Sampling question contacted Workbench'))
  const server = createServer(client)
  const consumer = new Client({ name: 'sampling-form', version: '1' }, { capabilities: { elicitation: { form: {} } } })
  const observed = []
  let answer = { action: 'accept', content: { method: 'coordinates', location: '(0.05, -0.005, 0.005)' } }
  consumer.setRequestHandler(ElicitRequestSchema, request => {
    observed.push(request.params)
    return answer
  })
  const [a,b] = InMemoryTransport.createLinkedPair()
  await server.connect(a); await consumer.connect(b)
  t.after(async () => { await consumer.close(); await server.close() })
  const ask = async kind => {
    const reply = await consumer.callTool({ name: 'workbench_sampling_questions', arguments: { kind, language: 'zh-CN' } })
    assert.equal(reply.isError, false, JSON.stringify(reply))
    return JSON.parse(reply.content[0].text)
  }
  const inspection = await consumer.callTool({
    name: 'workbench_sampling_questions', arguments: { kind: 'point', interactive: false },
  })
  assert.equal(JSON.parse(inspection.content[0].text).host_form, true)
  assert.equal(observed.length, 0)
  assert.deepEqual(await ask('point'), {
    status: 'placement_selected', kind: 'point', method: 'coordinates', location: '(0.05, -0.005, 0.005)',
  })
  assert.equal(observed[0].message, '如何指定采样点？')
  assert.deepEqual(observed[0].requestedSchema.properties.method.oneOf.map(option => option.title), ['坐标', '截图', '模型特征', '跳过'])
  answer = { action: 'cancel' }
  assert.deepEqual(await ask('plane'), { status: 'skipped', kind: 'plane' })
  assert.match(observed[1].requestedSchema.properties.location.description, /法向/)
  answer = { action: 'accept', content: { method: 'skip' } }
  assert.deepEqual(await ask('plane'), { status: 'skipped', kind: 'plane' })
})
test('setup offers real choices, persists nonsecret answers and leaves tool paths unknown', async t => {
  const { client, home } = await context(t)
  const transport = { getClientCapabilities: () => ({}) }
  const first = await setupWizard(client, transport, {}, true)
  assert.equal(first.state, 'setup_questions')
  assert.deepEqual(first.questions.properties.compute_target.enum, ['remote_linux', process.platform === 'win32' ? 'wsl' : 'local_linux', 'no_linux'])
  const host = await setupWizard(client, transport, { compute_target: 'remote_linux' })
  assert.ok(host.questions.properties.host)
  const network = await setupWizard(client, transport, { host: 'my-server', install_path: '/opt/workbench' })
  assert.deepEqual(network.questions.properties.network_scope.enum, ['lan', 'public'])
  const installed = await setupWizard(client, transport, { network_scope: 'public', browser_url: 'https://review.example.test' })
  assert.ok(installed.questions.properties.workbench)
  const tools = await setupWizard(client, transport, { workbench: 'existing', openfoam: 'unknown' })
  assert.deepEqual(tools.questions.properties.freecad_status.enum, ['configure_later', 'existing', 'not_installed'])
  const ready = await setupWizard(client, transport, { paraview_status: 'existing', freecad_status: 'configure_later', blender_status: 'not_installed' })
  assert.equal(ready.state, 'ready_to_inspect')
  assert.equal(ready.config.host, 'my-server')
  assert.equal(ready.config.browser_url, 'https://review.example.test')
  assert.equal(ready.optional_tools.paraview, null)
  assert.equal(await loadJSON('credentials.json', home), null)
  assert.equal(await loadJSON('client.json', home), null)
})
test('solver catalog tool uses the exact Case read-only endpoint and rejects filesystem paths', async t => {
  const calls = []
  const server = createServer({ request: async endpoint => { calls.push(endpoint); return { case_id: 'case-a', status: 'unbound', solvers: [] } } })
  const consumer = new Client({ name: 'test', version: '1' })
  const [a,b] = InMemoryTransport.createLinkedPair(); await server.connect(a); await consumer.connect(b)
  t.after(async () => { await consumer.close(); await server.close() })
  const tool = (await consumer.listTools()).tools.find(row => row.name === 'workbench_get_solver_catalog')
  assert.equal(tool.annotations.readOnlyHint, true)
  const result = await consumer.callTool({ name: tool.name, arguments: { case_id: 'case-a' } })
  assert.equal(JSON.parse(result.content[0].text).status, 'unbound')
  assert.deepEqual(calls, ['cases/case-a/solver-catalog'])
  const bad = await consumer.callTool({ name: tool.name, arguments: { case_id: '../outside' } })
  assert.equal(bad.isError, true)
  assert.equal(calls.length, 1)
})
test('credential loader rejects permissive files and symlinks without hiding the security error', async t => {
  if (process.platform === 'win32') return t.skip('POSIX mode check')
  const { home } = await context(t)
  await saveJSON('credentials.json', { identity_id: 'test' }, home)
  const file = path.join(home, 'credentials.json')
  await chmod(file, 0o644)
  await assert.rejects(loadJSON('credentials.json', home), { code: 'insecure_credentials' })
  await rm(file)
  await symlink(path.join(home, 'client.json'), file)
  await assert.rejects(loadJSON('credentials.json', home), { code: 'insecure_credentials' })
})
test('setup elicitation is capability gated and decline performs no installation', async t => {
  const { client } = await context(t)
  let called = 0
  const form = { getClientCapabilities: () => ({ elicitation: { form: {} } }),
    elicitInput: async request => { called++; assert.equal(request.mode, 'form'); return { action: 'decline' } } }
  assert.equal((await setupWizard(client, form)).state, 'setup_paused')
  assert.equal(called, 1)
  assert.equal((await setupWizard(client, form, { compute_target: 'no_linux' })).state, 'linux_host_required')
})
test('check tool uses explicit Case static endpoint, rejects paths and preserves failure codes', async t => {
  const calls = []
  const server = createServer({ request: async endpoint => { calls.push(endpoint); return { case_id: 'case-a', input_revision: 'a'.repeat(64), scope: 'read-only-static-saved-case' } } })
  const consumer = new Client({ name: 'test', version: '1' })
  const [a,b] = InMemoryTransport.createLinkedPair(); await server.connect(a); await consumer.connect(b)
  t.after(async () => { await consumer.close(); await server.close() })
  const tool = (await consumer.listTools()).tools.find(t => t.name === 'workbench_check_case')
  assert.equal(tool.annotations.readOnlyHint, true)
  const value = await consumer.callTool({ name: tool.name, arguments: { case_id: 'case-a' } })
  assert.equal(JSON.parse(value.content[0].text).case_id, 'case-a')
  const bad = await consumer.callTool({ name: tool.name, arguments: { case_id: '../outside' } })
  assert.equal(bad.isError, true)
  assert.deepEqual(calls, ['cases/case-a/check'])
})

test('study tools keep report identity explicit and retrieve knowledge without a mutation', async t => {
  const calls = []
  const server = createServer({ request: async (endpoint, body) => { calls.push({ endpoint, body }); return { scope: 'authorized-workspace', matches: [] } } })
  const consumer = new Client({ name: 'test', version: '1' })
  const [a,b] = InMemoryTransport.createLinkedPair(); await server.connect(a); await consumer.connect(b)
  t.after(async () => { await consumer.close(); await server.close() })
  const tools = (await consumer.listTools()).tools
  for (const name of ['workbench_read_study_document','workbench_find_knowledge']) assert.equal(tools.find(row => row.name === name).annotations.readOnlyHint,true)
  await consumer.callTool({ name: 'workbench_read_study_document', arguments: { case_id: 'case-a', kind: 'frozen-report', report_id: 'a'.repeat(32) } })
  await consumer.callTool({ name: 'workbench_find_knowledge', arguments: { q: 'air & solid' } })
  assert.equal(calls[0].endpoint, 'cases/case-a/study?kind=frozen-report&report_id='+'a'.repeat(32))
  assert.equal(new URL('http://fixture/'+calls[1].endpoint).searchParams.get('q'),'air & solid')
  assert.equal(new URL('http://fixture/'+calls[1].endpoint).searchParams.get('reviewed_only'),'true')
  assert.ok(calls.every(call => call.body === undefined))
})

test('geometry context and immutable annotations stay Case scoped and PNGs use native MCP image blocks', async t => {
  const calls = [], image = Buffer.from('fixture PNG').toString('base64')
  const server = createServer({ request: async endpoint => {
    calls.push(endpoint)
    return endpoint.includes('/annotations/') ? { annotation_id: 'ga_' + 'a'.repeat(32), packet: {
      user_intent: 'Shorten the bracket', original_image_data_url: 'data:image/png;base64,' + image,
      image_data_url: 'data:image/png;base64,' + image, annotation_document: { renderer: 'konva', marks: [] } } }
      : { case_id: 'case-a', active: { revision: 'r000002' } }
  } })
  const consumer = new Client({ name: 'test', version: '1' })
  const [a,b] = InMemoryTransport.createLinkedPair(); await server.connect(a); await consumer.connect(b)
  t.after(async () => { await consumer.close(); await server.close() })
  const tools = (await consumer.listTools()).tools
  for (const name of ['workbench_get_geometry_context', 'workbench_read_geometry_annotation']) assert.equal(tools.find(t => t.name === name).annotations.readOnlyHint, true)
  await consumer.callTool({ name: 'workbench_get_geometry_context', arguments: { case_id: 'case-a', session_id: 'gs_' + 'b'.repeat(32) } })
  const result = await consumer.callTool({ name: 'workbench_read_geometry_annotation', arguments: { case_id: 'case-a', annotation_id: 'ga_' + 'a'.repeat(32) } })
  assert.equal(result.content.filter(item => item.type === 'image').length, 2)
  assert.ok(!result.content[0].text.includes('data:image'))
  assert.equal(JSON.parse(result.content[0].text).packet.user_intent, 'Shorten the bracket')
  assert.equal(calls[0], 'cases/case-a/geometry?session_id=gs_' + 'b'.repeat(32))
  assert.equal(calls[1], 'cases/case-a/geometry/annotations/ga_' + 'a'.repeat(32) + '?include_images=true')
})

test('geometry draft tool uses the existing preview/apply transport and exact receipt', async t => {
  const calls = []
  const server = createServer({ request: async (endpoint, body) => { calls.push({ endpoint, body }); return { status: body.preview ? 'not_executed' : 'applied', preview_id: 'preview-geometry' } } })
  const consumer = new Client({ name: 'test', version: '1' })
  const [a,b] = InMemoryTransport.createLinkedPair(); await server.connect(a); await consumer.connect(b)
  t.after(async () => { await consumer.close(); await server.close() })
  const args = { headless: true, case_id: 'case-a', expected_revision: 'a'.repeat(64), request_id: 'preview-open', command: { mode: 'open', base_revision: null } }
  await consumer.callTool({ name: 'workbench_geometry_draft', arguments: args })
  await consumer.callTool({ name: 'workbench_geometry_draft', arguments: { ...args, request_id: 'apply-open', preview: false, confirm: true, preview_id: 'preview-geometry' } })
  assert.deepEqual(calls.map(call => call.endpoint), ['execute', 'execute'])
  assert.equal(calls[0].body.preview, true); assert.equal(calls[0].body.confirm, false)
  assert.equal(calls[1].body.action.preview_id, 'preview-geometry'); assert.equal(calls[1].body.confirm, true)
  assert.deepEqual(calls[1].body.action.command, args.command)
})
test('lost mutation response is unknown, while explicit preflight rejection is not executed', async t => {
  let error = new BridgeError('service_unavailable', 'Connection lost after sending the request.')
  const server = createServer({ request: async () => { throw error } }), consumer = new Client({ name: 'test', version: '1' })
  const [a, b] = InMemoryTransport.createLinkedPair(); await server.connect(a); await consumer.connect(b)
  t.after(async () => { await consumer.close(); await server.close() })
  const request = { name: 'workbench_execute', arguments: { headless: true, case_id: 'case', expected_revision: 'a'.repeat(64), request_id: 'same', action: { kind: 'set_controldict', field: 'end_time', value: 3 } } }
  const uncertain = await consumer.callTool(request)
  assert.equal(uncertain.isError, true)
  const value = JSON.parse(uncertain.content[0].text)
  assert.equal(value.status, 'unknown'); assert.notEqual(value.applied, false)
  assert.match(value.recovery, /identical request_id/)
  error = new BridgeError('invalid_action', 'Rejected before mutation.', 422)
  assert.equal(JSON.parse((await consumer.callTool(request)).content[0].text).status, 'not_executed')
})
test('preparation tools use shared assessment and revision checked executor without nested reasoning', async t => {
  const calls = []
  const server = createServer({ request: async (route, body) => { calls.push({ route, body }); return { status: 'not_executed', preview_id: 'preview' } } })
  const consumer = new Client({ name: 'test', version: '1' })
  const [a, b] = InMemoryTransport.createLinkedPair(); await server.connect(a); await consumer.connect(b)
  t.after(async () => { await consumer.close(); await server.close() })
  const tools = (await consumer.listTools()).tools
  assert.equal(tools.find(t => t.name === 'workbench_assess_preparation').annotations.readOnlyHint, true)
  assert.equal(tools.find(t => t.name === 'workbench_prepare_case').annotations.readOnlyHint, false)
  await consumer.callTool({ name: 'workbench_assess_preparation', arguments: { case_id: 'flow' } })
  await consumer.callTool({ name: 'workbench_prepare_case', arguments: { case_id: 'flow', expected_revision: 'a'.repeat(64), request_id: 'preview-native', headless: true } })
  assert.equal(calls[0].route, 'cases/flow/preparation')
  assert.equal(calls[1].route, 'execute')
  assert.deepEqual(calls[1].body.action, { kind: 'prepare_case' })
  assert.equal(calls[1].body.preview, true)
  assert.equal(calls[1].body.expected_revision, 'a'.repeat(64))
  assert.equal(calls.length, 2)
})
test('strict host/port validation and host identity is retained', () => {
  for (const host of ['-oProxyCommand=x', 'user@host;rm', 'x\ny', 'a $(x)']) assert.throws(() => validateConfig({ mode: 'ssh', host }))
  assert.throws(() => validateConfig({ mode: 'local', backend_port: 0 }))
  const c = validateConfig({ mode: 'ssh', host: 'my-linux' })
  assert.ok(sshArgs(c).includes('StrictHostKeyChecking=yes')); assert.ok(sshArgs(c).includes('BatchMode=yes'))
})
test('SSH failure classifications avoid leaking stderr', () => {
  assert.equal(sshFailure('Permission denied password secret').code, 'ssh_authentication')
  assert.equal(sshFailure('Host key verification failed').code, 'ssh_host_identity')
  assert.equal(sshFailure('Could not resolve hostname').code, 'ssh_host_unknown')
  assert.equal(sshFailure('Address already in use').code, 'port_in_use')
  assert.ok(!sshFailure('Permission denied secret').message.includes('secret'))
})
test('setup stores private pending authorization separately; repeated setup does not re-pair', async t => {
  let pairs = 0
  const { client, home } = await context(t, async url => {
    if (url.endsWith('/info')) return response({ protocol: 2, device_renewal: 1 })
    if (url.endsWith('/pair')) { pairs++; return response({ code: 'ABCD', device_secret: 'private' }) }
    return response({ detail: { code: 'authorization_pending', message: 'Confirm' } }, 409)
  })
  const result = await client.setup({ mode: 'local' })
  assert.equal(result.state, 'authorization_pending'); assert.ok(!JSON.stringify(result).includes('private'))
  await client.setup({ mode: 'local' }); assert.equal(pairs, 1)
  assert.ok(!(await readFile(path.join(home, 'client.json'), 'utf8')).includes('private'))
  if (process.platform !== 'win32') assert.equal((await stat(path.join(home, 'credentials.json'))).mode & 0o777, 0o600)
})
test('new process migrates a legacy grant and reconnects without exposing credentials', async t => {
  const routes = []
  const { client, home } = await context(t, async url => {
    routes.push(url)
    return response(url.endsWith('/info') ? { protocol: 2, device_renewal: 1 } :
      url.endsWith('/device/attach') ? { attached: true } :
      { access_token: 'private-token', workspace_id: 'workspace' })
  })
  await saveJSON('client.json', validateConfig({ mode: 'local' }), home)
  await saveJSON('credentials.json', { identity_id: 'id', refresh_credential: 'private-refresh' }, home)
  const state = await client.status(); assert.equal(state.state, 'connected'); assert.ok(!JSON.stringify(state).includes('private'))
  assert.ok(routes.some(url => url.endsWith('/device/attach')))
  assert.equal((await loadJSON('device-key.json', home)).identity_id, 'id')
  await client.close(); assert.equal((await client.status()).state, 'connected')
})
test('expired grant rotates with a device signature and never auto-pairs', async t => {
  const { privateKey, publicKey } = generateKeyPairSync('ed25519')
  const routes = []
  const { client, home } = await context(t, async (url, request) => {
    routes.push(url)
    if (url.endsWith('/info')) return response({ protocol: 2, device_renewal: 1 })
    if (url.endsWith('/session')) return request.body.includes('old-refresh')
      ? response({ detail: { code: 'authorization_revoked', message: 'expired' } }, 403)
      : response({ access_token: 'short-token', workspace_id: 'workspace', grant_expires_at: Date.now() / 1000 + 8640000 })
    if (url.endsWith('/device/challenge')) return response({ nonce: 'fresh-nonce', workspace_id: 'workspace' })
    if (url.endsWith('/device/renew')) {
      const body = JSON.parse(request.body)
      const message = Buffer.from(`OFW-device-renew-v1:workspace:id:fresh-nonce`)
      assert.equal(verify(null, message, publicKey, Buffer.from(body.signature, 'base64')), true)
      return response({ refresh_credential: 'new-refresh' })
    }
    throw Error('unexpected route')
  })
  await saveJSON('client.json', validateConfig({ mode: 'local' }), home)
  await saveJSON('credentials.json', { identity_id: 'id', refresh_credential: 'old-refresh' }, home)
  await saveJSON('device-key.json', { identity_id: 'id', public_key: publicKey.export({ format: 'der', type: 'spki' }).subarray(-32).toString('base64'),
    private_key: privateKey.export({ format: 'der', type: 'pkcs8' }).toString('base64') }, home)
  const result = await client.status()
  assert.equal(result.state, 'connected')
  assert.equal((await loadJSON('credentials.json', home)).refresh_credential, 'new-refresh')
  assert.ok(!routes.some(url => url.endsWith('/pair')))
})
test('a foreign listener on the saved gateway port cannot be used as Workbench', async t => {
  const listener = http.createServer((_req, res) => res.writeHead(200).end('not Workbench'))
  await new Promise(resolve => listener.listen(0, '127.0.0.1', resolve))
  t.after(() => new Promise(resolve => listener.close(resolve)))
  const { client, home } = await context(t)
  const port = listener.address().port
  await saveJSON('client.json', { ...validateConfig({ mode: 'ssh', host: 'remote' }), gateway_port: port }, home)
  await saveJSON('gateway.json', { gateway_port: port, secret: 'local-secret' }, home)
  await assert.rejects(client.connect(), e => e.code === 'gateway_port_conflict')
})
test('a reconnecting gateway cannot masquerade as a different service or replay a write', async t => {
  let calls = 0
  const { client, home } = await context(t, async () => {
    calls++
    return new Response('<html>Reconnecting</html>', { status: 503 })
  })
  await saveJSON('client.json', validateConfig({ mode: 'local' }), home)
  await assert.rejects(client.raw('execute', {}), e => e.code === 'service_unavailable' && e.status === 503)
  assert.equal(calls, 1)
})
test('revocation never causes implicit pairing; inaccessible service retains credential', async t => {
  const routes = []
  const { client, home } = await context(t, async url => { routes.push(url); return response(url.endsWith('/info') ? { protocol: 2, device_renewal: 1 } : { detail: { code: 'authorization_revoked', message: 'revoked' } }, url.endsWith('/info') ? 200 : 403) })
  await saveJSON('client.json', validateConfig({ mode: 'local' }), home)
  await saveJSON('credentials.json', { identity_id: 'id', refresh_credential: 'credential' }, home)
  assert.equal((await client.status()).state, 'authorization_revoked'); assert.ok(!routes.some(x => x.endsWith('/pair')))
  client.fetch = async () => { throw Error('offline') }
  assert.equal((await client.status()).state, 'service_unavailable'); assert.equal((await loadJSON('credentials.json', home)).identity_id, 'id')
})
test('cannot silently apply an old credential to another server', async t => {
  const { client, home } = await context(t)
  await saveJSON('client.json', validateConfig({ mode: 'local' }), home); await saveJSON('credentials.json', { identity_id: 'id' }, home)
  await assert.rejects(client.setup({ mode: 'ssh', host: 'different' }), e => e.code === 'connection_exists')
})
test('parallel reads share one tunnel establishment and one credential renewal', async t => {
  const { client, home } = await context(t, async () => response({ access_token: 'token', workspace_id: 'w' }))
  await saveJSON('credentials.json', { identity_id: 'id', refresh_credential: 'private' }, home)
  await saveJSON('device-key.json', { identity_id: 'id', private_key: 'unused', public_key: 'unused' }, home)
  let tunnels = 0, sessions = 0
  client.connectOnce = async () => { tunnels++; await new Promise(r => setTimeout(r, 20)); return { api: 'http://127.0.0.1:8000' } }
  const values = await Promise.all([client.connect(), client.connect(), client.connect()])
  assert.equal(tunnels, 1); assert.deepEqual(values[0], values[1])
  client.raw = async () => { sessions++; await new Promise(r => setTimeout(r, 20)); return { access_token: 'token', workspace_id: 'w' } }
  await Promise.all([client.authorize(), client.authorize()]); assert.equal(sessions, 1)
})
test('an expired access session retries the exact request once, without pairing', async t => {
  const bodies = []; let writes = 0, renewals = 0
  const { client, home } = await context(t, async (url, req) => {
    if (url.endsWith('/session')) { renewals++; return response({ access_token: 'token-' + renewals, workspace_id: 'w' }) }
    bodies.push(req.body); writes++
    return writes === 1 ? response({ detail: { code: 'session_expired', message: 'renew' } }, 401) : response({ status: 'applied' })
  })
  await saveJSON('client.json', validateConfig({ mode: 'local' }), home)
  await saveJSON('credentials.json', { identity_id: 'id', refresh_credential: 'private' }, home)
  await saveJSON('device-key.json', { identity_id: 'id', private_key: 'unused', public_key: 'unused' }, home)
  assert.equal((await client.request('execute', { request_id: 'same' })).status, 'applied')
  assert.equal(renewals, 2); assert.equal(bodies[0], bodies[1])
})
test('legacy server does not receive a new workspace grant', async t => {
  const routes = []
  const { client } = await context(t, async url => { routes.push(url); return response({ protocol: 1 }) })
  await assert.rejects(client.setup({ mode: 'local' }), e => e.code === 'upgrade_required')
  assert.equal(routes.length, 1)
})
test('disconnect keeps saved authorization and never invokes job cancellation', async t => {
  const { client, home } = await context(t)
  await saveJSON('credentials.json', { identity_id: 'id' }, home)
  const result = await client.disconnect()
  assert.equal(result.jobs_cancelled, false); assert.equal((await loadJSON('credentials.json', home)).identity_id, 'id')
})

test('stable gateway retains the same origin across a tunnel restart and rejects a foreign port', async t => {
  const home = await mkdtemp(path.join(tmpdir(), 'ofw-gateway-'))
  t.after(() => rm(home, { recursive: true, force: true }))
  const reserve = http.createServer()
  await new Promise(resolve => reserve.listen(0, '127.0.0.1', resolve))
  const port = reserve.address().port
  await new Promise(resolve => reserve.close(resolve))
  const children = []
  const spawnImpl = (_command, args) => {
    const child = new EventEmitter()
    child.exitCode = null; child.killed = false; child.stderr = new EventEmitter()
    const mappings = args.filter((value, index) => args[index - 1] === '-L')
    const servers = mappings.map((value, index) => {
      const local = Number(value.split(':')[1])
      const server = http.createServer((_req, res) => res.writeHead(200, { 'content-type': 'text/plain' }).end(index === 0 ? '{"protocol":2}' : 'web-ok'))
      server.listen(local, '127.0.0.1')
      return server
    })
    child.kill = () => {
      child.killed = true; child.exitCode = 0
      for (const server of servers) server.close()
      child.emit('exit', 0)
    }
    children.push(child)
    return child
  }
  const config = { ...validateConfig({ mode: 'ssh', host: 'test-host' }), gateway_port: port }
  await saveJSON('client.json', config, home)
  await saveJSON('gateway.json', { gateway_port: port, secret: 'local-control-secret' }, home)
  const gateway = await createGateway({ home, config, secret: 'local-control-secret', spawnImpl, interval: 100 })
  t.after(() => gateway.close())
  const url = `http://127.0.0.1:${port}`
  const until = Date.now() + 5000
  while (gateway.status().state !== 'connected' && Date.now() < until) await new Promise(resolve => setTimeout(resolve, 50))
  assert.equal(gateway.status().state, 'connected')
  assert.equal(await fetch(url).then(r => r.text()), 'web-ok')
  const first = new WorkspaceClient({ home })
  assert.equal((await first.connect()).web, url)
  await first.close()
  const restarted = new WorkspaceClient({ home })
  assert.equal((await restarted.connect()).web, url)
  const nonce = randomBytes(16).toString('hex')
  assert.equal(await fetch(`${url}/_ofw/owner?nonce=${nonce}`).then(r => r.text()), ownerProof('local-control-secret', nonce))
  await assert.rejects(createGateway({ home, config, secret: 'different-secret' }), e => e.code === 'EADDRINUSE')
  children[0].kill()
  const reconnectBy = Date.now() + 5000
  while ((gateway.status().state !== 'connected' || children.length < 2) && Date.now() < reconnectBy) await new Promise(resolve => setTimeout(resolve, 50))
  assert.equal(gateway.status().state, 'connected')
  assert.equal(await fetch(url).then(r => r.text()), 'web-ok')
})

test('editor gateway proxies HTTP and WebSocket without bypassing IDE authentication', async t => {
  const home = await mkdtemp(path.join(tmpdir(), 'ofw-editor-'))
  t.after(() => rm(home, { recursive: true, force: true }))
  const reserve = () => new Promise(resolve => {
    const server = net.createServer(); server.listen(0, '127.0.0.1', () => {
      const port = server.address().port; server.close(() => resolve(port))
    })
  })
  const gatewayPort = await reserve(), editorPort = await reserve()
  const children = []
  const spawnImpl = (_command, args) => {
    const child = new EventEmitter()
    child.exitCode = null; child.killed = false; child.stderr = new EventEmitter()
    const mappings = args.filter((value, index) => args[index - 1] === '-L')
    const servers = mappings.map((value, index) => {
      const local = Number(value.split(':')[1])
      const server = http.createServer((req, res) => {
        if (index === 0) res.writeHead(200).end('{"protocol":2}')
        else if (index === 1) res.writeHead(200).end('workbench')
        else res.writeHead(req.headers.cookie === 'ide=valid' ? 200 : 401).end('editor')
      })
      if (index === 2) server.on('upgrade', (req, socket) => {
        socket.end(req.headers.cookie === 'ide=valid' ? 'HTTP/1.1 101 Switching Protocols\r\n\r\n' : 'HTTP/1.1 401 Unauthorized\r\n\r\n')
      })
      server.listen(local, '127.0.0.1'); return server
    })
    child.kill = () => { child.killed = true; child.exitCode = 0; servers.forEach(server => server.close()); child.emit('exit', 0) }
    children.push(child); return child
  }
  const config = { ...validateConfig({ mode: 'ssh', host: 'test-host', editor_remote_port: 8680,
    editor_gateway_port: editorPort }), gateway_port: gatewayPort }
  const gateway = await createGateway({ home, config, secret: 'editor-secret', spawnImpl, interval: 100 })
  t.after(() => gateway.close())
  const deadline = Date.now() + 3000
  while (gateway.status().state !== 'connected' && Date.now() < deadline) await new Promise(resolve => setTimeout(resolve, 20))
  assert.equal(gateway.status().state, 'connected')
  const url = `http://localhost:${editorPort}/?folder=%2Fsrv%2Fcases%2FCase+A`
  assert.equal((await fetch(url)).status, 401)
  assert.equal((await fetch(url, { headers: { Cookie: 'ide=valid' } })).status, 200)
  const upgrade = await new Promise((resolve, reject) => {
    const socket = net.connect(editorPort, 'localhost')
    socket.on('connect', () => socket.write(`GET / HTTP/1.1\r\nHost: 127.0.0.1:${editorPort}\r\nConnection: Upgrade\r\nUpgrade: websocket\r\nCookie: ide=valid\r\n\r\n`))
    socket.once('data', data => { resolve(data.toString()); socket.destroy() })
    socket.once('error', reject)
  })
  assert.match(upgrade, /101 Switching Protocols/)
  assert.equal(children.length, 1)
})

test('interactive mutations require an explicit task; task URL uses the client forwarding address', async t => {
  const calls = []
  const server = createServer({ address: { web: 'http://127.0.0.1:53354' }, request: async (endpoint, args) => {
    calls.push({ endpoint, args })
    return { client_session_id: 'task-explicit', binding_version: 0 }
  } }), consumer = new Client({ name: 'test', version: '1' })
  const [a, b] = InMemoryTransport.createLinkedPair(); await server.connect(a); await consumer.connect(b)
  t.after(async () => { await consumer.close(); await server.close() })
  const rejected = await consumer.callTool({ name: 'workbench_create_case', arguments: { name: 'draft', request_id: 'new' } })
  assert.equal(JSON.parse(rejected.content[0].text).code, 'interaction_required')
  assert.equal(calls.length, 0)
  const task = JSON.parse((await consumer.callTool({ name: 'workbench_begin_interaction', arguments: { request_id: 'task' } })).content[0].text)
  assert.equal(task.browser_url, 'http://127.0.0.1:53354/#workbench-session=task-explicit')
  assert.equal(calls[0].endpoint, 'interactions')
})

test('an authorization refresh cannot replay a request into another workspace', async () => {
  const client = new WorkspaceClient()
  const workspaces = ['first', 'second']
  client.authorize = async () => ({ workspace_id: workspaces.shift() })
  let count = 0
  client.raw = async () => { count++; throw new BridgeError('expired', 'Expired', 401) }
  await assert.rejects(client.forWorkspace('first').request('execute', {}), { code: 'workbench_workspace_mismatch' })
  assert.equal(count, 1)
})

test('present uses the returned display evidence and detects a superseded command', async () => {
  const revision = 'a'.repeat(64)
  const args = { client_session_id: 'task-a', case_id: 'fixture', binding_version: 2,
    command_id: 'show-inlet', step: { revision, intent: 'Check inlet' } }
  const synced = { ui_status: 'synced', case_id: 'fixture', displayed_case_id: 'fixture',
    displayed_revision: revision, binding_version: 3, follow: { shown: { command_id: 'show-inlet', revision } } }
  const run = change => presentCase({ request: async endpoint => {
    assert.equal(endpoint, 'present')
    return { ...synced, ...change }
  } }, args)
  assert.equal((await run({})).ui_status, 'synced')
  assert.equal((await run({ ui_status: 'paused' })).ui_status, 'paused')
  for (const change of [{ binding_version: 4 }, { displayed_case_id: 'other' }, { follow: {} },
    { displayed_revision: 'b'.repeat(64) }, { follow: { shown: { command_id: 'show-outlet', revision } } }])
    assert.equal((await run(change)).ui_status, 'conflict')
})

test('workspace tool presents one explicit Case and returns a separately authenticated IDE URL', async t => {
  const calls = []
  const server = createServer({ address: { web: 'http://127.0.0.1:53000' },
    request: async (endpoint, body) => {
      calls.push({ endpoint, body })
      if (endpoint.startsWith('cases/')) return { case_id: 'case-a', name: '测试 Case', revision: 'a'.repeat(64) }
      if (endpoint === 'present') return { command_id: body.command_id }
      return { case_id: 'case-a', binding_version: 3, ui_status: 'synced', displayed_case_id: 'case-a', displayed_revision: 'a'.repeat(64) }
    }, editorForCase: async () => ({ status: 'service_reachable', case_name: '测试 Case',
      case_path: '/srv/cases/测试 Case', origin: 'http://localhost:53001' }) })
  const consumer = new Client({ name: 'test', version: '1' })
  const [a, b] = InMemoryTransport.createLinkedPair(); await server.connect(a); await consumer.connect(b)
  t.after(async () => { await consumer.close(); await server.close() })
  const result = await consumer.callTool({ name: 'workbench_open_workspace', arguments: {
    case_id: 'case-a', client_session_id: 'task-a', binding_version: 2, command_id: 'show-a' } })
  const value = JSON.parse(result.content[0].text)
  assert.equal(value.workbench.browser_url, 'http://127.0.0.1:53000/#workbench-session=task-a')
  assert.equal(new URL(value.editor.browser_url).searchParams.get('folder'), '/srv/cases/测试 Case')
  assert.equal(value.editor.status, 'browser_validation_required')
  assert.deepEqual(calls.map(call => call.endpoint), ['cases/case-a', 'present', 'interactions/task-a'])
  assert.equal(calls[1].body.case_id, 'case-a')
})

test('Geometry Studio tool returns a Case-scoped standalone tab URL', async t => {
  const calls = []
  const server = createServer({ address: { web: 'http://127.0.0.1:53010/' },
    request: async endpoint => {
      calls.push(endpoint)
      return { case_id: 'case-a', case_path: '/srv/cases/case-a' }
    } })
  const consumer = new Client({ name: 'test', version: '1' })
  const [a, b] = InMemoryTransport.createLinkedPair(); await server.connect(a); await consumer.connect(b)
  t.after(async () => { await consumer.close(); await server.close() })
  const result = await consumer.callTool({ name: 'workbench_open_geometry_studio', arguments: { case_id: 'case-a' } })
  const value = JSON.parse(result.content[0].text)
  const url = new URL(value.browser_url)
  assert.equal(url.origin, 'http://127.0.0.1:53010')
  assert.equal(url.searchParams.get('geometry-studio'), '1')
  assert.equal(url.searchParams.get('case_id'), 'case-a')
  assert.equal(url.searchParams.get('case_path'), '/srv/cases/case-a')
  assert.equal(value.open_in, 'new_tab')
  assert.deepEqual(calls, ['cases/case-a'])
})

test('successful save with disconnected display remains applied and is never resubmitted', async t => {
  const calls = []
  const server = createServer({ request: async (endpoint, args) => {
    calls.push({ endpoint, args })
    if (endpoint === 'execute') return { case_id: 'case-a', status: 'applied', revision: 'b'.repeat(64) }
    throw new BridgeError('service_unavailable', 'Tunnel lost')
  } }), consumer = new Client({ name: 'test', version: '1' })
  const [a, b] = InMemoryTransport.createLinkedPair(); await server.connect(a); await consumer.connect(b)
  t.after(async () => { await consumer.close(); await server.close() })
  const reply = await consumer.callTool({ name: 'workbench_execute', arguments: {
    client_session_id: 'task', binding_version: 2, case_id: 'case-a', expected_revision: 'a'.repeat(64),
    request_id: 'save', action: { kind: 'set_controldict', field: 'end_time', value: 3 },
  } })
  const result = JSON.parse(reply.content[0].text)
  assert.equal(result.operation_status, 'applied'); assert.equal(result.ui_status, 'offline')
  assert.equal(calls.filter(c => c.endpoint === 'execute').length, 1)
  assert.deepEqual(calls[0].args.interaction, { client_session_id: 'task', binding_version: 2 })
  assert.equal(Object.hasOwn(calls[0].args, 'headless'), false)
})

test('a different displayed Case cannot certify the operation Case as synced', async t => {
  const server = createServer({ address: { web: 'http://127.0.0.1:9999' }, request: async endpoint => endpoint === 'execute'
    ? { case_id: 'case-a', status: 'applied', revision: 'a'.repeat(64) }
    : { case_id: 'case-b', ui_status: 'synced', displayed_case_id: 'case-b', displayed_revision: 'b'.repeat(64), binding_version: 3 } })
  const consumer = new Client({ name: 'test', version: '1' })
  const [a, b] = InMemoryTransport.createLinkedPair(); await server.connect(a); await consumer.connect(b)
  t.after(async () => { await consumer.close(); await server.close() })
  const reply = await consumer.callTool({ name: 'workbench_execute', arguments: {
    client_session_id: 'task', binding_version: 2, case_id: 'case-a', expected_revision: 'a'.repeat(64),
    request_id: 'save', action: { kind: 'set_controldict', field: 'end_time', value: 3 },
  } })
  assert.equal(JSON.parse(reply.content[0].text).ui_status, 'conflict')
})

test('typed suggestion tools read exact durable request and stage metadata without display or fake approval', async t => {
  const calls = []
  const server = createServer({ request: async (endpoint, args) => {
    calls.push({ endpoint, args })
    return { status: endpoint === 'execute' ? 'proposal_staged' : 'pending', case_id: 'case-a', case_inputs_changed: false, human_approval: false }
  } }), consumer = new Client({ name: 'test', version: '1' })
  const [a, b] = InMemoryTransport.createLinkedPair(); await server.connect(a); await consumer.connect(b)
  t.after(async () => { await consumer.close(); await server.close() })
  const tools = (await consumer.listTools()).tools
  assert.ok(tools.find(row => row.name === 'workbench_get_settings_request').annotations.readOnlyHint)
  const proposal = { schema_version: 1, suggestion_request_id: 'selected-request', case_id: 'case-a', base_revision: 'a'.repeat(64), draft_hash: 'b'.repeat(64),
    target: { kind: 'solver', id: 'solver', label: 'Solver' }, changes: [{ key: 'solver.delta_t', before: .005, after: .0025, unit: 's', reason: 'Compare sensitivity.' }], advice: 'Review this trial change.' }
  const read = await consumer.callTool({ name: 'workbench_get_settings_request', arguments: { case_id: 'case-a', suggestion_request_id: 'selected-request' } })
  assert.equal(read.isError, false)
  assert.equal(calls[0].endpoint, 'suggestions/selected-request?case_id=case-a')
  const input = { case_id: 'case-a', expected_revision: 'a'.repeat(64), request_id: 'stage-selected', proposal }
  const staged = await consumer.callTool({ name: 'workbench_stage_settings_proposal', arguments: input })
  assert.equal(staged.isError, false)
  assert.equal(JSON.parse(staged.content[0].text).human_approval, false)
  assert.equal(calls[1].endpoint, 'execute')
  assert.deepEqual(calls[1].args, { case_id: input.case_id, expected_revision: input.expected_revision, request_id: input.request_id,
    preview: false, confirm: false, action: { kind: 'stage_settings_proposal', proposal } })
  const bad = await consumer.callTool({ name: 'workbench_stage_settings_proposal', arguments: { ...input, proposal: { ...proposal, approved: true } } })
  assert.equal(bad.isError, true)
  assert.equal(calls.length, 2)
  // The installed generic tool remains workable with an explicitly metadata-only headless request.
  const generic = await consumer.callTool({ name: 'workbench_execute', arguments: { case_id: input.case_id, expected_revision: input.expected_revision,
    request_id: 'old-client-read', headless: true, action: { kind: 'read_settings_request', suggestion_request_id: 'selected-request' } } })
  assert.equal(generic.isError, false)
  assert.equal(calls.at(-1).args.action.kind, 'read_settings_request')
  assert.equal(Object.hasOwn(calls.at(-1).args, 'interaction'), false)
})

test('Simulation Plan proposals retain the exact revisions and can only be staged', async t => {
  const calls = []
  const server = createServer({ request: async (endpoint, payload) => {
    calls.push({ endpoint, payload })
    return { status: 'pending' }
  } }), consumer = new Client({ name: 'test', version: '1' })
  const [a, b] = InMemoryTransport.createLinkedPair()
  await server.connect(a)
  await consumer.connect(b)
  t.after(async () => { await consumer.close(); await server.close() })
  const identity = { case_id: 'fluid-case', expected_revision: 'a'.repeat(64), request_id: 'plan-proposal' }
  const proposal = { plan_revision: 'b'.repeat(64), summary: 'Document load tolerance',
    sections: { validation_plan: 'Verify the interface force.' } }
  const response = await consumer.callTool({ name: 'workbench_stage_plan_change', arguments: { ...identity, ...proposal } })
  assert.equal(response.isError, false)
  assert.equal(JSON.parse(response.content[0].text).status, 'pending')
  assert.deepEqual(calls, [{ endpoint: 'execute', payload: { ...identity, preview: false,
    confirm: false, action: { kind: 'stage_plan_change', proposal } } }])
})

test('generic installed transport carries exact chat-confirmed save identity and forbids headless application', async t => {
  const calls = []
  const revision = 'b'.repeat(64)
  const server = createServer({ request: async (endpoint, payload) => {
    calls.push({ endpoint, payload })
    return endpoint === 'execute' ? { status: 'applied', case_id: 'case-a', revision, native_files_updated: false }
      : { case_id: 'case-a', ui_status: 'synced', displayed_revision: revision, displayed_case_id: 'case-a', binding_version: 2 }
  } })
  const consumer = new Client({ name: 'test', version: '1' })
  const [a,b] = InMemoryTransport.createLinkedPair(); await server.connect(a); await consumer.connect(b)
  t.after(async () => { await consumer.close(); await server.close() })
  const action = { kind: 'apply_settings_proposal', suggestion_request_id: 'exact-request', base_revision: 'a'.repeat(64),
    draft_hash: 'c'.repeat(64), target: { kind: 'mesh', id: 'mesh', label: 'Mesh' }, proposal_digest: 'd'.repeat(64),
    confirmed_changes: [{ key: 'mesh.cells_x', before: 24, after: 48, unit: 'cells', reason: 'Selected option.' }], human_confirmation: 'The human chose this exact displayed option.' }
  const args = { case_id: 'case-a', expected_revision: 'a'.repeat(64), request_id: 'exact-save', confirm: true, action }
  for (const headless of [true, false]) {
    const bad = await consumer.callTool({ name: 'workbench_execute', arguments: { ...args, headless } })
    assert.equal(bad.isError, true); assert.equal(JSON.parse(bad.content[0].text).code, 'interaction_required')
  }
  assert.deepEqual(calls, [])
  const good = await consumer.callTool({ name: 'workbench_execute', arguments: { ...args, client_session_id: 'task', binding_version: 2 } })
  const receipt = JSON.parse(good.content[0].text)
  assert.equal(receipt.status, 'applied'); assert.equal(receipt.ui_status, 'synced')
  assert.equal(receipt.native_files_updated, false)
  assert.deepEqual(calls[0], { endpoint: 'execute', payload: { ...args, preview: false, interaction: { client_session_id: 'task', binding_version: 2 } } })
})

test('installed generic execute schema carries a compact reference resolver without current Case or mutation', async t => {
  const calls=[]
  const server=createServer({request:async(endpoint,payload)=>{calls.push({endpoint,payload});return {status:'read',case_id:'original-case',case_inputs_changed:false,suggestion:{target:{kind:'monitor',id:'probe_a'},stale:false,status:'pending'}}}})
  const consumer=new Client({name:'old-generic-client',version:'0.8.1'})
  const [a,b]=InMemoryTransport.createLinkedPair();await server.connect(a);await consumer.connect(b)
  t.after(async()=>{await consumer.close();await server.close()})
  const token='WB-EjRWeBI0QjSCNBI0VniavA'
  const args={case_id:token,expected_revision:'0'.repeat(64),request_id:'resolve-reference',preview:true,confirm:false,headless:true,action:{kind:'resolve_settings_reference',reference:token}}
  const result=await consumer.callTool({name:'workbench_execute',arguments:args})
  assert.equal(result.isError,false)
  const {headless,...payload}=args
  assert.deepEqual(calls,[{endpoint:'execute',payload}])
  assert.equal(JSON.parse(result.content[0].text).case_id,'original-case')
  assert.equal(Object.hasOwn(calls[0].payload,'interaction'),false)
})

test('reading a Workbench reference uses the exact token and a read-only request', async t => {
  const token = 'WB-EjRWeBI0QjSCNBI0VniavA'
  const calls = []
  const saved = { status: 'read', case_id: 'one-way-solid', revision: 'a'.repeat(64),
    case_inputs_changed: false, suggestion: { status: 'reference', stale: true, target: { kind: 'patch', id: 'interface' } } }
  const server = createServer({ request: async (endpoint, payload) => { calls.push({ endpoint, payload }); return saved } })
  const consumer = new Client({ name: 'reference-client', version: '1' })
  const [a, b] = InMemoryTransport.createLinkedPair()
  await server.connect(a)
  await consumer.connect(b)
  t.after(async () => { await consumer.close(); await server.close() })
  const { tools } = await consumer.listTools()
  assert.equal(tools.find(tool => tool.name === 'workbench_read_reference').annotations.readOnlyHint, true)
  const response = await consumer.callTool({ name: 'workbench_read_reference', arguments: { reference: token } })
  assert.deepEqual(JSON.parse(response.content[0].text), saved)
  assert.equal(calls.length, 1)
  const { request_id, ...request } = calls[0].payload
  assert.match(request_id, /^[a-f0-9-]{36}$/)
  assert.deepEqual({ endpoint: calls[0].endpoint, request }, { endpoint: 'execute', request: {
    case_id: token, expected_revision: '0'.repeat(64), preview: true, confirm: false,
    action: { kind: 'resolve_settings_reference', reference: token },
  } })
})

test('physical context receipt requires a linked page and travels through existing generic execute', async t => {
  const calls=[]
  const server=createServer({request:async(endpoint,payload)=>{calls.push({endpoint,payload});return {status:'solver_review_accepted',case_inputs_changed:false}}})
  const consumer=new Client({name:'test',version:'1'})
  const [a,b]=InMemoryTransport.createLinkedPair();await server.connect(a);await consumer.connect(b)
  t.after(async()=>{await consumer.close();await server.close()})
  const args={case_id:'case-a',expected_revision:'a'.repeat(64),request_id:'review-one',confirm:true,
    action:{kind:'accept_solver_review',suggestion_request_id:'physics-one',decision_hash:'d'.repeat(64),review_digest:'e'.repeat(64),human_confirmation:'The human confirmed this exact review.'}}
  const denied=await consumer.callTool({name:'workbench_execute',arguments:{...args,headless:true}})
  assert.equal(denied.isError,true);assert.equal(JSON.parse(denied.content[0].text).code,'interaction_required')
  assert.deepEqual(calls,[])
  const result=await consumer.callTool({name:'workbench_execute',arguments:{...args,client_session_id:'task',binding_version:2}})
  assert.equal(JSON.parse(result.content[0].text).case_inputs_changed,false)
  assert.equal(calls[0].payload.action.review_digest,'e'.repeat(64))
  assert.deepEqual(calls[0].payload.interaction,{client_session_id:'task',binding_version:2})
})

test('STL boundary tool carries exact Body proposal and explicit confirmation through typed transport', async t => {
  const calls = []
  const server = createServer({ request: async (endpoint, body) => {
    calls.push({ endpoint, body })
    return { status: body.preview ? 'not_executed' : 'applied', result: { preview_id: 'b'.repeat(32) } }
  } })
  const consumer = new Client({ name: 'test', version: '1' })
  const [a, b] = InMemoryTransport.createLinkedPair(); await server.connect(a); await consumer.connect(b)
  t.after(async () => { await consumer.close(); await server.close() })
  const args = { headless: true, case_id: 'fluid-case', expected_revision: 'a'.repeat(64), request_id: 'inspect-stl', command: { mode: 'inspect', body_name: 'Flow' } }
  await consumer.callTool({ name: 'workbench_surface_regions', arguments: args })
  await consumer.callTool({ name: 'workbench_surface_regions', arguments: { ...args, request_id: 'apply-stl', preview: false, confirm: true, command: { mode: 'apply', body_name: 'Flow', preview_id: 'b'.repeat(32) } } })
  assert.deepEqual(calls.map(call => call.endpoint), ['execute', 'execute'])
  assert.equal(calls[0].body.action.kind, 'surface_regions')
  assert.deepEqual(calls[0].body.action.command, args.command)
  assert.equal(calls[0].body.preview, true); assert.equal(calls[0].body.confirm, false)
  assert.equal(calls[1].body.case_id, 'fluid-case'); assert.equal(calls[1].body.expected_revision, args.expected_revision)
  assert.equal(calls[1].body.action.command.preview_id, 'b'.repeat(32)); assert.equal(calls[1].body.confirm, true)
})

test('saved server selection uses isolated credentials and never sends them to the browser origin', async t => {
  const calls = []
  const reviewWorkspace = '55555555-1234-4a00-af00-012345678901'
  const workspaceFor = url => url.port === '8001' ? reviewWorkspace : 'workspace-first'
  const { home, client } = await context(t, async (value, request) => {
    const url = new URL(value)
    const workspace = workspaceFor(url)
    calls.push({ url, request, workspace })
    if (url.hostname === 'review.example.test')
      return response({ protocol: 2, workspace_id: reviewWorkspace, version: '0.11.15' })
    if (url.pathname.endsWith('/info')) return response({ protocol: 2, device_renewal: 1, workspace_id: workspace })
    if (url.pathname.endsWith('/pair')) return response({ code: 'second-code', device_secret: 'second-secret' })
    if (url.pathname.endsWith('/redeem')) return response({ identity_id: 'second-id', refresh_credential: 'second-refresh' })
    if (url.pathname.endsWith('/device/attach')) return response({})
    if (url.pathname.endsWith('/session')) return response({ access_token: workspace, workspace_id: workspace })
    if (url.pathname.endsWith('/execute')) return response({ received: JSON.parse(request.body), workspace })
    if (url.pathname.endsWith('/catalog')) return response({ workspace })
    if (url.pathname.endsWith('/cases')) return response({ workspace })
    throw new Error('Unexpected request')
  })
  await saveJSON('client.json', validateConfig({ mode: 'local' }), home)
  await saveJSON('credentials.json', { identity_id: 'first-id', refresh_credential: 'first-refresh' }, home)
  const server = createServer(client), consumer = new Client({ name: 'profiles-test', version: '1' })
  const [a,b] = InMemoryTransport.createLinkedPair()
  await server.connect(a); await consumer.connect(b)
  t.after(async () => { await consumer.close(); await server.close() })
  const call = async (name, args = {}) => {
    const reply = await consumer.callTool({ name, arguments: args })
    const data = JSON.parse(reply.content[0].text)
    assert.ok(!reply.isError, JSON.stringify(data))
    return data
  }
  const manage = args => call('workbench_manage_server', { server_id: 'second', ...args })
  let rows = await call('workbench_servers')
  assert.deepEqual(rows.servers.map(row => row.id), ['default'])
  rows = await manage({ action: 'save', name: 'Public review', config: { mode: 'local', network_scope: 'public',
    backend_port: 8001, frontend_port: 5174, browser_url: 'https://review.example.test' } })
  assert.equal(rows.selected, 'default')
  assert.deepEqual(rows.servers.map(row => row.id), ['default', 'second'])
  assert.equal(calls.length, 0)
  const routedReference = { reference:'WB-0123456789____________', browser_origin:'https://review.example.test', workspace_id:reviewWorkspace }
  const readReference = args => consumer.callTool({ name:'workbench_read_reference', arguments:args })
  const missing = await readReference(routedReference)
  assert.equal(JSON.parse(missing.content[0].text).code, 'workbench_profile_not_connected')
  assert.equal(calls.length, 0)
  await manage({ action: 'select' })
  const pair = await call('workbench_setup', { action: 'connect' })
  assert.equal(pair.browser_url, 'http://127.0.0.1:5174')
  assert.equal(pair.alternate_browser_url, 'https://review.example.test')
  const result = await call('workbench_check_server', { server_id: 'second' })
  assert.equal(result.compute.workspace_id, reviewWorkspace)
  assert.equal(result.compute.address.web, 'https://review.example.test')
  assert.equal(result.browser.state, 'same_workspace')
  assert.equal(result.browser.observed_from, 'codex_host')
  assert.equal(result.browser.page_http_status, 200)
  const browserCalls = calls.filter(record => record.url.hostname === 'review.example.test')
  assert.equal(browserCalls.find(record => record.url.pathname === '/').request.method, 'HEAD')
  assert.ok(browserCalls.every(record => !record.request.headers?.Authorization))
  assert.equal((await loadJSON('credentials.json', home)).identity_id, 'first-id')
  assert.equal((await loadJSON('credentials.json', path.join(home, 'servers', 'second'))).identity_id, 'second-id')
  assert.deepEqual(await call('workbench_list_cases'), { workspace: reviewWorkspace })
  await call('workbench_manage_server', { action: 'select', server_id: 'default' })
  assert.deepEqual(await call('workbench_list_cases'), { workspace: 'workspace-first' })
  const found = await call('workbench_read_reference', routedReference)
  assert.equal(found.workspace_id, reviewWorkspace)
  assert.equal(found.server_id, 'second')
  assert.equal(found.received.action.reference, routedReference.reference)
  assert.equal(found.received.workspace_id, undefined)
  assert.equal((await call('workbench_get_action_catalog', { case_id:'fixture',workspace_id:reviewWorkspace,server_id:'second' })).workspace, reviewWorkspace)
  const route = { workspace_id: reviewWorkspace, server_id: 'second' }
  assert.equal((await call('workbench_list_cases', route)).workspace, reviewWorkspace)
  const preview = await call('workbench_edit_inputs', { ...route, case_id: 'fixture',
    expected_revision: 'a'.repeat(64), request_id: 'preview', files: { '0/U': 'test' } })
  assert.equal(preview.workspace, reviewWorkspace)
  assert.equal(preview.received.preview, true)
  assert.deepEqual(preview.received.action, { kind: 'edit_case_inputs', files: { '0/U': 'test' } })
  assert.equal(preview.received.workspace_id, undefined)
  assert.equal(preview.received.server_id, undefined)
  assert.equal((await call('workbench_list_cases')).workspace, 'workspace-first')
  const beforeMismatch = calls.length
  const incomplete = await consumer.callTool({ name: 'workbench_list_cases', arguments: { server_id: 'second' } })
  assert.equal(JSON.parse(incomplete.content[0].text).code, 'workspace_id_required')
  assert.equal(calls.length, beforeMismatch)
  const mismatch = await readReference({ ...routedReference, server_id:'default' })
  assert.equal(JSON.parse(mismatch.content[0].text).code, 'workbench_workspace_mismatch')
  assert.equal(calls.length, beforeMismatch)
  assert.equal((await call('workbench_servers')).selected, 'default')
  rows = await manage({ action: 'archive' })
  assert.deepEqual(rows.servers.map(row => row.id), ['default'])
})

test('Mac preview matches its loopback profile and a healthy API cannot mask a missing homepage', async t => {
  const {client} = await context(t, async value => {
    const url = new URL(value)
    assert.equal(url.origin, 'http://127.0.0.1:18120')
    return url.pathname === '/' ? response({},404) : response({protocol:2,workspace_id:'mac'})
  })
  const profiles = serverProfileRegistry(client)
  await profiles.save('mac','Mac Workbench',{mode:'local',backend_port:18121,frontend_port:18120})
  const list = await profiles.list()
  assert.equal(list.selected,'default')
  assert.equal(list.servers[0].browser_url,'http://127.0.0.1:18120')
  await assert.rejects(profiles.resolve({workspace_id:'mac',browser_origin:list.servers[0].browser_url}), /Mac Workbench/)
  await assert.rejects(profiles.resolve({workspace_id:'mac',browser_origin:'http://127.0.0.1:18122'}), /Register this local/)
  await assert.rejects(profiles.resolve({workspace_id:'mac',browser_origin:'http://localhost:18120'}), /Mac Workbench/)
  assert.equal((await profiles.check('mac')).browser.state,'homepage_unavailable')
})

test('interactive Plan routes to one explicit profile, returns an encoded URL and stages structured drafts',async t=>{
  const home=await mkdtemp(path.join(tmpdir(),'plan-profile-'))
  const workspace_id='11111111-2222-4333-8444-555555555555', server_id='default', case_id='test-plan', calls=[]
  const profile=Object.assign(new WorkspaceClient({ home }), {address:{web:'http://127.0.0.1:18088'},config:async()=>({mode:'local',frontend_port:18088}),
    authorize:async()=>({workspace_id}), raw:async (endpoint,body)=>{
      calls.push({endpoint,body})
      return endpoint==='execute'?{status:'pending'}:{case_id,case_path:'/cases/A # & B',plan:{revision:'c'.repeat(64)}}
    }})
  const server=createServer(profile), client=new Client({name:'plan',version:'1'})
  const [a,b]=InMemoryTransport.createLinkedPair()
  await server.connect(a);await client.connect(b)
  t.after(async()=>{await client.close();await server.close();await rm(home,{recursive:true,force:true})})
  const route={case_id,server_id,workspace_id}
  const bad=await client.callTool({name:'workbench_open_plan',arguments:{...route,server_id:'unknown'}})
  assert(bad.isError)
  assert.equal(calls.length,0)
  const opened=await client.callTool({name:'workbench_open_plan',arguments:route})
  const url=new URL(JSON.parse(opened.content[0].text).browser_url)
  assert.equal(url.origin,profile.address.web)
  assert.equal(url.searchParams.get('flow_plan'),'/cases/A # & B')
  for(const field of ['external_flow','design']){
    const proposal={plan_revision:'c'.repeat(64),summary:'Review',sections:{[field]:'{}'},
      ...(field==='design'?{draft_revision:'d'.repeat(64)}:{})}
    const ret=await client.callTool({name:'workbench_stage_plan_change',arguments:{...route,...proposal,
      expected_revision:'a'.repeat(64),request_id:field}})
    assert.equal(ret.isError,false)
    const call=calls.at(-1)
    assert.equal(call.endpoint,'execute')
    assert.deepEqual(call.body.action.proposal,proposal)
    assert.equal(call.body.confirm,false)
    assert(!('server_id' in call.body))
  }
})

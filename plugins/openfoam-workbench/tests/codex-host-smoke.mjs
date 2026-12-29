import assert from 'node:assert/strict'
import { spawn, spawnSync } from 'node:child_process'
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'

if (process.env.OFW_TEST_CODEX_HOST !== '1') throw new Error('Opt in with OFW_TEST_CODEX_HOST=1; this runs an isolated local Codex installation, not a model turn.')
const root = await mkdtemp(path.join(tmpdir(), 'ofw-codex-host-'))
const source = process.env.OFW_TEST_PLUGIN_DIR
  ? path.resolve(process.env.OFW_TEST_PLUGIN_DIR) : fileURLToPath(new URL('..', import.meta.url))
const version = JSON.parse(await readFile(path.join(source, 'plugin.json'), 'utf8')).version
const env = { ...process.env, CODEX_HOME: path.join(root, 'codex-home'), OFW_CLIENT_HOME: path.join(root, 'client') }
let server, lines, stderr = ''
try {
  const market = path.join(root, 'marketplace')
  const plugin = path.join(market, 'plugins/openfoam-workbench')
  await mkdir(plugin, { recursive: true })
  await mkdir(env.CODEX_HOME)
  await mkdir(path.join(market, '.agents/plugins'), { recursive: true })
  for (const name of ['.codex-plugin', 'plugin.json', 'mcp.json', 'skills', 'dist']) await cp(path.join(source, name), path.join(plugin, name), { recursive: true })
  await writeFile(path.join(market, '.agents/plugins/marketplace.json'), JSON.stringify({
    name: 'ofw-smoke', plugins: [{ name: 'openfoam-workbench', source: { source: 'local', path: './plugins/openfoam-workbench' },
      policy: { installation: 'AVAILABLE', authentication: 'ON_INSTALL' }, category: 'Productivity' }],
  }))
  for (const args of [['plugin', 'marketplace', 'add', market, '--json'], ['plugin', 'add', 'openfoam-workbench@ofw-smoke', '--json']]) {
    const result = spawnSync('codex', args, { env, cwd: root, encoding: 'utf8', timeout: 30_000 })
    assert.equal(result.status, 0, result.stderr || result.error?.message)
  }
  server = spawn('codex', ['app-server', '--stdio'], { env, cwd: root, stdio: ['pipe', 'pipe', 'pipe'] })
  server.stderr.on('data', data => { stderr = (stderr + data).slice(-16_000) })
  lines = createInterface({ input: server.stdout })
  const pending = new Map()
  lines.on('line', line => {
    const message = JSON.parse(line)
    pending.get(message.id)?.(message)
  })
  function rpc(id, method, params) {
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error(`${method} timed out: ${stderr}`)), 35_000)
      pending.set(id, message => { clearTimeout(timer); pending.delete(id); resolve(message) })
      server.stdin.write(JSON.stringify({ id, method, params }) + '\n')
    })
  }
  const init = await rpc(1, 'initialize', { clientInfo: { name: 'ofw-plugin-smoke', version } })
  assert.ok(init.result, JSON.stringify(init))
  server.stdin.write(JSON.stringify({ method: 'initialized', params: {} }) + '\n')
  const status = await rpc(2, 'mcpServerStatus/list', {})
  const bridge = status.result?.data.find(item => item.name === 'workbench')
  assert.ok(bridge, JSON.stringify(status))
  assert.equal(bridge.toolsError, null, `${bridge.toolsError}\n${stderr}`)
  assert.equal(Object.keys(bridge.tools).length, 37)
  for (const name of ['workbench_begin_interaction', 'workbench_present_case', 'workbench_ui_status',
    'workbench_get_geometry_context', 'workbench_read_geometry_annotation', 'workbench_geometry_draft']) assert.ok(bridge.tools[name])
  console.log(JSON.stringify({ host: init.result.userAgent, plugin: bridge.pluginId, version, tools: Object.keys(bridge.tools), isolated: true }))
} finally {
  lines?.close()
  if (server && server.exitCode === null) {
    const exited = new Promise(resolve => server.once('exit', resolve))
    const timer = setTimeout(() => server.kill('SIGKILL'), 5000)
    server.kill()
    await exited
    clearTimeout(timer)
  }
  await rm(root, { recursive: true, force: true })
}

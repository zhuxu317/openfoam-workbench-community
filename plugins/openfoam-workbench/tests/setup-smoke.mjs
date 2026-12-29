import assert from 'node:assert/strict'
import { mkdtemp, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import net from 'node:net'
import http from 'node:http'
import { fileURLToPath } from 'node:url'
import { deployHost } from '../scripts/setup.mjs'

if (process.env.OFW_TEST_INSTALL !== '1') throw Error('Opt in; installs dependencies ONLY in a new temporary venv/directory.')
const root = await mkdtemp(path.join(tmpdir(), 'ofw-install-')), install = path.join(root, 'workbench')
const directory = fileURLToPath(new URL('../dist', import.meta.url))
async function port() { const s = net.createServer(); await new Promise(r => s.listen(0, '127.0.0.1', r)); const p = s.address().port; await new Promise(r => s.close(r)); return p }
const config = { mode: 'local', install_path: install, backend_port: await port(), frontend_port: await port() }
let result
try {
  const inspect = await deployHost({ ...config, action: 'inspect' }, {}, directory)
  assert.equal(inspect.installed, false)
  assert.equal((await deployHost({ ...config, action: 'install' }, {}, directory)).state, 'confirmation_required')
  result = await deployHost({ ...config, action: 'install', confirm: true }, {}, directory)
  assert.equal(result.state, 'installed', JSON.stringify(result))
  assert.equal((await deployHost({ ...config, action: 'install', confirm: true }, {}, directory)).state, 'reused')
  result = await deployHost({ ...config, action: 'start', confirm: true }, {}, directory)
  assert.equal(result.state, 'services_ready', JSON.stringify(result))
  const serviceRecord = name => readFile(path.join(install, '.prepfoam-plugin-services', name + '.json'), 'utf8')
  const before = [await serviceRecord('backend'), await serviceRecord('frontend')]
  const repeated = await deployHost({ ...config, action: 'start', confirm: true }, {}, directory)
  assert.equal(repeated.state, 'reused')
  assert.deepEqual([await serviceRecord('backend'), await serviceRecord('frontend')], before)
  assert.equal(result.server.protocol, 2)
  assert.equal(result.server.compute.some(p => p.installed), false)
  const web = await fetch(`http://127.0.0.1:${config.frontend_port}/api/codex-bridge/info`)
  assert.equal((await web.json()).protocol, 2)
  const occupant = http.createServer((req, res) => res.end('unrelated server'))
  await new Promise(resolve => occupant.listen(0, '127.0.0.1', resolve))
  try {
    const occupied = await deployHost({ ...config, action: 'start', confirm: true, frontend_port: occupant.address().port }, {}, directory)
    assert.equal(occupied.state, 'port_in_use')
    assert.equal(await (await fetch(`http://127.0.0.1:${occupant.address().port}`)).text(), 'unrelated server')
  } finally { await new Promise(resolve => occupant.close(resolve)) }
  console.log(JSON.stringify({ install: 'fresh isolated venv + npm ci', services: result.state, repeated_install_and_start: repeated.state, custom_port_proxy: true, compute_not_fabricated: true, occupied_port_preserved: true }))
} catch (e) {
  for (const log of ['setup.log', '.prepfoam-plugin-services/backend.log', '.prepfoam-plugin-services/frontend.log']) {
    try { console.error(log, (await readFile(path.join(install, log), 'utf8')).slice(-5000)) } catch {}
  }
  throw e
} finally {
  for (const name of ['backend', 'frontend']) {
    try {
      const own = JSON.parse(await readFile(path.join(install, '.prepfoam-plugin-services', name + '.json'), 'utf8'))
      process.kill(-own.pid, 'SIGTERM')
    } catch {}
  }
  await new Promise(r => setTimeout(r, 600))
  await rm(root, { recursive: true, force: true })
}

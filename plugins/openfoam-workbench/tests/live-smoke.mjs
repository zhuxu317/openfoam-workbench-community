import assert from 'node:assert/strict'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js'
import { createServer } from '../../../frontend/node_modules/vite/dist/node/index.js'
import vue from '../../../frontend/node_modules/@vitejs/plugin-vue/dist/index.mjs'
import { chromium } from '../../../frontend/node_modules/playwright-core/index.mjs'

if (process.env.OFW_ISOLATED_TEST !== '1') throw Error('Requires an isolated backend with empty temporary Cases and DBs; never use production.')
const base = process.env.OFW_BACKEND_URL
const home = await mkdtemp(path.join(tmpdir(), 'ofw-v2-client-'))
const frontend = fileURLToPath(new URL('../../../frontend', import.meta.url))
const client = new Client({ name: 'v2-acceptance', version: '0.2.0' })
let browser, vite, page
const call = async (name, args = {}) => {
  const r = await client.callTool({ name, arguments: args }, undefined, { timeout: 60000 })
  assert.ok(!r.isError, JSON.stringify(r)); return JSON.parse(r.content[0].text)
}
try {
  vite = await createServer({ configFile: false, root: frontend, cacheDir: path.join(home, 'vite'), server: {
    host: '127.0.0.1', port: 0, watch: null, proxy: { '/api': { target: base, rewrite: p => p.replace(/^\/api/, '') } },
  }, plugins: [vue(), { name: 'acceptance', resolveId: id => id === 'virtual:acceptance' ? '\0virtual:acceptance' : null,
    configureServer(s) { s.middlewares.use('/__acceptance', (req, res) => { res.setHeader('Content-Type', 'text/html'); res.end('<div id="app"></div><script type="module" src="/@id/virtual:acceptance"></script>') }) },
    load(id) { if (id === '\0virtual:acceptance') return `import {createApp,h,reactive} from 'vue'; import Panel from '/src/components/CodexConnection.vue'; const w=reactive({geometry:null,controls:{},dirty:false}); window.testState=w; createApp({render:()=>h('div',[h(Panel,{workflow:w,dirty:w.dirty,capture:async()=>({view:{mode:'mesh'}}),onSavedState:s=>w.controls=s.controls,onReload:()=>{w.dirty=false}}),h('output',{id:'end-time'},String(w.controls.end_time||''))])}).mount('#app')` },
  }] })
  await vite.listen()
  const webPort = vite.httpServer.address().port
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome', args: ['--no-sandbox', '--disable-dev-shm-usage'] }); page = await browser.newPage()
  await page.goto(`http://127.0.0.1:${webPort}/__acceptance`)
  await client.connect(new StdioClientTransport({ command: process.execPath, args: [fileURLToPath(new URL('../dist/server.cjs', import.meta.url))], env: { ...process.env, OFW_CLIENT_HOME: home }, stderr: 'pipe' }))
  assert.equal((await call('workbench_status')).state, 'setup_required')
  const transport = process.env.OFW_SSH_CONFIG ? { mode: 'ssh', host: 'acceptance', port: Number(process.env.OFW_SSH_PORT), ssh_config: process.env.OFW_SSH_CONFIG } : { mode: 'local' }
  const setup = await call('workbench_setup', { action: 'connect', ...transport, backend_port: Number(new URL(base).port), frontend_port: webPort })
  assert.equal(setup.state, 'authorization_pending')
  await page.getByRole('button', { name: /Connections/ }).click()
  await page.getByText(setup.code, { exact: true }).waitFor()
  await page.getByRole('button', { name: 'Authorize workspace' }).click()
  await page.getByRole('button', { name: 'Close connections' }).click()
  assert.equal((await call('workbench_status')).state, 'connected')
  assert.equal((await call('workbench_list_cases')).cases.length, 0)
  const created = await call('workbench_create_case', { name: 'plugin_acceptance', request_id: 'create', preset: 'mesh-smoke' })
  let state = await call('workbench_open_case', { case_id: created.case_id })
  await page.evaluate(p => { window.testState.geometry = { case_path: p } }, created.path)
  await page.waitForFunction(() => document.querySelector('#end-time').textContent === '1')
  const action = { case_id: created.case_id, expected_revision: state.revision, request_id: 'change', action: { kind: 'set_controldict', field: 'end_time', value: 3 } }
  assert.equal((await call('workbench_execute', { ...action, preview: true })).status, 'not_executed')
  const applied = await call('workbench_execute', action)
  assert.equal(applied.status, 'applied', JSON.stringify(applied))
  assert.equal((await call('workbench_execute', action)).operation_id, applied.operation_id)
  await page.waitForFunction(() => document.querySelector('#end-time').textContent === '3')
  state = await call('workbench_open_case', { case_id: created.case_id })
  const mesh = { case_id: created.case_id, expected_revision: state.revision, request_id: 'mesh', action: { kind: 'generate_blockmesh' }, confirm: true }
  const submitted = await call('workbench_execute', mesh)
  assert.equal(submitted.status, 'running', JSON.stringify(submitted))
  await call('workbench_disconnect')
  assert.equal((await call('workbench_status')).state, 'connected')
  assert.equal((await call('workbench_execute', mesh)).job_id, submitted.job_id)
  let job
  for (let i = 0; i < 130; i++) {
    job = await call('workbench_job', { job_id: submitted.job_id })
    if (job.status !== 'running') break
    await new Promise(resolve => setTimeout(resolve, 1000))
  }
  assert.equal(job.status, 'done', JSON.stringify(job))
  const final = await call('workbench_open_case', { case_id: created.case_id })
  assert.equal(final.has_mesh, true)
  const cancelled = await call('workbench_execute', { ...mesh, expected_revision: final.revision, request_id: 'cancel-check' })
  const cancellation = await call('workbench_cancel_job', { job_id: cancelled.job_id })
  assert.ok(['cancellation_requested', 'done'].includes(cancellation.status), JSON.stringify(cancellation))
  let cancellationResult
  for (let i = 0; i < 20; i++) {
    const r = await client.callTool({ name: 'workbench_job', arguments: { job_id: cancelled.job_id } })
    cancellationResult = JSON.parse(r.content[0].text)
    if (cancellationResult.status !== 'running') break
    await new Promise(resolve => setTimeout(resolve, 100))
  }
  assert.ok(['failed', 'done'].includes(cancellationResult.status), JSON.stringify(cancellationResult))
  assert.equal((await call('workbench_get_harness', { case_id: created.case_id })).scope, 'saved-case-only')
  await page.getByRole('button', { name: /Connections/ }).click()
  await page.getByText('completed', { exact: true }).waitFor()
  await page.screenshot({ path: process.env.OFW_SCREENSHOT || path.join(tmpdir(), 'ofw-v2-acceptance.png') })
  await call('workbench_disconnect', { revoke: true })
  assert.equal((await call('workbench_status')).state, 'authorization_revoked')
  console.log(JSON.stringify({ path: `Linux ${transport.mode} MCP + real browser authorization/state + detached real blockMesh`, controls: final.controls,
    task: { status: job.status, commands: job.result.manifest.commands, check_mesh: job.result.manifest.check_mesh },
    cancellation: { request: cancellation.status, result: cancellationResult.status, cancel_requested: cancellationResult.cancel_requested },
    original_case_count: 0, revocation: true, browser_state: 'end_time=3', mac_validated: false }, null, 2))
} finally {
  await client.close(); await browser?.close(); await vite?.close(); await rm(home, { recursive: true, force: true })
}

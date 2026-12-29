import assert from 'node:assert/strict'
import { mkdtemp, readFile, writeFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js'
import { createServer } from '../../../frontend/node_modules/vite/dist/node/index.js'
import vue from '../../../frontend/node_modules/@vitejs/plugin-vue/dist/index.mjs'
import { chromium } from '../../../frontend/node_modules/playwright-core/index.mjs'

if (process.env.OFW_ISOLATED_TEST !== '1') throw Error('Requires empty temporary workspace and isolated backend.')
const base = process.env.OFW_BACKEND_URL
const configuration = JSON.parse(await readFile(process.env.OFW_CONFIGURATION, 'utf8'))
const home = await mkdtemp(path.join(tmpdir(), 'ofw-preparation-client-'))
const artifacts = await mkdtemp(path.join(tmpdir(), 'ofw-preparation-live-'))
const frontend = fileURLToPath(new URL('../../../frontend', import.meta.url))
const client = new Client({ name: 'native-preparation-acceptance', version: '1' })
let vite, browser, page
const call = async (name, args = {}) => {
  const response = await client.callTool({ name, arguments: args }, undefined, { timeout: 90000 })
  assert.equal(response.isError || false, false, JSON.stringify(response))
  return JSON.parse(response.content[0].text)
}
try {
  vite = await createServer({ configFile: false, root: frontend, cacheDir: path.join(home, 'vite'),
    server: { host: '127.0.0.1', port: 0, watch: null, proxy: { '/api': { target: base, rewrite: p => p.replace(/^\/api/, '') } } },
    plugins: [vue(), {
      name: 'native-acceptance', resolveId: id => id === 'virtual:native' ? '\0virtual:native' : null,
      configureServer(s) { s.middlewares.use('/__native', (_req, res) => { res.setHeader('Content-Type', 'text/html'); res.end('<div id="app"></div><script type="module" src="/@id/virtual:native"></script>') }) },
      load(id) { if (id === '\0virtual:native') return `import {createApp,h,reactive} from 'vue';
        import Connection from '/src/components/CodexConnection.vue'; import Configuration from '/src/components/CaseConfiguration.vue';
        import '/src/style.css'; const state=reactive({saved:null}); window.nativeState=state;
        createApp({render:()=>h('main',{style:'padding:20px'},[
          h(Connection,{workflow:{},dirty:false}),
          h(Configuration,{saved:state.saved,dirty:false,onSaved:s=>state.saved=s})])}).mount('#app')` },
    }] })
  await vite.listen(); const port = vite.httpServer.address().port
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome', args: ['--no-sandbox', '--disable-dev-shm-usage'] })
  page = await browser.newPage({ viewport: { width: 1280, height: 960 } })
  const errors = []; page.on('pageerror', e => errors.push(e.message))
  const url = `http://127.0.0.1:${port}/__native`
  await page.goto(url)
  await client.connect(new StdioClientTransport({ command: process.execPath, args: [fileURLToPath(new URL('../dist/server.cjs', import.meta.url))],
    env: { ...process.env, OFW_CLIENT_HOME: home }, stderr: 'pipe' }))
  assert.equal((await call('workbench_status')).state, 'setup_required')
  const setup = await call('workbench_setup', { action: 'connect', mode: 'local', backend_port: Number(new URL(base).port), frontend_port: port })
  await page.getByRole('button', { name: /Connections/ }).click()
  await page.getByText(setup.code, { exact: true }).waitFor()
  await page.getByRole('button', { name: 'Authorize workspace' }).click()
  await page.getByRole('button', { name: 'Close connections' }).click()
  assert.equal((await call('workbench_status')).state, 'connected')
  assert.equal((await call('workbench_list_cases')).cases.length, 0)
  const created = await call('workbench_create_case', { name: 'native_flow_acceptance', preset: 'blank', request_id: 'create-native', headless: true })
  const saving = { case_id: created.case_id, expected_revision: created.revision, configuration, headless: true }
  const geometric = await call('workbench_save_configuration', { ...saving, request_id: 'draft-preview', preview: true })
  const saved = await call('workbench_save_configuration', { ...saving, request_id: 'draft-save', preview: false, preview_id: geometric.preview_id })
  const assessment = await call('workbench_assess_preparation', { case_id: created.case_id })
  assert.equal(assessment.can_generate, true, JSON.stringify(assessment.findings))
  const state = await call('workbench_open_case', { case_id: created.case_id })
  await page.evaluate(data => { window.nativeState.saved = data }, state)
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await page.getByText('Native preparation', { exact: true }).click()
  await page.getByRole('button', { name: 'Assess saved inputs' }).click()
  await page.getByText(`${configuration.solver_profile} · Ready for file preview`, { exact: true }).waitFor()
  if (assessment.references.length) {
    await page.getByText(`Reference evidence · ${assessment.reference_status}`, { exact: true }).click()
    await page.getByTestId('preparation-references').getByText(assessment.references[0].relative_path, { exact: false }).waitFor()
  }
  await page.screenshot({ path: path.join(artifacts, 'before-native.png'), fullPage: true })
  await page.getByRole('button', { name: 'Close engineering draft' }).click()
  const args = { case_id: created.case_id, expected_revision: saved.revision, headless: true }
  const preview = await call('workbench_prepare_case', { ...args, request_id: 'native-preview', preview: true })
  assert.equal(preview.preparation.validation.status, 'passed')
  const request = { ...args, request_id: 'native-apply', preview: false, preview_id: preview.preview_id }
  const applied = await call('workbench_prepare_case', request)
  assert.equal(applied.status, 'applied')
  assert.equal((await call('workbench_prepare_case', request)).operation_id, applied.operation_id)
  const readback = await call('workbench_get_configuration', { case_id: created.case_id })
  assert.equal(readback.stage, 'native_generated')
  const check = await call('workbench_check_case', { case_id: created.case_id })
  assert.equal(check.preparation_stage, 'native_generated')
  assert.equal(check.overall.qualified_to_run, false)
  const final = await call('workbench_open_case', { case_id: created.case_id })
  assert.equal(final.revision, readback.revision)
  assert.equal(final.has_mesh, false)
  await page.reload()
  await page.evaluate(data => { window.nativeState.saved = data }, final)
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await page.getByTestId('preparation-status').filter({ hasText: 'Native inputs generated' }).waitFor()
  await page.getByText('Versioned configuration JSON', { exact: true }).click()
  const displayed = JSON.parse(await page.getByRole('textbox', { name: 'Configuration JSON' }).inputValue())
  assert.deepEqual(displayed, readback.configuration)
  await page.screenshot({ path: path.join(artifacts, 'after-native.png'), fullPage: true })
  await page.setViewportSize({ width: 820, height: 900 })
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  await page.screenshot({ path: path.join(artifacts, 'after-native-820.png'), fullPage: true })
  assert.deepEqual(errors, [])
  await writeFile(path.join(artifacts, 'verification.json'), JSON.stringify({ scope: 'real Linux MCP + backend + production configuration component; not Mac/full-app display acceptance',
    case_id: created.case_id, source_revision: saved.revision, saved_revision: applied.revision, readback_revision: readback.revision,
    operation_id: applied.operation_id, assessment, readback, check, no_mesh_or_solver: true, errors }, null, 2))
  await call('workbench_disconnect', { revoke: true })
  console.log(JSON.stringify({ status: 'passed', artifacts, case_id: created.case_id, saved_revision: applied.revision, operation_id: applied.operation_id }))
} finally {
  await client.close(); await browser?.close(); await vite?.close(); await rm(home, { recursive: true, force: true })
}

import assert from 'node:assert/strict'
import { mkdtemp, readFile, writeFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js'
import { chromium } from '../../../frontend/node_modules/playwright-core/index.mjs'

if (process.env.OFW_ISOLATED_TEST !== '1') throw Error('Explicit isolated development acceptance only.')
const backend = new URL(process.env.OFW_BACKEND_URL), ui = new URL(process.env.OFW_UI_URL)
const configuration = JSON.parse(await readFile(process.env.OFW_CONFIGURATION, 'utf8'))
const home = await mkdtemp(path.join(tmpdir(), 'ofw-config-client-'))
const artifacts = await mkdtemp(path.join(tmpdir(), 'ofw-config-evidence-'))
const client = new Client({ name: 'configuration-acceptance', version: '0.4.0' })
const call = async (name, args = {}) => {
  const response = await client.callTool({ name, arguments: args }, undefined, { timeout: 60000 })
  assert.equal(response.isError || false, false, JSON.stringify(response))
  return JSON.parse(response.content[0].text)
}
let browser, page, authorized = false, created
try {
  browser = await chromium.launch({ headless: true, executablePath: '/usr/bin/google-chrome', args: ['--no-sandbox', '--disable-dev-shm-usage'] })
  const context = await browser.newContext({ viewport: { width: 1500, height: 1000 } })
  context.setDefaultTimeout(30000)
  page = await context.newPage()
  const errors = [], forbidden = [], serverErrors = [], reloads = []
  const track = async page => {
    page.on('pageerror', e => errors.push(e.message))
    page.on('response', r => { if (r.status() >= 500 && r.url().includes('/api/')) serverErrors.push([r.url(),r.status()]) })
    page.on('request', r => { if (r.url().endsWith('/api/case/load')) reloads.push(r.url()) })
    await page.route(/\/api\/(copilot\/(check|plan|continue)|solver\/(run|prepare)|blockmesh\/generate|openscad\/mesh)/, route => {
      forbidden.push(route.request().url()); return route.abort()
    })
  }
  await track(page); await page.goto(ui.href)
  await page.screenshot({ path: path.join(artifacts, 'before.png') })
  await client.connect(new StdioClientTransport({ command: process.execPath,
    args: [fileURLToPath(new URL('../dist/server.cjs', import.meta.url))], env: { ...process.env, OFW_CLIENT_HOME: home }, stderr: 'pipe' }))
  assert.equal((await call('workbench_status')).state, 'setup_required')
  const setup = await call('workbench_setup', { action: 'connect', mode: 'local', backend_port: Number(backend.port), frontend_port: Number(ui.port) })
  await page.getByRole('button', { name: 'Connections', exact: true }).click()
  await page.getByText(setup.code, { exact: true }).waitFor()
  await page.getByRole('button', { name: 'Authorize workspace' }).click()
  await page.getByRole('button', { name: 'Close connections' }).click()
  assert.equal((await call('workbench_status')).state, 'connected'); authorized = true
  created = await call('workbench_create_case', { name: `ren2017_2x6x3_draft_${Date.now()}`, preset: 'blank', request_id: 'create-ren' })
  assert.equal(created.status, 'applied')
  assert.equal((await call('workbench_request_status', { request_id: 'create-ren' })).case_id, created.case_id)
  const args = { case_id: created.case_id, expected_revision: created.revision, configuration, request_id: 'preview-ren', preview: true }
  const preview = await call('workbench_save_configuration', args)
  assert.equal(preview.geometry.status, 'validated_preview')
  const applied = await call('workbench_save_configuration', { ...args, preview: false, request_id: 'apply-ren', preview_id: preview.preview_id })
  assert.equal(applied.status, 'applied')
  const load = async () => {
    await page.getByRole('button', { name: 'Load Case', exact: true }).click()
    await page.getByRole('row').filter({ hasText: created.name }).getByRole('button', { name: 'Load', exact: true }).click()
    await page.waitForFunction(name => document.querySelector('.case-name')?.textContent.includes(name), created.name, { timeout: 60000 })
    await page.waitForTimeout(6000)
  }
  await load()
  console.log('loaded geometry')
  const canvas = page.locator('canvas').first(); await canvas.waitFor()
  assert.ok((await canvas.boundingBox()).width > 300)
  await page.screenshot({ path: path.join(artifacts, 'geometry-desktop.png') })
  await canvas.screenshot({ path: path.join(artifacts, 'geometry-canvas.png') })
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await page.getByText('materials: 2', { exact: true }).waitFor()
  await page.getByText('sprinklers: 9', { exact: true }).waitFor()
  assert.equal(await page.locator('[data-component-id="sprinkler_1"]').getByText('112 (m s)^0.5', { exact: true }).count(), 1)
  await page.screenshot({ path: path.join(artifacts, 'configuration-desktop.png') })
  await page.getByRole('button', { name: 'Close engineering draft' }).click()
  const state = await call('workbench_open_case', { case_id: created.case_id })
  const change = structuredClone(state.configuration.configuration)
  change.monitors.push({ name:'review_probe', parameters:{ position:{value:null,unit:'m',status:'unknown'} } })
  const changed = await call('workbench_save_configuration', { case_id: created.case_id, expected_revision: state.revision,
    request_id:'change-monitor', configuration:change, preview:false })
  assert.equal(changed.status,'applied')
  const previousLoads = reloads.length
  await page.waitForTimeout(7000)
  assert.ok(reloads.length > previousLoads, 'Saved configuration must refresh the browser workflow, not just a modal read')
  console.log('browser synchronized after MCP save')
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await page.getByText('monitors: 2', { exact: true }).waitFor()
  await page.getByText('Versioned configuration JSON', { exact: true }).click()
  const editable = JSON.parse(await page.getByRole('textbox', { name: 'Configuration JSON' }).inputValue())
  editable.notes.push('Browser reviewed the parameter evidence; physics remains a draft.')
  const editor = page.getByRole('textbox', { name: 'Configuration JSON' })
  await editor.click()
  await editor.press('ControlOrMeta+A')
  await page.keyboard.insertText(JSON.stringify(editable, null, 2))
  assert.deepEqual(JSON.parse(await editor.inputValue()), editable)
  console.log('editing saved configuration in browser')
  await page.getByRole('button', { name: 'Preview changes', exact: true }).click()
  await page.getByRole('button', { name: 'Save configuration', exact: true }).waitFor({state:'visible'})
  await page.waitForFunction(() => ![...document.querySelectorAll('button')].find(b=>b.textContent.includes('Save configuration'))?.disabled)
  await page.getByRole('button', { name: 'Save configuration', exact: true }).click()
  await page.waitForTimeout(3000)
  assert.ok((await call('workbench_get_configuration',{case_id:created.case_id})).configuration.notes.includes(editable.notes.at(-1)))
  await page.getByRole('button', { name: 'Close engineering draft' }).click()
  await page.close(); page = await context.newPage(); await track(page); await page.goto(ui.href)
  await load()
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await page.getByText('monitors: 2', { exact: true }).waitFor()
  await page.setViewportSize({ width: 860, height: 900 })
  await page.screenshot({ path: path.join(artifacts, 'configuration-reopened-860.png') })
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  const readback = await call('workbench_get_configuration', { case_id:created.case_id })
  assert.equal(readback.configuration.monitors.length,2)
  const report = await call('workbench_check_case', { case_id:created.case_id })
  assert.equal(report.preparation_stage,'configuration_draft')
  assert.notEqual(report.overall.status,'static_checks_clear')
  assert.equal(forbidden.length,0); assert.deepEqual(errors,[]); assert.deepEqual(serverErrors,[])
  await writeFile(path.join(artifacts,'report.json'),JSON.stringify({case_id:created.case_id,case_path:created.path,
    state:readback,report,geometry:preview.geometry.validation,errors,forbidden},null,2))
  console.log(JSON.stringify({status:'passed',case_id:created.case_id,case_path:created.path,artifacts}))
} catch(e) {
  await page?.screenshot({path:path.join(artifacts,'failure.png')}).catch(()=>{})
  console.error(JSON.stringify({status:'failed',case_path:created?.path,artifacts,error:e.message.slice(0,500)})); throw e
} finally {
  if (authorized) await call('workbench_disconnect', { revoke:true }).catch(()=>{})
  await client.close(); await browser?.close(); await rm(home,{recursive:true,force:true})
}

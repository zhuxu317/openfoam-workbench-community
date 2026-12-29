import assert from 'node:assert/strict'
import { mkdtemp, readFile, readdir, stat, writeFile, rm } from 'node:fs/promises'
import { createHash } from 'node:crypto'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js'
import { chromium } from '../../../frontend/node_modules/playwright-core/index.mjs'

if (process.env.OFW_ISOLATED_TEST !== '1' || !process.env.OFW_BACKEND_URL || !process.env.OFW_UI_URL) {
  throw Error('Use only an isolated development backend/frontend, with OFW_ISOLATED_TEST=1 and explicit URLs.')
}
const backend = new URL(process.env.OFW_BACKEND_URL), ui = new URL(process.env.OFW_UI_URL)
const artifacts = await mkdtemp(path.join(tmpdir(), 'ofw-daily-live-'))
const home = await mkdtemp(path.join(tmpdir(), 'ofw-daily-client-'))
const client = new Client({ name: 'daily-workflow-acceptance', version: '0.3.0' })
const call = async (name, args = {}) => {
  const response = await client.callTool({ name, arguments: args }, undefined, { timeout: 60000 })
  assert.equal(response.isError || false, false, JSON.stringify(response))
  return JSON.parse(response.content[0].text)
}
async function snapshot(root, directory = root) {
  const result = {}
  for (const entry of await readdir(directory, { withFileTypes: true })) {
    const name = path.join(directory, entry.name)
    if (entry.isDirectory()) Object.assign(result, await snapshot(root, name))
    else if (entry.isFile()) result[path.relative(root, name)] = {
      hash: createHash('sha256').update(await readFile(name)).digest('hex'), mtime: (await stat(name)).mtimeMs,
    }
    else throw Error('Unexpected link in isolated test Case')
  }
  return result
}
let browser, page, authorized = false
try {
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome', args: ['--no-sandbox', '--disable-dev-shm-usage'] })
  const context = await browser.newContext({ viewport: { width: 1440, height: 960 } })
  page = await context.newPage()
  const errors = [], prohibited = []
  page.on('pageerror', e => errors.push(e.message))
  await page.route('**/api/geometry/templates', r => r.fulfill({ json: [] }))
  await page.route(/\/api\/(copilot\/(check|plan|continue)|solver\/(run|prepare)|blockmesh\/generate)/, r => { prohibited.push(r.request().url()); return r.abort() })
  await page.goto(ui.href)
  await page.getByRole('button', { name: 'Case identity', exact: true }).waitFor()
  assert.match(await page.getByRole('button', { name: 'Case identity', exact: true }).innerText(), /No Case selected/)
  await page.screenshot({ path: path.join(artifacts, 'home-desktop.png') })
  await client.connect(new StdioClientTransport({ command: process.execPath, args: [fileURLToPath(new URL('../dist/server.cjs', import.meta.url))], env: { ...process.env, OFW_CLIENT_HOME: home }, stderr: 'pipe' }))
  assert.equal((await call('workbench_status')).state, 'setup_required')
  const wizard = await call('workbench_setup_wizard', { interactive: false })
  assert.ok(wizard.questions?.properties?.compute_target, JSON.stringify(wizard))
  const setup = await call('workbench_setup', { action: 'connect', mode: 'local', backend_port: Number(backend.port), frontend_port: Number(ui.port) })
  assert.equal(setup.state, 'authorization_pending')
  await page.getByRole('button', { name: 'Connections', exact: true }).click()
  await page.getByText(setup.code, { exact: true }).waitFor()
  await page.getByRole('button', { name: 'Authorize workspace' }).click()
  await page.getByRole('button', { name: 'Close connections' }).click()
  assert.equal((await call('workbench_status')).state, 'connected'); authorized = true
  const created = await call('workbench_create_case', { name: `daily_inspection_${Date.now()}`, request_id: 'create', preset: 'mesh-smoke', headless: true })
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  await page.getByRole('row').filter({ hasText: path.basename(created.path) }).getByRole('button', { name: 'Load', exact: true }).click()
  await page.waitForFunction(name => document.querySelector('.case-name')?.textContent.includes(name), path.basename(created.path), { timeout: 60000 })
  await page.waitForTimeout(5000)
  const before = await snapshot(created.path)
  const state = await call('workbench_open_case', { case_id: created.case_id })
  const report = await call('workbench_check_case', { case_id: created.case_id })
  assert.equal(report.case_id, created.case_id)
  assert.equal(report.input_revision, state.revision)
  assert.equal(report.scope, 'read-only-static-saved-case')
  assert.equal(report.overall.status, 'needs_preparation')
  assert.equal(report.overall.qualified_to_run, false)
  await page.waitForFunction(() => document.querySelector('.status-line')?.textContent.includes('current'), null, { timeout: 15000 })
  await page.getByRole('button', { name: 'View latest Case inspection', exact: true }).click()
  await page.getByRole('dialog', { name: 'Case inspection', exact: true }).waitFor()
  await page.getByText('fvsolution-solvers-empty', { exact: true }).waitFor()
  assert.ok((await page.getByRole('dialog', { name: 'Case inspection', exact: true }).innerText()).includes('needs_preparation'))
  await page.getByText('Scope, revision and evidence limits', { exact: true }).click()
  assert.ok((await page.getByRole('dialog', { name: 'Case inspection', exact: true }).innerText()).includes(report.input_revision))
  await page.screenshot({ path: path.join(artifacts, 'shared-static-inspection.png') })
  await page.getByRole('button', { name: 'Close inspection' }).click()
  await page.getByRole('button', { name: 'Case identity', exact: true }).click()
  await page.getByText('View unavailable (optional)', { exact: true }).waitFor()
  await page.getByRole('button', { name: 'Close identity' }).click()
  for (const width of [1440, 960, 680, 390]) {
    await page.setViewportSize({ width, height: 960 })
    await page.waitForTimeout(400)
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    for (const selector of ['.case-name', '.check-trigger', '.connection-trigger', '[aria-label="Load Case"]']) {
      const bounds = await page.locator(selector).boundingBox()
      assert.ok(bounds && bounds.x >= 0 && bounds.x + bounds.width <= width + 1, selector)
    }
    await page.screenshot({ path: path.join(artifacts, `case-${width}.png`) })
  }
  await page.setViewportSize({ width: 1440, height: 960 })
  if (await page.getByTestId('simulation-sidebar-toggle').isVisible()) await page.getByTestId('simulation-sidebar-toggle').click()
  if (await page.getByTitle('Open AI Co-Pilot', { exact: true }).isVisible()) await page.getByTitle('Open AI Co-Pilot', { exact: true }).click()
  await page.getByTestId('simulation-tree-splitter').dblclick()
  await page.getByTestId('simulation-sidebar-toggle').click()
  await page.getByTestId('simulation-tree-splitter').waitFor()
  await page.getByTestId('copilot-splitter').dblclick()
  await page.getByTitle('Open AI Co-Pilot', { exact: true }).click()
  await page.getByTestId('copilot-splitter').waitFor()
  await page.getByRole('button', { name: 'Check Case', exact: true }).click()
  await page.getByText('fvsolution-solvers-empty', { exact: true }).waitFor()
  await page.waitForTimeout(3500)
  assert.deepEqual(await snapshot(created.path), before, 'Read-only check/polling changed saved Case')
  assert.equal((await call('workbench_open_case', { case_id: created.case_id })).revision, state.revision)
  assert.deepEqual(prohibited, [])
  assert.deepEqual(errors, [])
  await writeFile(path.join(artifacts, 'report.json'), JSON.stringify(report, null, 2))
  await writeFile(path.join(artifacts, 'acceptance.json'), JSON.stringify({ case_id: created.case_id,
    state: 'passed', assertions: ['unconfigured setup', 'browser authorization', 'explicit Case selection', 'MCP static check',
      'same report in full UI', 'no implicit view', 'responsive identity', 'sidebar recovery', 'no Case writes or AI/CFD'],
    os: 'Linux', mac_validated: false, report_revision: report.input_revision, case_path: created.path }, null, 2))
  console.log(`Full-page + real MCP acceptance: ${artifacts}`)
} finally {
  await page?.screenshot({ path: path.join(artifacts, 'last-state.png') }).catch(() => {})
  if (authorized) await call('workbench_disconnect', { revoke: true }).catch(() => {})
  await client.close(); await browser?.close(); await rm(home, { recursive: true, force: true })
  console.log(`Evidence directory: ${artifacts}`)
}

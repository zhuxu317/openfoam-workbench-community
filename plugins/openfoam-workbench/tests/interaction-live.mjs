import assert from 'node:assert/strict'
import { mkdtemp, writeFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js'
import { chromium } from '../../../frontend/node_modules/playwright-core/index.mjs'

if (process.env.OFW_ISOLATED_TEST !== '1') throw Error('Explicit isolated development acceptance only.')
const backend = new URL(process.env.OFW_BACKEND_URL), ui = new URL(process.env.OFW_UI_URL)
const home = await mkdtemp(path.join(tmpdir(), 'ofw-interaction-client-'))
const artifacts = await mkdtemp(path.join(tmpdir(), 'ofw-interaction-evidence-'))
const client = new Client({ name: 'interaction-acceptance', version: '0.5.2' })
const call = async (name, args = {}) => {
  const response = await client.callTool({ name, arguments: args }, undefined, { timeout: 60000 })
  assert.equal(response.isError || false, false, JSON.stringify(response))
  return JSON.parse(response.content[0].text)
}
let browser, page, authorized = false, task, created
const errors = [], forbidden = [], results = []
try {
  browser = await chromium.launch({ headless: true, executablePath: process.env.OFW_CHROME || '/usr/bin/google-chrome', args: ['--no-sandbox', '--disable-dev-shm-usage'] })
  const context = await browser.newContext({ viewport: { width: 1500, height: 1000 } })
  context.on('page', tab => tab.on('pageerror', error => errors.push(error.message)))
  context.on('request', request => {
    if (/\/api\/(solver\/(run|prepare)|openscad\/mesh|blockmesh\/generate|codex-bridge\/views$)/.test(request.url())) forbidden.push(request.url())
  })
  page = await context.newPage()
  await page.goto(ui.href)
  await page.getByRole('button', { name: 'Connections', exact: true }).waitFor()
  await page.screenshot({ path: path.join(artifacts, 'home-before.png') })
  await client.connect(new StdioClientTransport({ command: process.execPath, args: [fileURLToPath(new URL('../dist/server.cjs', import.meta.url))], env: { ...process.env, OFW_CLIENT_HOME: home }, stderr: 'pipe' }))
  const setup = await call('workbench_setup', { action: 'connect', mode: 'local', backend_port: Number(backend.port), frontend_port: Number(ui.port) })
  await page.getByRole('button', { name: 'Connections', exact: true }).click()
  await page.locator('.connection-dialog section').filter({ hasText: setup.code }).getByRole('button', { name: 'Authorize workspace' }).click()
  await page.getByRole('button', { name: 'Close connections' }).click()
  assert.equal((await call('workbench_status')).state, 'connected'); authorized = true
  const tab = await page.evaluate(() => JSON.parse(sessionStorage.getItem('workbench:ui-page')))
  task = await call('workbench_begin_interaction', { request_id: 'task', label: 'Continuous display acceptance', ui_session_id: tab.ui_session_id })
  const state = (target = task) => call('workbench_ui_status', { client_session_id: target.client_session_id })
  const sync = async (target = task, expectedCase = null) => {
    let value
    for (let i = 0; i < 40; i++) {
      value = await state(target)
      if (value.ui_status === 'synced' && (!expectedCase || value.case_id === expectedCase)) return value
      if (value.ui_status === 'failed') throw Error(JSON.stringify(value))
      await new Promise(resolve => setTimeout(resolve, 500))
    }
    throw Error(`Display did not sync: ${JSON.stringify(value)}`)
  }
  const binding = (value, target = task) => ({ client_session_id: target.client_session_id, binding_version: value.binding_version })
  const evidence = (phase, operation, value, elapsed_ms) => ({ phase, operation_id: operation.operation_id, elapsed_ms,
    commit_to_display_ms: value.event?.committed_at ? Math.round((value.displayed_at - value.event.committed_at) * 1000) : null, ...value })
  created = await call('workbench_create_case', { ...binding(task), name: `interaction_demo_${Date.now()}`, preset: 'blank', request_id: 'create' })
  console.log('created', created.case_id, created.ui_status)
  let ready = await sync()
  assert.equal(ready.case_id, created.case_id)
  const configuration = { schema_version: 1, geometry: { domain_min_m: [0, 0, 0], domain_max_m: [5, 4, 3],
    boxes: [{ name: 'DemoBody', position_m: [1, 1, 0], size_m: [1, 1, 2] },
      { name: 'OtherBody', position_m: [3, 2, 0], size_m: [0.5, 0.5, 1] }] },
    materials: [{ name: 'demo_material', parameters: { conductivity: { value: null, unit: 'W/(m K)', status: 'unknown' } } }] }
  const request = { ...binding(ready), case_id: created.case_id, expected_revision: ready.saved_revision, configuration, request_id: 'preview', preview: true }
  const preview = await call('workbench_save_configuration', request)
  const start = Date.now()
  const applied = await call('workbench_save_configuration', { ...request, preview: false, request_id: 'geometry', preview_id: preview.preview_id })
  ready = await sync()
  results.push(evidence('geometry', applied, ready, Date.now() - start))
  assert.equal(ready.displayed_revision, applied.revision)
  await page.locator('canvas').first().waitFor()
  await page.screenshot({ path: path.join(artifacts, 'geometry-after.png') })
  const canvas = page.locator('canvas').first(), rect = await canvas.boundingBox()
  await page.mouse.move(rect.x + rect.width / 2, rect.y + rect.height / 2)
  await page.mouse.down(); await page.mouse.move(rect.x + rect.width / 2 + 70, rect.y + rect.height / 2 + 30, { steps: 8 }); await page.mouse.up()
  const expandSource = page.getByRole('button', { name: /^Expand source OpenSCAD/ })
  if (await expandSource.count()) await expandSource.click()
  const selectedBody = page.getByTestId('geometry-body-node').filter({ hasText: 'DemoBody' })
  await selectedBody.getByRole('button', { name: 'DemoBody', exact: true }).click()
  assert.ok((await selectedBody.locator(':scope > div').first().getAttribute('class')).includes('bg-blue-50'))
  await page.mouse.move(10, 10)
  const stableCanvas = async () => {
    let previous = '', stable = 0
    for (let i = 0; i < 40; i++) {
      await page.waitForTimeout(250)
      const current = await canvas.evaluate(el => el.toDataURL('image/png'))
      stable = current === previous ? stable + 1 : 0
      if (stable >= 3) return Buffer.from(current.split(',')[1], 'base64')
      previous = current
    }
    throw Error('Camera animation did not settle for a deterministic pixel comparison')
  }
  const cameraBefore = await stableCanvas()
  const highlightRevision = ready.saved_revision
  await call('workbench_present_case', { ...binding(ready), case_id: created.case_id,
    command_id: 'highlight-other', kind: 'highlight_component', target: 'OtherBody' })
  ready = await sync()
  assert.equal(ready.saved_revision, highlightRevision)
  assert.ok(!(await stableCanvas()).equals(cameraBefore), 'Directed highlighting must replace the previous visible selection')
  await call('workbench_present_case', { ...binding(ready), case_id: created.case_id,
    command_id: 'highlight-demo', kind: 'highlight_component', target: 'DemoBody' })
  ready = await sync()
  assert.ok((await stableCanvas()).equals(cameraBefore), 'Highlighting must not mutate geometry or reframe the camera')
  await writeFile(path.join(artifacts, 'camera-before-material.png'), cameraBefore)
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await page.getByText('Versioned configuration JSON', { exact: true }).click()
  const saved = await call('workbench_get_configuration', { case_id: created.case_id })
  saved.configuration.materials[0].parameters.conductivity = { value: 0.42, unit: 'W/(m K)', status: 'user' }
  const updateStart = Date.now()
  const changed = await call('workbench_save_configuration', { ...binding(ready), case_id: created.case_id,
    expected_revision: saved.revision, request_id: 'material', configuration: saved.configuration, preview: false })
  ready = await sync()
  assert.equal(JSON.parse(await page.getByRole('textbox', { name: 'Configuration JSON' }).inputValue()).materials[0].parameters.conductivity.value, 0.42)
  results.push(evidence('material', changed, ready, Date.now() - updateStart))
  await page.getByRole('button', { name: 'Close engineering draft' }).click()
  await page.mouse.move(10, 10)
  const cameraAfter = await stableCanvas()
  await writeFile(path.join(artifacts, 'camera-after-material.png'), cameraAfter)
  assert.ok(cameraAfter.equals(cameraBefore), 'Numerical edits must retain the settled WebGL canvas (see before/after PNGs)')
  assert.ok((await selectedBody.locator(':scope > div').first().getAttribute('class')).includes('bg-blue-50'), 'Selected Body must survive a material update')
  const focusRoute = `**/api/codex-bridge/cases/${created.case_id}/configuration`
  await page.route(focusRoute, route => route.fulfill({ status: 503, json: { detail: { message: 'Injected panel-load failure' } } }))
  await call('workbench_present_case', { ...binding(ready), case_id: created.case_id,
    command_id: 'focus-fails', kind: 'focus_section', target: 'materials' })
  await page.getByRole('alert').filter({ hasText: 'Injected panel-load failure' }).waitFor()
  assert.equal((await state()).ui_status, 'failed')
  assert.equal((await state()).saved_revision, ready.saved_revision)
  await page.unroute(focusRoute)
  await call('workbench_present_case', { ...binding(await state()), case_id: created.case_id,
    command_id: 'focus-materials', kind: 'focus_section', target: 'materials' })
  ready = await sync()
  await page.getByRole('dialog', { name: 'Engineering configuration' }).waitFor()
  for (const [group, parameter, value, unit] of [['ignitors', 'duration', 12, 's'], ['sprinklers', 'mass_flow', 0.03, 'kg/s'], ['monitors', 'position', [1, 2, 2], 'm']]) {
    const doc = await call('workbench_get_configuration', { case_id: created.case_id })
    doc.configuration[group] = [{ name: `Demo_${group}`, parameters: { [parameter]: { value, unit, status: 'example', note: 'UI synchronization test only; not verified physics' } } }]
    const start = Date.now()
    const saved = await call('workbench_save_configuration', { ...binding(ready), case_id: created.case_id,
      expected_revision: doc.revision, request_id: group, configuration: doc.configuration, preview: false })
    ready = await sync()
    const section = page.locator(`[data-component-id="Demo_${group}"]`)
    assert.ok((await section.innerText()).includes(parameter))
    assert.deepEqual(JSON.parse(await page.getByRole('textbox', { name: 'Configuration JSON' }).inputValue())[group][0].parameters[parameter].value, value)
    results.push(evidence(group, saved, ready, Date.now() - start))
    console.log('displayed', group)
  }
  const filmDoc = await call('workbench_get_configuration', { case_id: created.case_id })
  filmDoc.configuration.surface_film = { name: 'FilmIntent', parameters: { extrusion: { value: null, unit: 'm', status: 'unknown' } } }
  await call('workbench_save_configuration', { ...binding(ready), case_id: created.case_id, expected_revision: filmDoc.revision,
    request_id: 'film-intent', configuration: filmDoc.configuration, preview: false })
  ready = await sync()
  assert.ok((await page.locator('[data-section="surface_film"]').innerText()).includes('FilmIntent'))
  const editor = page.getByRole('textbox', { name: 'Configuration JSON' })
  const draft = (await editor.inputValue()) + '\n '
  await editor.fill(draft)
  const latest = await call('workbench_get_configuration', { case_id: created.case_id })
  latest.configuration.notes.push('External authorized background update for conflict acceptance')
  await call('workbench_save_configuration', { headless: true, case_id: created.case_id, expected_revision: latest.revision,
    request_id: 'external-edit', configuration: latest.configuration, preview: false })
  await page.getByTestId('configuration-conflict').waitFor()
  assert.equal(await editor.inputValue(), draft)
  assert.equal((await state()).ui_status, 'conflict')
  await page.getByRole('button', { name: 'Load server version', exact: true }).click()
  ready = await sync()
  await page.getByRole('button', { name: 'Close engineering draft' }).click()
  await page.reload(); ready = await sync()
  assert.equal(await page.getByRole('dialog', { name: 'Engineering configuration' }).count(), 0,
    'Refresh restores saved Case state, not an already completed focus command')
  await page.screenshot({ path: path.join(artifacts, 'reloaded.png') })
  assert.equal(ready.displayed_revision, ready.saved_revision)
  console.log('refresh restored binding')
  const beforeResize = await stableCanvas()
  const resized = await call('workbench_get_configuration', { case_id: created.case_id })
  resized.configuration.geometry.boxes[0].size_m[0] = 1.7
  const resizeRequest = { ...binding(ready), case_id: created.case_id, expected_revision: resized.revision,
    request_id: 'resize-preview', configuration: resized.configuration, preview: true }
  const resizePreview = await call('workbench_save_configuration', resizeRequest)
  const resizeSave = await call('workbench_save_configuration', { ...resizeRequest, request_id: 'resize-apply', preview: false, preview_id: resizePreview.preview_id })
  ready = await sync()
  assert.equal(ready.displayed_revision, resizeSave.revision)
  assert.ok(!(await stableCanvas()).equals(beforeResize), 'Changing primitive dimensions with the same module count must change actual pixels')
  await page.screenshot({ path: path.join(artifacts, 'geometry-resized.png') })
  const beforeCheck = await stableCanvas()
  await call('workbench_check_case', { case_id: created.case_id })
  ready = await sync()
  await page.getByRole('button', { name: 'View latest Case inspection' }).click()
  const checkAgain = await call('workbench_check_case', { case_id: created.case_id })
  await page.getByText('Scope, revision and evidence limits', { exact: true }).click()
  await page.getByRole('dialog', { name: 'Case inspection', exact: true }).getByText(String(checkAgain.checked_at), { exact: true }).waitFor()
  await page.getByRole('button', { name: 'Close inspection' }).click()
  assert.ok((await stableCanvas()).equals(beforeCheck), 'Static checks must not reload or reframe geometry')
  const secondPage = await page.context().newPage()
  await secondPage.goto(ui.href)
  await secondPage.getByRole('button', { name: 'Connections', exact: true }).waitFor()
  const secondTab = await secondPage.evaluate(() => JSON.parse(sessionStorage.getItem('workbench:ui-page')))
  const secondTask = await call('workbench_begin_interaction', { request_id: 'second-task', label: 'Isolated second task', ui_session_id: secondTab.ui_session_id })
  const secondCase = await call('workbench_create_case', { ...binding(secondTask, secondTask), name: `interaction_second_${Date.now()}`,
    request_id: 'second-case', preset: 'blank' })
  const secondReady = await sync(secondTask)
  assert.equal(secondReady.case_id, secondCase.case_id)
  assert.equal((await state()).case_id, created.case_id)
  console.log('two tasks isolated')
  const copiedStorage = await page.evaluate(() => sessionStorage.getItem('workbench:ui-page'))
  const duplicate = await page.context().newPage()
  await duplicate.addInitScript(value => sessionStorage.setItem('workbench:ui-page', value), copiedStorage)
  await duplicate.goto(task.browser_url)
  await duplicate.getByRole('button', { name: 'Connections', exact: true }).waitFor()
  await duplicate.waitForTimeout(1000)
  const duplicatedIdentity = await duplicate.evaluate(() => JSON.parse(sessionStorage.getItem('workbench:ui-page')))
  assert.notEqual(duplicatedIdentity.ui_session_id, JSON.parse(copiedStorage).ui_session_id)
  assert.equal((await state()).ui_session_id, JSON.parse(copiedStorage).ui_session_id)
  await duplicate.close()
  // Manual navigation changes only this task. Replaying an old command cannot
  // return it to A, nor may it modify the other tab's task binding.
  const show = { ...binding(ready), case_id: created.case_id, command_id: 'before-manual' }
  await call('workbench_present_case', show); ready = await sync()
  let manualLoads = 0
  await page.route('**/api/case/load', async route => {
    if (route.request().postDataJSON()?.case_path === secondCase.path) {
      manualLoads++
      const response = await route.fetch()
      await page.waitForTimeout(1600)
      await route.fulfill({ response })
    } else await route.continue()
  })
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  await page.locator('tr').filter({ hasText: secondCase.name }).getByRole('button', { name: 'Load', exact: true }).click()
  ready = await sync(task, secondCase.case_id)
  assert.equal(ready.case_id, secondCase.case_id)
  await page.getByText('Restore a prepFOAM case:', { exact: true }).waitFor({ state: 'hidden' })
  assert.equal(manualLoads, 1, 'linked polling must not supersede an in-flight manual Case load')
  await page.unroute('**/api/case/load')
  const replay = await call('workbench_present_case', show)
  assert.equal(replay.case_id, secondCase.case_id)
  assert.equal((await state(secondTask)).binding_version, secondReady.binding_version)
  console.log('manual selection invalidates old command')
  await call('workbench_present_case', { ...binding(ready), case_id: created.case_id, command_id: 'return-a' }); ready = await sync()
  // Offline before write rejects. Offline after an accepted write preserves the
  // operation and idempotent retry while only its display is retried.
  const pollRoute = '**/api/codex-bridge/ui/poll'
  await page.route(pollRoute, route => route.abort())
  await page.waitForTimeout(13000)
  const offlineDoc = await call('workbench_get_configuration', { case_id: created.case_id })
  const offlineRequest = { ...binding(ready), case_id: created.case_id, expected_revision: offlineDoc.revision,
    request_id: 'offline-guard', configuration: offlineDoc.configuration, preview: false }
  const rejected = await client.callTool({ name: 'workbench_save_configuration', arguments: offlineRequest })
  assert.equal(rejected.isError, true)
  assert.equal(JSON.parse(rejected.content[0].text).code, 'ui_offline')
  assert.equal((await call('workbench_get_configuration', { case_id: created.case_id })).revision, offlineDoc.revision)
  await page.unroute(pollRoute); ready = await sync()
  const postDoc = await call('workbench_get_configuration', { case_id: created.case_id })
  postDoc.configuration.notes.push('Accepted save survives disconnected page')
  const postRequest = { ...binding(ready), case_id: created.case_id, expected_revision: postDoc.revision,
    request_id: 'accepted-disconnected', configuration: postDoc.configuration, preview: false }
  await page.route(pollRoute, route => route.abort())
  const accepted = await call('workbench_save_configuration', postRequest)
  assert.equal(accepted.operation_status, 'applied'); assert.notEqual(accepted.ui_status, 'synced')
  await page.waitForTimeout(13000)
  const retry = await call('workbench_save_configuration', postRequest)
  assert.equal(retry.operation_id, accepted.operation_id); assert.equal(retry.ui_status, 'offline')
  await page.unroute(pollRoute); ready = await sync()
  assert.equal(ready.displayed_revision, accepted.revision)
  console.log('offline preflight and applied-save recovery passed')
  const beforeHome = ready.binding_version
  page.once('dialog', dialog => dialog.accept())
  await page.getByRole('button', { name: 'Templates', exact: false }).click()
  for (let i = 0; i < 20 && (await state()).case_id; i++) await page.waitForTimeout(200)
  const atHome = await state()
  assert.equal(atHome.case_id, null); assert.ok(atHome.binding_version > beforeHome)
  await call('workbench_present_case', { ...binding(atHome), case_id: created.case_id, command_id: 'after-home' }); ready = await sync()
  await page.setViewportSize({ width: 800, height: 900 })
  await page.screenshot({ path: path.join(artifacts, 'narrow.png') })
  assert.ok(await page.getByRole('button', { name: 'Connections', exact: true }).isVisible())
  assert.ok(await page.getByTestId('interaction-status').isVisible())
  await secondPage.close()
  await call('workbench_disconnect', { revoke: true }); authorized = false
  await page.getByTestId('interaction-status').filter({ hasText: 'Page disconnected' }).waitFor()
  const revoked = await call('workbench_status')
  assert.notEqual(revoked.state, 'connected')
  assert.notEqual(revoked.state, 'authorization_pending')
  assert.deepEqual(errors, []); assert.deepEqual(forbidden, [])
  await writeFile(path.join(artifacts, 'report.json'), JSON.stringify({ created, task, secondTask, secondCase, results, ready, rejected: JSON.parse(rejected.content[0].text), accepted, retry, revoked, errors, forbidden }, null, 2))
  console.log(JSON.stringify({ status: 'passed', artifacts, case_id: created.case_id, results: results.map(r => ({ phase: r.phase, elapsed_ms: r.elapsed_ms, commit_to_display_ms: r.commit_to_display_ms })) }))
} catch (error) {
  await page?.screenshot({ path: path.join(artifacts, 'failure.png') }).catch(() => {})
  await writeFile(path.join(artifacts, 'failure.json'), JSON.stringify({ message: error.message, errors, forbidden, task, created, results }, null, 2))
  console.error(JSON.stringify({ status: 'failed', artifacts, message: error.message, errors })); throw error
} finally {
  if (authorized) await call('workbench_disconnect', { revoke: true }).catch(() => {})
  await client.close(); await browser?.close(); await rm(home, { recursive: true, force: true })
}

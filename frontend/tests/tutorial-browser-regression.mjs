import assert from 'node:assert/strict'
import { writeFileSync } from 'node:fs'
import { isAbsolute, join } from 'node:path'
import { pathToFileURL } from 'node:url'
import { chromium, expect } from '@playwright/test'
import { createServer } from 'vite'

const [run, port] = process.argv.slice(2)
assert.ok(run && isAbsolute(run) && /^[1-9][0-9]{4}$/.test(port)
  && !['18120', '18121'].includes(port), 'Use the isolated Python launcher')
const origin = `http://127.0.0.1:${port}`
const fixture = join(run, 'source', 'frontend')
const { projectTemplates } = await import(pathToFileURL(join(fixture, 'src/utils/projectTemplates.js')).href)
const report = { schema_version: 1, origin, cases: [], prevented_requests: [] }
const output = join(run, 'report.json')
const writeReport = () => writeFileSync(output, JSON.stringify(report, null, 2) + '\n')
const creationRoute = '/api/codex-bridge/cases'
const allowedPosts = new Set([creationRoute, '/api/codex-bridge/ui/register',
  '/api/codex-bridge/ui/poll', '/api/case/tutorial/inspect'])
const caseReads = new Set(['/api/case/load', '/api/geometry/mesh-data',
  '/api/results/state', '/api/solver/source/fields'])
const timeout = 12000

function isResponse(response, path, method = 'GET') {
  return new URL(response.url()).pathname === path && response.request().method() === method
}

async function json(response) {
  assert.ok(response.ok(), `${response.status()} ${new URL(response.url()).pathname}: ${(await response.text()).slice(0, 500)}`)
  return response.json()
}

function observeRequests(context, expectedName, preset) {
  return context.route('**/*', route => {
    const request = route.request()
    const url = new URL(request.url())
    const method = request.method()
    if (url.origin === origin) {
      if (['GET', 'HEAD'].includes(method)) return route.continue()
      if (method === 'POST' && caseReads.has(url.pathname)
        && request.postDataJSON().case_path === join(run, 'cases', expectedName)) return route.continue()
      if (method === 'POST' && allowedPosts.has(url.pathname)) {
        if (url.pathname !== creationRoute) return route.continue()
        const payload = request.postDataJSON()
        if (preset !== 'francis99' && payload.name === expectedName && payload.preset === preset) return route.continue()
      }
    }
    if (url.origin === origin || url.hostname === '127.0.0.1' || url.hostname === 'localhost') {
      report.prevented_requests.push({ preset, method, origin: url.origin, path: url.pathname })
    }
    return route.abort('blockedbyclient')
  })
}

async function savedInputs(context, casePath) {
  const response = await context.request.get(origin + '/api/case/input-fingerprint', { params: { case_path: casePath } })
  const state = await json(response)
  assert.match(state.native_sha256, /^[0-9a-f]{64}$/)
  return { native: state.native_sha256, inputs: state.content_sha256 }
}

async function openStarter(page, template) {
  await page.goto(origin, { waitUntil: 'domcontentloaded', timeout: 45000 })
  await expect(page.getByRole('button', { name: 'Templates', exact: true })).toBeVisible({ timeout: 45000 })
  await page.getByRole('button', { name: 'Templates', exact: true }).click()
  const demos = page.getByRole('link', { name: /Interactive demos/ })
  await expect(demos).toHaveAttribute('href', './demos.html?lang=en')
  if (template.key === 'fm-cartons-tutorial') {
    const [preview] = await Promise.all([page.waitForEvent('popup'), demos.click()])
    await expect(preview.locator('#canvas')).toBeVisible()
    await preview.close()
    await expect(page.getByRole('dialog', { name: 'Templates', exact: true })).toBeVisible()
  }
  await page.getByRole('button', { name: 'Starter Templates', exact: true }).click()
  await expect(page.locator('[data-testid^="project-template-"]')).toHaveCount(10)
  await page.getByTestId(`project-template-${template.key}`).click()
}

async function create(page, context, template, name, casePath) {
  await page.getByTestId('example-case-copy-name').fill(name)
  const [response] = await Promise.all([
    page.waitForResponse(response => isResponse(response, creationRoute, 'POST'), { timeout }),
    page.getByTestId('example-case-copy-submit').click(),
  ])
  const created = await json(response)
  const payload = response.request().postDataJSON()
  assert.equal(created.path, casePath)
  assert.equal(created.status, 'applied')
  const repeated = await json(await context.request.post(origin + creationRoute, {
    headers: { 'X-Workbench-UI': '1' }, data: payload, maxRedirects: 0,
  }))
  assert.equal(repeated.path, casePath)
  assert.equal(repeated.status, created.status)
  for (const key of ['case_id', 'operation_id']) {
    if (created[key] !== undefined) assert.equal(repeated[key], created[key])
  }
  return { case_id: created.case_id, operation_id: created.operation_id, repeated: true, request_preset: template.key }
}

async function reopen(page, name, casePath) {
  await page.goto(origin)
  await page.getByTestId('home-load-case').click()
  const row = page.getByTestId('case-row').filter({ has: page.getByTestId('case-name').and(page.getByTitle(name, { exact: true })) })
  const [response] = await Promise.all([
    page.waitForResponse(response => isResponse(response, '/api/case/load', 'POST')
      && response.request().postDataJSON().case_path === casePath, { timeout }),
    row.getByRole('button', { name: `Open ${name}`, exact: true }).click(),
  ])
  assert.equal((await json(response)).case_path, casePath)
  await expect(page.locator('.project-pill')).toHaveText(name, { timeout })
  return page.locator('.system-card[data-bound="true"]').filter({ has: page.locator('button[data-stage="Setup"]') })
}

async function inspectPlan(context, page, name, casePath) {
  const [document, response, guide] = await Promise.all([
    context.waitForEvent('page', { timeout }),
    context.waitForEvent('response', { predicate: response => isResponse(response, '/api/case/plan/interactive'), timeout }),
    context.waitForEvent('response', { predicate: response => isResponse(response, '/api/case/guide'), timeout }),
    page.locator('[data-system="simulation-plan"] button[data-stage="Document"]').click(),
  ])
  try {
    const data = await json(response)
    await expect(document.getByRole('heading', { name: `Simulation Plan · ${name}` })).toBeVisible({ timeout })
    await expect(document.getByRole('link', { name: 'Download read-only HTML' })).toBeVisible({ timeout })
    await expect(document.locator('iframe[title="Saved Simulation Plan"]')).toBeVisible({ timeout })
    assert.equal(guide.status(), 200)
    assert.equal(new URL(document.url()).searchParams.get('flow_plan'), casePath)
    assert.ok(data.plan?.revision, 'Interactive Plan must read a saved revision')
    return { revision: data.plan.revision, html_available: true }
  } finally {
    await document.close()
  }
}

async function inspectEngineering(context, analysis, name, row) {
  const [page] = await Promise.all([
    context.waitForEvent('page', { timeout }),
    analysis.locator('button[data-stage="Setup"]').click(),
  ])
  try {
    await expect(page.getByRole('button', { name: 'Case identity' })).toHaveText(name, { timeout })
    const [response] = await Promise.all([
      page.waitForResponse(response => /\/api\/codex-bridge\/cases\/[^/]+\/check$/.test(new URL(response.url()).pathname), { timeout }),
      page.getByRole('button', { name: 'Check', exact: true }).click(),
    ])
    const check = await json(response)
    assert.equal(check.scope, 'read-only-static-saved-case')
    assert.equal(check.overall.qualified_to_run, false)
    assert.equal(check.case_id, row.case_id)
    row.check = { overall: check.overall, mesh: check.mesh.exists,
      preparation: check.preparation_stage, findings: check.findings.map(item => item.id) }
    assert.equal(check.mesh.exists, false, 'The starter should not have a generated mesh')
    const dialog = page.getByRole('dialog', { name: 'Case inspection' })
    await expect(dialog.getByRole('region', { name: 'Inspection summary' })).toBeVisible({ timeout })
    const draft = dialog.getByRole('button', { name: 'Review engineering draft' })
    if (await draft.isVisible()) {
      await draft.click()
      await expect(page.getByTestId('preparation-status')).toBeVisible({ timeout })
      row.engineering = { screen: 'engineering-draft', status: await page.getByTestId('preparation-status').textContent() }
    } else {
      await dialog.getByRole('button', { name: 'Mesh controls', exact: true }).click()
      await expect(dialog).toBeHidden({ timeout })
      await expect(page.getByTestId('properties-heading')).toContainText('Controls', { timeout })
      row.engineering = { screen: 'mesh-controls' }
    }
  } finally {
    await page.close()
  }
}

async function inspectResults(context, analysis, casePath, name) {
  const [page] = await Promise.all([
    context.waitForEvent('page', { timeout }),
    analysis.locator('button[data-stage="Results"]').click(),
  ])
  try {
    await expect(page.getByRole('button', { name: 'Case identity' })).toHaveText(name, { timeout })
    await page.getByRole('button', { name: 'Case identity' }).click()
    const details = page.getByRole('dialog', { name: 'Case identity details' })
    await details.getByText('Case files and status', { exact: true }).click()
    await expect(details.getByText('No saved results', { exact: true })).toBeVisible({ timeout })
    const response = await context.request.get(origin + '/api/results/inventory', { params: { case_path: casePath } })
    assert.equal(response.status(), 409)
    assert.match((await response.json()).detail, /No prepared VTK output/)
    return { saved_results: false, vtk_status: response.status() }
  } finally {
    await page.close()
  }
}

async function verifyFrancis(page) {
  const dialog = page.getByTestId('tutorial-initializer-dialog')
  await expect(dialog.getByRole('heading', { name: 'Francis-99 turbine' })).toBeVisible({ timeout })
  await expect(dialog.getByRole('link', { name: 'Francis-99 benchmark data' })).toHaveAttribute('href', /WLBL7M/)
  await expect(dialog.getByTestId('tutorial-source-path')).toBeEditable()
  await expect(dialog.getByTestId('initialize-tutorial-submit')).toBeDisabled()
}

async function exercise(browser, template) {
  const key = template.key
  const name = `tutorial-regression-${key}`
  const casePath = join(run, 'cases', name)
  const row = { preset: key, status: 'failed', failures: [], page_errors: [], harness_diagnostics: [] }
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'en-US', serviceWorkers: 'block' })
  context.setDefaultTimeout(timeout)
  context.on('page', page => page.on('pageerror', error => {
    // Playwright's service-worker blocker reads Navigator in the sandboxed, static Plan iframe.
    if (new URL(page.url()).searchParams.has('flow_plan')
      && error.message === "Failed to read the 'serviceWorker' property from 'Navigator': Service worker is disabled because the context is sandboxed and lacks the 'allow-same-origin' flag.") {
      row.harness_diagnostics.push(error.message)
    } else row.page_errors.push(error.message)
  }))
  await observeRequests(context, name, key)
  const page = await context.newPage()
  async function step(label, callback) {
    try { return await callback() }
    catch (error) {
      row.failures.push({ step: label, message: error.message })
      if (!page.isClosed()) await page.screenshot({ path: join(run, `${key}-${label}.png`), timeout: 3000 }).catch(() => {})
      return null
    }
  }
  try {
    const opened = await step('open-card', async () => { await openStarter(page, template); return true })
    if (!opened) return row
    if (key === 'francis99') {
      const verified = await step('import-entry', async () => { await verifyFrancis(page); return true })
      if (verified) {
        row.status = 'import-entry-only'
        row.limitation = 'The isolated server has no native Francis-99 source. No import or calculation was attempted.'
      }
      return row
    }
    row.creation = await step('create', () => create(page, context, template, name, casePath))
    if (!row.creation) return row
    row.case_id = row.creation.case_id
    await step('created-project', async () => {
      await expect(page.getByRole('dialog', { name: 'Templates', exact: true })).toBeHidden({ timeout })
      await expect(page.locator('.project-pill')).toHaveText(name, { timeout })
    })
    const baseline = await step('inputs-before', () => savedInputs(context, casePath))
    let analysis = await step('reopen', () => reopen(page, name, casePath))
    if (!analysis) analysis = await step('reopen-by-link', async () => {
      await page.goto(origin + '/?project_case=' + encodeURIComponent(casePath))
      await expect(page.locator('.project-pill')).toHaveText(name, { timeout })
      return page.locator('.system-card[data-bound="true"]').filter({ has: page.locator('button[data-stage="Setup"]') })
    })
    if (analysis) {
      await step('project-status', async () => {
        await expect(analysis).toHaveCount(1, { timeout })
        row.project = Object.fromEntries(await analysis.locator('button[data-stage]').evaluateAll(items =>
          items.map(item => [item.dataset.stage, item.dataset.state])))
        assert.ok(row.project.Mesh && row.project.Results)
      })
      row.plan = await step('plan', () => inspectPlan(context, page, name, casePath))
      await step('engineering-check', () => inspectEngineering(context, analysis, name, row))
      row.results = await step('results', () => inspectResults(context, analysis, casePath, name))
    }
    await step('inputs-after', async () => {
      assert.deepEqual(await savedInputs(context, casePath), baseline)
      row.inputs_preserved = true
    })
    if (!row.failures.length && !row.page_errors.length) row.status = 'passed'
    return row
  } finally {
    await context.close()
  }
}

process.chdir(fixture)
const server = await createServer({
  root: fixture, configFile: join(fixture, 'vite.config.js'), envFile: false,
  cacheDir: join(fixture, '.vite-regression'), server: { host: '127.0.0.1', port: Number(port), strictPort: true, watch: null },
})
let browser
try {
  await server.listen()
  browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined })
  assert.equal(projectTemplates.length, 10)
  for (const template of projectTemplates) {
    const row = await exercise(browser, template)
    console.log(`${row.preset}: ${row.status}`, row.failures.map(failure => failure.step).join(', '))
    report.cases.push(row)
    writeReport()
  }
} catch (error) {
  report.fatal = error.stack
} finally {
  await browser?.close()
  await server.close()
  report.summary = {
    passed: report.cases.filter(row => row.status === 'passed').length,
    import_entry_only: report.cases.filter(row => row.status === 'import-entry-only').length,
    failed: report.cases.filter(row => row.status === 'failed').length,
  }
  writeReport()
}
if (report.fatal || report.summary.passed !== 9 || report.summary.import_entry_only !== 1 || report.prevented_requests.length)
  process.exitCode = 1

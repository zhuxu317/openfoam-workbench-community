import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { boxConfiguration, starterBoxForm } from '../src/utils/nativeBoxSetup.js'

const artifacts = mkdtempSync(path.join(tmpdir(), 'ofw-configuration-sync-'))
let server, url
test.beforeEach(async ({ page }) => { page.on('pageerror', error => console.error('Property page error:', error.stack)) })
test.beforeAll(async () => {
  server = await createServer({ configFile: false, root: path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..'),
    cacheDir: path.join(artifacts, 'cache'), server: { host: '127.0.0.1', port: 0, watch: null }, plugins: [vue(), {
      name: 'configuration-sync-test', resolveId: id => id === 'virtual:test' ? '\0virtual:test' : null,
      configureServer(s) { s.middlewares.use('/__test', (_req, res) => { res.setHeader('Content-Type', 'text/html'); res.end('<div id="app"></div><script type="module" src="/@id/virtual:test"></script>') }) },
      load(id) { if (id === '\0virtual:test') return `import {createApp,h,reactive} from 'vue'; import Panel from '/src/components/CaseConfiguration.vue'; import '/src/style.css'; const w=reactive({saved:{case_id:'a',revision:'r1',name:'Case A'},dirty:false}); window.w=w; createApp({render:()=>h(Panel,{ref:el=>window.panel=el,saved:w.saved,onDirtyChange:d=>w.dirty=d})}).mount('#app')` },
    }] })
  await server.listen(); url = `http://127.0.0.1:${server.httpServer.address().port}/__test`
})
test.afterAll(async () => { await server?.close() })
const data = (revision = 'r1') => ({ case_id: 'a', revision, configuration: { schema_version: 1, notes: [revision] }, preparation: { status: 'not_prepared' } })

test('directed panel opening reports failure instead of a successful display', async ({ page }) => {
  await page.route('**/api/**', route => route.fulfill({ status: 503, json: { detail: { message: 'Configuration temporarily unavailable' } } }))
  await page.goto(url)
  const result = await page.evaluate(() => window.panel.open('materials'))
  expect(result).toEqual({ status: 'failed', detail: 'Configuration temporarily unavailable' })
  await expect(page.getByRole('alert')).toHaveText(result.detail)
})

test('first fetch cannot overwrite JSON typed during initial loading', async ({ page }) => {
  let release
  await page.route('**/api/**', async route => { await new Promise(resolve => { release = resolve }); await route.fulfill({ json: data() }) })
  await page.goto(url)
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await page.getByRole('tab', { name: 'Review & files', exact: true }).click()
  await page.getByText('Versioned configuration JSON', { exact: true }).click()
  const input = page.getByRole('textbox', { name: 'Configuration JSON' })
  await input.fill('{"notes":["my unsaved input"]}')
  await expect.poll(() => page.evaluate(() => window.w.dirty)).toBe(true)
  release()
  await expect(page.getByTestId('configuration-conflict')).toBeVisible()
  await expect(input).toHaveValue('{"notes":["my unsaved input"]}')
  await expect(page.getByRole('button', { name: 'Preview changes' })).toBeDisabled()
  await page.getByRole('button', { name: 'Load server version' }).click()
  expect(JSON.parse(await input.inputValue()).notes).toEqual(['r1'])
})

test('same Case revision updates clean JSON and retains dirty JSON across navigation', async ({ page }) => {
  await page.route('**/api/**', route => route.fulfill({ json: data() }))
  await page.goto(url)
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await page.getByRole('tab', { name: 'Review & files', exact: true }).click()
  await page.getByText('Versioned configuration JSON', { exact: true }).click()
  const input = page.getByRole('textbox', { name: 'Configuration JSON' })
  await expect(input).toHaveValue(/r1/)
  await page.evaluate(value => { window.w.saved = { ...window.w.saved, revision: value.revision, configuration: value } }, data('r2'))
  await expect.poll(async () => JSON.parse(await input.inputValue()).notes).toEqual(['r2'])
  const draft = '{"notes":["local draft"]}'
  await input.fill(draft)
  await page.evaluate(value => { window.w.saved = { ...window.w.saved, revision: value.revision, configuration: value } }, data('r3'))
  await expect(page.getByTestId('configuration-conflict')).toBeVisible()
  await expect(input).toHaveValue(draft)
  await page.evaluate(() => { window.w.saved = { case_id: 'b', revision: 'other', name: 'Case B' } })
  await page.evaluate(value => { window.w.saved = { case_id: 'a', revision: value.revision, name: 'Case A', configuration: value } }, data('r3'))
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await expect(input).toHaveValue(draft)
})

test('a tab reload restores unsaved JSON without claiming it was saved on the server', async ({ page }) => {
  await page.route('**/api/**', route => route.fulfill({ json: data() }))
  await page.goto(url)
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await page.getByRole('tab', { name: 'Review & files', exact: true }).click()
  await page.getByText('Versioned configuration JSON', { exact: true }).click()
  const input = page.getByRole('textbox', { name: 'Configuration JSON' })
  const draft = '{"notes":["not yet saved"]}'
  await input.fill(draft)
  await expect.poll(() => page.evaluate(() => window.w.dirty)).toBe(true)
  await page.reload()
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await page.getByRole('tab', { name: 'Review & files', exact: true }).click()
  await page.getByText('Versioned configuration JSON', { exact: true }).click()
  await expect(input).toHaveValue(draft)
  await expect(page.getByTestId('restored-configuration-draft')).toContainText('not been saved on the server')
  await expect.poll(() => page.evaluate(() => window.w.dirty)).toBe(true)
})

test('recovered text remains blocked when the server revision changed during reload', async ({ page }) => {
  let revision = 'r1'
  await page.route('**/api/**', route => route.fulfill({ json: data(revision) }))
  await page.goto(url)
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await page.getByRole('tab', { name: 'Review & files', exact: true }).click()
  await page.getByText('Versioned configuration JSON', { exact: true }).click()
  const input = page.getByRole('textbox', { name: 'Configuration JSON' })
  const draft = '{"notes":["keep my draft"]}'
  await input.fill(draft)
  revision = 'r2'
  await page.reload()
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await page.getByRole('tab', { name: 'Review & files', exact: true }).click()
  await page.getByText('Versioned configuration JSON', { exact: true }).click()
  await expect(input).toHaveValue(draft)
  await expect(page.getByTestId('configuration-conflict')).toContainText('r2')
  await expect(page.getByRole('button', { name: 'Save configuration' })).toBeDisabled()
})

test('a save response cannot clear JSON edited while the request was pending', async ({ page }) => {
  let release, applied = false
  await page.route('**/api/**', async route => {
    const pathname = new URL(route.request().url()).pathname
    if (pathname.endsWith('/execute')) {
      const request = route.request().postDataJSON()
      if (!request.preview) {
        await new Promise(resolve => { release = resolve })
        applied = true
      }
      return route.fulfill({ json: request.preview ? { status: 'not_executed', preview_id: 'review-1', changes: [] }
        : { status: 'applied', revision: 'r2' } })
    }
    if (pathname.endsWith('/cases/a')) return route.fulfill({ json: { case_id: 'a', name: 'Case A', revision: 'r2',
      configuration: data('r2') } })
    return route.fulfill({ json: data() })
  })
  await page.goto(url)
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await page.getByRole('tab', { name: 'Review & files', exact: true }).click()
  await page.getByText('Versioned configuration JSON', { exact: true }).click()
  const input = page.getByRole('textbox', { name: 'Configuration JSON' })
  await input.fill(JSON.stringify({ schema_version: 1, notes: ['first edit'] }))
  await page.getByRole('button', { name: 'Preview changes' }).click()
  const saving = page.getByRole('button', { name: 'Save configuration' }).click()
  await expect.poll(() => Boolean(release)).toBe(true)
  await input.fill(JSON.stringify({ schema_version: 1, notes: ['newer edit'] }))
  release()
  await saving
  expect(applied).toBe(true)
  await expect(input).toHaveValue(/newer edit/)
  await expect.poll(() => page.evaluate(() => window.w.dirty)).toBe(true)
  await expect(page.getByText('Earlier edits saved; newer browser edits remain unsaved.')).toBeVisible()
})

test('native value adoption retains later JSON edits and never writes native inputs', async ({ page }) => {
  const form = starterBoxForm(); form.profile = 'pimpleFoam-v2206'
  const original = boxConfiguration(form)
  const adopted = structuredClone(original)
  adopted.boundaries.find(row => row.target === 'xmin').parameters.velocity = {
    ...adopted.boundaries.find(row => row.target === 'xmin').parameters.velocity,
    value: [0.028, 0, 0], status: 'user', source: 'Adopted from native input 0/U:boundaryField/boundary_xmin/value',
  }
  let release, applied = false
  await page.route('**/api/**', async route => {
    const pathname = new URL(route.request().url()).pathname
    if (pathname.endsWith('/native-adoption')) {
      const request = route.request().postDataJSON()
      if (!request.preview) {
        await new Promise(resolve => { release = resolve })
        applied = true
      }
      return route.fulfill({ json: request.preview ? { status: 'not_executed', preview_id: 'native-review',
        adoption: { status: 'review_required', fields: [{ field: '0/U:boundaryField/boundary_xmin/value',
          before: [0.02, 0, 0], after: [0.028, 0, 0] }], files: [{ name: '0/U', sha256: '1'.repeat(64), diff: '+ 0.028' }] } }
        : { status: 'applied', revision: 'r2' } })
    }
    if (pathname.endsWith('/cases/a')) return route.fulfill({ json: { case_id: 'a', name: 'Case A', revision: 'r2',
      configuration: { case_id: 'a', revision: 'r2', configuration: adopted, preparation: { status: 'native_generated' } } } })
    return route.fulfill({ json: { case_id: 'a', revision: 'r1', configuration: original,
      preparation: { status: 'stale' } } })
  })
  await page.goto(url)
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await page.getByRole('tab', { name: 'Review & files', exact: true }).click()
  const details = page.getByTestId('native-preparation')
  await details.locator('summary').first().click()
  await details.getByRole('button', { name: 'Read supported file values' }).click()
  await expect(page.getByTestId('native-adoption-review')).toContainText('0.028')
  const adopting = details.getByRole('button', { name: 'Adopt file values' }).click()
  await expect.poll(() => Boolean(release)).toBe(true)
  await page.getByRole('tab', { name: 'Review & files', exact: true }).click()
  await page.getByText('Versioned configuration JSON', { exact: true }).click()
  const input = page.getByRole('textbox', { name: 'Configuration JSON' })
  await input.fill(JSON.stringify({ ...original, notes: ['newer draft'] }))
  release(); await adopting
  expect(applied).toBe(true)
  await expect(input).toHaveValue(/newer draft/)
  await expect.poll(() => page.evaluate(() => window.w.dirty)).toBe(true)
  await expect(page.getByText('Native values were adopted; newer browser edits remain unsaved.')).toBeVisible()
})

test('confirmed native adoption refreshes the simple form without leaving a false dirty flag', async ({ page }) => {
  const form = starterBoxForm(); form.profile = 'pimpleFoam-v2206'
  const original = boxConfiguration(form)
  const adopted = structuredClone(original)
  const inlet = adopted.boundaries.find(row => row.target === 'xmin')
  inlet.parameters.velocity = { ...inlet.parameters.velocity, value: [0.028, 0, 0], status: 'user',
    source: 'Adopted from native input 0/U:boundaryField/boundary_xmin/value' }
  let unexpectedWrites = 0
  await page.route('**/api/**', route => {
    const pathname = new URL(route.request().url()).pathname
    if (pathname.endsWith('/native-adoption')) {
      const request = route.request().postDataJSON()
      return route.fulfill({ json: request.preview ? { status: 'not_executed', preview_id: 'review',
        adoption: { status: 'review_required', fields: [{ field: '0/U:boundaryField/boundary_xmin/value',
          before: [0.02, 0, 0], after: [0.028, 0, 0] }], files: [{ name: '0/U', sha256: '1'.repeat(64), diff: '+ 0.028' }] } }
        : { status: 'applied', revision: 'r2' } })
    }
    if (pathname.endsWith('/execute')) unexpectedWrites++
    if (pathname.endsWith('/cases/a')) return route.fulfill({ json: { case_id: 'a', name: 'Case A', revision: 'r2',
      configuration: { case_id: 'a', revision: 'r2', configuration: adopted, preparation: { status: 'native_generated' } } } })
    return route.fulfill({ json: { case_id: 'a', revision: 'r1', configuration: original,
      preparation: { status: 'stale' } } })
  })
  await page.goto(url)
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await page.getByRole('tab', { name: 'Review & files', exact: true }).click()
  const details = page.getByTestId('native-preparation')
  await details.locator('summary').first().click()
  await details.getByRole('button', { name: 'Read supported file values' }).click()
  await expect(page.getByTestId('native-adoption-review')).toContainText('0.028')
  await details.getByRole('button', { name: 'Adopt file values' }).click()
  await page.getByRole('tab', { name: 'Boundaries', exact: true }).click()
  await expect(page.getByLabel('Inlet Ux')).toHaveValue('0.028')
  await expect.poll(() => page.evaluate(() => window.w.dirty)).toBe(false)
  expect(unexpectedWrites).toBe(0)
})

test('native preparation uses saved revision and does not bypass dirty JSON', async ({ page }) => {
  const mutations = []
  const report = { can_generate: true, selected_profile: { profile_id: 'pimpleFoam-v2206' }, findings: [], questions: [],
    reference_status: 'review_required', references: [{ tutorial_id: 'fixture:reference', relative_path: 'laminar/reference',
      distribution: 'synthetic', version: 'v1', source_review: { status: 'review_required', reason: 'source_content_changed' },
      runtime_verification: { status: 'not_run' } }] }
  await page.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/preparation')) return route.fulfill({ json: report })
    if (path.endsWith('/execute')) {
      const request = route.request().postDataJSON(); mutations.push(request)
      return route.fulfill({ json: { status: request.preview ? 'not_executed' : 'applied', preview_id: 'native-preview', changes: [{ name: '0/U', diff: '+ velocity' }] } })
    }
    if (path.endsWith('/cases/a')) return route.fulfill({ json: { case_id: 'a', name: 'Case A', revision: 'r2',
      configuration: { ...data('r2'), preparation: { status: 'native_generated' } } } })
    return route.fulfill({ json: data() })
  })
  await page.goto(url)
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await page.getByRole('tab', { name: 'Review & files', exact: true }).click()
  await page.getByText('Native preparation', { exact: true }).click()
  await expect(page.getByRole('button', { name: 'Preview native files' })).toBeDisabled()
  await page.getByRole('button', { name: 'Assess saved inputs' }).click()
  await page.getByText('Reference evidence · review_required', { exact: true }).click()
  await expect(page.getByTestId('preparation-references')).toContainText('source_content_changed')
  await expect(page.getByTestId('preparation-references')).toContainText('not_run')
  await page.getByRole('button', { name: 'Preview native files' }).click()
  await expect(page.getByText('Native file changes', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Apply native files' }).click()
  await expect(page.getByTestId('preparation-status')).toHaveText('Native inputs generated · Syntax checked · Runtime not validated')
  expect(mutations.map(r => r.expected_revision)).toEqual(['r1', 'r1'])
  expect(mutations[1].action).toEqual({ kind: 'prepare_case', preview_id: 'native-preview' })
  expect(mutations[0].request_id).not.toBe(mutations[1].request_id)
  await page.getByRole('tab', { name: 'Review & files', exact: true }).click()
  await page.getByText('Versioned configuration JSON', { exact: true }).click()
  await page.getByRole('textbox', { name: 'Configuration JSON' }).fill('{"notes":["unsaved"]}')
  await expect(page.getByRole('button', { name: 'Assess saved inputs' })).toBeDisabled()
  await expect(page.getByRole('button', { name: 'Preview native files' })).toBeDisabled()
  await page.screenshot({ path: path.join(artifacts, 'native-preparation-dirty.png'), fullPage: true })
})

test('older backend configuration does not expose an unavailable preparation control', async ({ page }) => {
  const { preparation, ...older } = data()
  await page.route('**/api/**', route => route.fulfill({ json: older }))
  await page.goto(url)
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await expect(page.getByTestId('preparation-status')).toHaveText('Configuration only · Dictionaries not prepared · Not runnable')
  await expect(page.getByTestId('native-preparation')).toHaveCount(0)
})

test('saved evidence keeps component groups and orders input needs before sourced parameters', async ({ page }, testInfo) => {
  const configuration = { schema_version: 2, parameters: {
    paper_width: { value: 1.05, unit: 'm', status: 'paper', source: 'Ren et al. 2017', page: '4', note: 'Figure 1' },
    example_duration: { value: 30, unit: 's', status: 'example', source: 'demo' },
    missing_depth: { value: null, unit: 'm', status: 'unknown', source: null },
  }, materials: [{ name: 'Cardboard', target: 'Cartons', parameters: {
    conductivity: { value: null, unit: 'W/m/K', status: 'unknown' },
    density: { value: 300, unit: 'kg/m3', status: 'derived', source: 'Mass / volume' },
  } }] }
  await page.route('**/api/**', route => route.fulfill({ json: { case_id: 'a', revision: 'r1', configuration } }))
  await page.goto(url)
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await page.getByRole('tab', { name: 'Review & files', exact: true }).click()
  const evidence = page.getByTestId('saved-parameter-evidence')
  const groups = evidence.locator('.evidence-group')
  await expect(groups).toHaveCount(2)
  await expect(groups.first().locator(':scope > summary')).toContainText('Case parameters')
  await expect(groups.nth(1).locator(':scope > summary')).toContainText('Cardboard')
  await expect(groups.nth(1)).not.toHaveAttribute('open', '')
  await expect(groups.first().locator('tbody tr td:first-child')).toHaveText([
    'missing_depth', 'example_duration', 'paper_width',
  ])
  await expect(groups.first().locator('tbody tr').first()).toHaveAttribute('data-evidence-state', 'required')
  await expect(groups.first().locator('tbody tr').nth(1)).toHaveAttribute('data-evidence-state', 'review')
  await expect(groups.first().locator('tbody tr').nth(2)).toHaveAttribute('data-evidence-state', 'sourced')
  await groups.nth(1).locator(':scope > summary').click()
  await expect(groups.nth(1).locator('tbody tr td:first-child')).toHaveText(['conductivity', 'density'])
  await expect(page.getByText('Parameter sources and evidence')).toHaveCount(0)
  await groups.first().locator('tbody tr').nth(2).getByText('Evidence').click()
  await expect(evidence).toContainText('Ren et al. 2017')
  await expect(evidence).toContainText('Page 4')
  await expect(evidence).toContainText('Figure 1')
  await page.screenshot({ path: testInfo.outputPath('saved-evidence.png') })
  await page.setViewportSize({ width: 430, height: 860 })
  await expect.poll(() => page.locator('dialog').evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true)
  await page.screenshot({ path: testInfo.outputPath('saved-evidence-mobile.png') })
})

test('backdrop closes the panel without losing an unsaved JSON draft', async ({ page }) => {
  await page.route('**/api/**', route => route.fulfill({ json: data() }))
  await page.goto(url)
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Engineering configuration' })
  await expect(dialog).toBeVisible()
  const bounds = await dialog.boundingBox()
  await page.mouse.click(bounds.x + bounds.width - 5, bounds.y + bounds.height - 5)
  await expect(dialog).toBeVisible()
  await page.getByRole('tab', { name: 'Review & files', exact: true }).click()
  await page.getByText('Versioned configuration JSON', { exact: true }).click()
  const input = page.getByRole('textbox', { name: 'Configuration JSON' })
  const draft = '{"notes":["unsaved parameter change"]}'
  await input.fill(draft)
  await page.mouse.click(10, 10)
  await expect(dialog).toBeHidden()
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await expect(input).toHaveValue(draft)
})


test('teaching inlet schedule keeps its edited value and base revision in the existing configuration recovery store', async ({ page }) => {
  const form = { ...starterBoxForm(), profile: 'pimpleFoam-v2206', inletMode: 'ramp_parabolic',
    inletSchedule: [[0, 0], [0.01, 0], [0.02, 0.02], [0.04, 0.02]], endTime: 0.04 }
  const configuration = boxConfiguration(form)
  const writes = []
  await page.route('**/api/**', route => {
    if (route.request().method() !== 'GET') writes.push(route.request().url())
    return route.fulfill({ json: { case_id: 'a', revision: 'inlet-r1', configuration,
      preparation: { status: 'not_prepared' } } })
  })
  await page.goto(url)
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await page.getByRole('tab', { name: 'Boundaries', exact: true }).click()
  await page.getByLabel('Mean Ux').nth(2).fill('0.035')
  await expect.poll(() => page.evaluate(() => window.w.dirty)).toBe(true)
  const stored = await page.evaluate(() => JSON.parse(sessionStorage.getItem('ofw:configuration-draft:v1:a')))
  expect(stored.baseRevision).toBe('inlet-r1')
  expect(JSON.parse(stored.text).inlet_function.time_values_s_mps[2]).toEqual([0.02, 0.035])
  await page.reload()
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await page.getByRole('tab', { name: 'Review & files', exact: true }).click()
  await page.getByText('Versioned configuration JSON', { exact: true }).click()
  const text = await page.getByRole('textbox', { name: 'Configuration JSON' }).inputValue()
  expect(JSON.parse(text).inlet_function.time_values_s_mps[2]).toEqual([0.02, 0.035])
  await expect(page.getByTestId('restored-configuration-draft')).toBeVisible()
  expect(writes).toEqual([])
  expect(await page.evaluate(() => Object.keys(sessionStorage).filter(key => key.startsWith('ofw:workflow-draft:v1:')))).toEqual([])
})


test('field-output preparation requires review of manually edited controlDict', async ({ page }) => {
  const configuration = { ...boxConfiguration({ ...starterBoxForm(), profile: 'pimpleFoam-v2206' }),
    field_output: { enabled: true, interval_steps: 25 } }
  const requests = []
  const hash = 'c'.repeat(64)
  await page.route('**/api/**', route => {
    const pathname = new URL(route.request().url()).pathname
    if (pathname.endsWith('/operations')) return route.fulfill({ json: { operations: [] } })
    if (pathname.endsWith('/preparation')) return route.fulfill({ json: { can_generate: true, findings: [], references: [] } })
    if (pathname.endsWith('/execute')) {
      const body = route.request().postDataJSON(); requests.push(body)
      if (!body.action.approved_overwrites) return route.fulfill({ status: 409, json: { detail: {
        code: 'native_input_conflict', message: 'Review the manually edited controlDict.',
        files: [{ name: 'system/controlDict', current_sha256: hash, diff: '-writeInterval 73;\n+writeInterval 25;' }],
      } } })
      return route.fulfill({ json: { status: 'not_executed', preview_id: 'cadence-review', request: body,
        changes: [{ name: 'system/controlDict', diff: '-writeInterval 73;\n+writeInterval 25;' }] } })
    }
    return route.fulfill({ json: { case_id: 'a', revision: 'r1', configuration, preparation: { status: 'stale' } } })
  })
  await page.goto(url)
  await page.getByRole('button', { name: 'Engineering draft', exact: true }).click()
  await page.getByRole('tab', { name: 'Review & files', exact: true }).click()
  await page.getByText('Native preparation', { exact: true }).click()
  await page.getByRole('button', { name: 'Assess saved inputs' }).click()
  await page.getByRole('button', { name: 'Preview native files' }).click()
  await expect(page.getByTestId('native-input-conflict')).toContainText('system/controlDict')
  await expect(page.getByRole('button', { name: 'Apply native files' })).toBeDisabled()
  await page.getByRole('button', { name: 'Keep external files' }).click()
  expect(requests).toHaveLength(1)
  await page.getByRole('button', { name: 'Preview native files' }).click()
  page.once('dialog', dialog => dialog.accept())
  await page.getByRole('button', { name: 'Preview confirmed replacement' }).click()
  await expect(page.getByRole('button', { name: 'Apply native files' })).toBeEnabled()
  expect(requests.at(-1).action.approved_overwrites).toEqual({ 'system/controlDict': hash })
  expect(requests.every(row => row.preview && row.action.kind === 'prepare_case')).toBe(true)
})

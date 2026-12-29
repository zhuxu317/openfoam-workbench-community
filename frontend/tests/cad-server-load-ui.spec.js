import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdtempSync, readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const artifacts = mkdtempSync(path.join(tmpdir(), 'ofw-cad-load-'))
const cover = readFileSync(new URL('../src/assets/template-covers/fm-cartons-tutorial.svg', import.meta.url))
let server, baseURL

// configFile:false keeps the dev-server /api proxy and PREPFOAM_* environment out of the
// fixture, so every backend call below is served by the routes in this file.
test.beforeAll(async () => {
  server = await createServer({
    configFile: false, root: frontend, cacheDir: path.join(artifacts, 'vite'),
    server: { host: '127.0.0.1', port: 0, watch: null },
    plugins: [vue(), {
      name: 'test-cad-load',
      configureServer(s) {
        s.middlewares.use('/__cad_load.html', (_req, res) => {
          res.setHeader('Content-Type', 'text/html')
          res.end('<html><head><meta name="viewport" content="width=device-width,initial-scale=1"></head><body><div id="app"></div><script type="module" src="/@id/virtual:cad-load"></script></body></html>')
        })
      },
      resolveId(id) { if (id === 'virtual:cad-load') return '\0virtual:cad-load' },
      load(id) {
        if (id !== '\0virtual:cad-load') return
        return `import {createApp} from 'vue'; import App from '/src/App.vue'; import '/src/style.css'; createApp(App).mount('#app');`
      },
    }],
  })
  await server.listen()
  baseURL = `http://127.0.0.1:${server.httpServer.address().port}`
})
test.afterAll(async () => { await server?.close() })

const ROOT = '/data/team/cad'
const CASES = [
  { name: 'rack_fire', path: `${ROOT}/cases/rack_fire`, modified_at: 300, openfoam_version: 'v2306', has_results: true, n_time_dirs: 12, bytes_on_disk: 2048 },
  { name: 'dam_break', path: `${ROOT}/cases/dam_break`, modified_at: 500, openfoam_version: 'v2206', has_results: false, n_time_dirs: 0, bytes_on_disk: 512 },
  { name: 'ventilation', path: '/data/shared/ventilation', modified_at: 100, has_results: true, n_time_dirs: 3, bytes_on_disk: 99 },
]

let writes, listFailures
async function openApp(page, { cases = CASES } = {}) {
  writes = []
  listFailures = 0
  page.on('pageerror', error => { throw error })
  page.on('request', request => {
    if (request.method() === 'GET') return
    if (/\/api\/codex-bridge\/ui\/(register|poll)$/.test(new URL(request.url()).pathname)) return
    writes.push(`${request.method()} ${new URL(request.url()).pathname}`)
  })
  // Playwright runs the most recently registered matching route first, so the generic
  // backend stub must be registered before the specific routes it would otherwise shadow.
  await page.route('**/api/**', route => route.fulfill({ json: {
    providers: [], materials: [], messages: [], references: [], mode: 'ephemeral', solvers: [], templates: [],
    cases: [], entries: [], user_entries: [], results: [], tutorials: [], source_available: false, issue: '',
  } }))
  await page.route('**/api/freecad/import-server/list**', route => route.fulfill({ json: {
    path: '', parent: null, roots: [ROOT], directories: [], files: [], truncated: false,
  } }))
  await page.route('**/api/case/list', route => {
    if (listFailures > 0) { listFailures--; return route.fulfill({ status: 500, json: { detail: 'Case list unavailable' } }) }
    return route.fulfill({ json: { cases } })
  })
  await page.route('**/cover.png', route => route.fulfill({ body: cover, contentType: 'image/svg+xml' }))
  await page.goto(`${baseURL}/__cad_load.html`)
  await expect(page.locator('.schematic-window')).toBeVisible()
}

test('Unsupported native inputs stay read-only and repeated Escape returns to the filtered picker', async ({page}) => {
  const cases = [{ ...CASES[0], mesh_kind: 'blockMesh', native_browse: true }]
  await openApp(page, { cases })
  await page.route('**/api/case/native-preview**', route => {
    const query = new URL(route.request().url()).searchParams
    const entry = query.get('entry')
    const result = query.has('check_mesh') ? { browse_first: true } :
      !entry ? {entries: [{name:'system', directory:true}]} :
      entry === 'system' ? {entries: [{name:'blockMeshDict.m4',directory:false}]} : {text:'vertices ($point)'}
    return route.fulfill({ json: result })
  })
  await openLoadCase(page)
  for (let i=0; i<4; i++) {
    await page.getByRole('button', {name:'Open rack_fire',exact:true}).click()
    const reader = page.getByTestId('native-case-browser')
    await reader.getByRole('button', {name:'system',exact:true}).click()
    await reader.getByRole('button', {name:'blockMeshDict.m4'}).click()
    await expect(reader.locator('pre')).toHaveText('vertices ($point)')
    await page.keyboard.press('Escape')
    await expect(page.getByTestId('load-case-title')).toBeVisible()
  }
  expect(writes).toEqual([])
})

async function openCadDialog(page) {
  await page.getByTestId('home-import-cad').click()
  await expect(page.getByRole('heading', { name: 'Import CAD as new Case' })).toBeVisible()
}

async function openLoadCase(page) {
  await page.getByTestId('home-load-case').click()
  await expect(page.getByTestId('load-case-title')).toBeVisible()
}

test('Load case searches, sorts by modified, and keeps detail behind the row', async ({ page }) => {
  await openApp(page)
  await openLoadCase(page)
  const rows = page.getByTestId('case-row')
  await expect(rows).toHaveCount(3)
  await expect(rows.nth(0)).toContainText('dam_break')
  await expect(rows.nth(1)).toContainText('rack_fire')
  await expect(rows.nth(2)).toContainText('ventilation')
  await expect(page.getByRole('columnheader', { name: 'Status' })).toHaveCount(0)
  await expect(rows.getByText(/results available|^setup$/i)).toHaveCount(0)
  await expect(rows.nth(0)).toContainText('v2206')
  await expect(rows.nth(1)).toContainText('v2306')
  await expect(rows.nth(2)).toContainText('Version unrecorded')

  await rows.nth(1).getByRole('button').first().click()
  await expect(page.getByTestId('case-details')).toContainText('/data/team/cad/cases/rack_fire')
  await expect(page.getByTestId('case-details')).toContainText('12')
  await expect(page.getByTestId('case-details')).toContainText('2.0 KB')

  await page.getByLabel('Search cases').fill('vent')
  await expect(rows).toHaveCount(1)
  await expect(rows.nth(0)).toContainText('ventilation')
  await page.getByLabel('Search cases').fill('dam')
  await expect(page.getByTestId('no-matches')).toBeHidden()
  await expect(rows).toHaveCount(1)
  await page.getByLabel('Search cases').fill('zzz')
  await expect(page.getByTestId('no-matches')).toBeVisible()
  await page.getByRole('button', { name: 'Clear search' }).click()
  await expect(rows).toHaveCount(3)
  expect(writes).toEqual([])
})

test('Load case combines the keyboard version filter with name and path search and opens the matching Case', async ({ page }) => {
  const foundation = { ...CASES[1], path: '/data/shared/foundation/dam_break', openfoam_version: '13' }
  await openApp(page, { cases: [...CASES, foundation] })
  await openLoadCase(page)
  const dialog = page.getByRole('dialog', { name: 'Load case' })
  const rows = dialog.getByTestId('case-row')
  const search = dialog.getByRole('searchbox', { name: 'Search cases' })
  const version = dialog.getByRole('combobox', { name: 'OpenFOAM version' })
  await expect(rows).toHaveCount(4)
  await expect(version).toHaveValue('')
  await expect(search).toBeFocused()
  await page.keyboard.press('Tab')
  await expect(version).toBeFocused()
  await page.keyboard.press('v')
  await expect(version).toHaveValue('v2306')
  await expect(rows).toHaveCount(1)
  await expect(rows.first()).toContainText('rack_fire')

  await version.selectOption('unrecorded')
  await expect(rows).toHaveCount(1)
  await expect(rows.first()).toContainText('ventilation')
  await search.fill('rack_fire')
  await expect(dialog.getByTestId('no-matches')).toContainText('No cases match these filters.')
  await dialog.getByRole('button', { name: 'Clear filters' }).click()
  await expect(search).toBeFocused()
  await expect(rows).toHaveCount(4)

  await search.fill('dam_break')
  await expect(rows).toHaveCount(2)
  await version.selectOption({ label: 'Foundation 13' })
  await expect(rows).toHaveCount(1)
  await search.fill('/shared/foundation')
  await expect(rows).toHaveCount(1)
  expect(writes).toEqual([])

  const loads = []
  await page.route('**/api/case/load', route => {
    loads.push(route.request().postDataJSON())
    return route.fulfill({ json: {
      case_name: foundation.name, has_mesh: false,
      workflow_patch: { geometry: {
        case_name: foundation.name, case_path: foundation.path, success: true, mesh_kind: 'blockMesh',
        domain: [10, 7, 3], params: { source: 'openfoam-blockmesh', modules: [] },
      } },
    } })
  })
  await rows.first().getByRole('button', { name: 'Open dam_break' }).press('Enter')
  await expect(dialog).toBeHidden()
  expect(loads).toEqual([{ case_path: foundation.path }])
})

test('Load case uses Chinese version labels and Escape returns focus to the opener', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('ofw:ui-language:v1', 'zh-CN'))
  await openApp(page)
  await openLoadCase(page)
  const dialog = page.getByRole('dialog', { name: '加载算例' })
  const version = dialog.getByRole('combobox', { name: 'OpenFOAM 版本' })
  await expect(version.locator('option').first()).toHaveText('全部版本')
  await version.selectOption({ label: '版本未记录' })
  await expect(dialog.getByTestId('case-row')).toHaveCount(1)
  await expect(dialog.getByTestId('case-row')).toContainText('版本未记录')
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await expect(page.getByTestId('home-load-case')).toBeFocused()
})

test('Load case shows loading, empty, failure with retry, and drops the tutorial row', async ({ page }) => {
  await openApp(page, { cases: [] })
  await page.route('**/api/case/list', route => route.fulfill({ status: 500, json: { detail: 'Case list unavailable' } }))
  await openLoadCase(page)
  await expect(page.getByRole('alert')).toContainText('Case list unavailable')
  await expect(page.getByRole('button', { name: 'Retry' })).toBeVisible()
  await page.route('**/api/case/list', route => route.fulfill({ json: { cases: CASES } }))
  await page.getByRole('button', { name: 'Retry' }).click()
  await expect(page.getByTestId('case-row')).toHaveCount(3)

  await expect(page.getByLabel('Laminar channel tutorial')).toHaveCount(0)
  await expect(page.getByTestId('channel-teaching-create')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'New case' })).toHaveAttribute('aria-expanded', 'false')
  await expect(page.getByLabel('New Case name')).toHaveCount(0)
  await page.getByRole('button', { name: 'New case' }).click()
  await expect(page.getByLabel('New Case name')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Import archive…' })).toBeVisible()
})

test('Load case delete stays behind a per-row menu and an explicit confirmation', async ({ page }) => {
  await openApp(page)
  let accept = false
  let confirmations = 0
  const deletes = []
  // One handler only: a second listener would try to accept an already-dismissed dialog.
  page.on('dialog', async dialog => {
    confirmations++
    if (accept) await dialog.accept()
    else await dialog.dismiss()
  })
  page.on('request', request => { if (request.method() === 'DELETE') deletes.push(new URL(request.url()).searchParams.get('case_path')) })
  await openLoadCase(page)
  await expect(page.getByRole('button', { name: 'Delete case' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Actions for rack_fire' }).click()
  await expect(page.getByRole('button', { name: 'Delete case' })).toBeVisible()

  await page.getByRole('button', { name: 'Delete case' }).click()
  expect(confirmations).toBe(1)
  await expect(page.getByTestId('case-row')).toHaveCount(3)
  expect(deletes).toEqual([])

  accept = true
  await page.getByRole('button', { name: 'Actions for rack_fire' }).click()
  await page.getByRole('button', { name: 'Delete case' }).click()
  await expect(page.getByTestId('case-row')).toHaveCount(2)
  expect(deletes).toEqual(['/data/team/cad/cases/rack_fire'])
})

test('Manage mode bulk delete only covers rows still shown by search and version', async ({ page }) => {
  await openApp(page)
  await openLoadCase(page)
  await page.getByRole('button', { name: 'Manage' }).click()
  await page.getByRole('checkbox', { name: 'Select dam_break' }).check()
  await page.getByRole('checkbox', { name: 'Select ventilation' }).check()
  await page.getByRole('checkbox', { name: 'Select rack_fire' }).check()
  await expect(page.getByText('3 selected')).toBeVisible()

  await page.getByLabel('Search cases').fill(ROOT)
  await expect(page.getByText('2 selected')).toBeVisible()
  await page.getByRole('combobox', { name: 'OpenFOAM version' }).selectOption('v2206')
  await expect(page.getByText('1 selected')).toBeVisible()
  await expect(page.getByRole('checkbox', { name: 'Select rack_fire' })).toHaveCount(0)

  const deletes = []
  page.on('request', request => { if (request.method() === 'DELETE') deletes.push(new URL(request.url()).searchParams.get('case_path')) })
  page.on('dialog', dialog => dialog.accept())
  await page.getByRole('button', { name: 'Delete selected' }).click()
  await expect(page.getByTestId('case-row')).toHaveCount(0)
  expect(deletes).toEqual(['/data/team/cad/cases/dam_break'])
})

test('Load case fits desktop and 320px without horizontal scrolling', async ({ page }) => {
  const long = {
    name: 'teaching_backward_facing_step_v2206_copy_test_with_a_long_case_name',
    path: `${ROOT}/cases/teaching_backward_facing_step_v2206_copy_test_with_a_long_case_name`,
    modified_at: 400, has_results: false, n_time_dirs: 1, bytes_on_disk: 4096,
  }
  await openApp(page, { cases: [...CASES, long] })
  await openLoadCase(page)
  const dialog = page.getByRole('dialog', { name: 'Load case' })
  for (const width of [1000, 1600, 320]) {
    await page.setViewportSize({ width, height: 900 })
    await expect(page.getByTestId('case-row').first()).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)

    const longRow = page.getByTestId('case-row').filter({ hasText: long.name })
    const nameCell = longRow.getByTestId('case-name-cell')
    const nameButton = longRow.getByTestId('case-name')
    const [cell, button] = await Promise.all([nameCell.boundingBox(), nameButton.boundingBox()])
    expect(button.x + button.width).toBeLessThanOrEqual(cell.x + cell.width + 0.5)
    expect(button.width).toBeLessThanOrEqual(cell.width + 0.5)
    await expect(nameButton).toHaveAttribute('title', long.name)
    const spans = await nameButton.evaluate(el => Array.from(el.querySelectorAll('span')).map(span => span.scrollWidth > span.clientWidth))
    expect(spans.some(Boolean)).toBe(true)
    await page.screenshot({ path: path.join(artifacts, `load-${width}.png`) })
  }
  const [search, version] = await Promise.all([
    dialog.getByRole('searchbox').boundingBox(),
    dialog.getByRole('combobox').boundingBox(),
  ])
  expect(Math.abs(search.y - version.y)).toBeLessThan(1)
  await dialog.getByTestId('case-name').first().press('Enter')
  await expect(dialog.getByTestId('case-details')).toContainText('Modified')
  await expect(dialog.getByTestId('case-details')).toContainText('Time directories')
  const table = dialog.getByRole('table')
  await expect.poll(() => table.evaluate(el => el.parentElement.scrollWidth - el.parentElement.clientWidth)).toBe(0)
  await dialog.getByRole('button', { name: 'Actions for dam_break' }).click()
  await expect(dialog.getByRole('button', { name: 'Delete case' })).toBeVisible()
})

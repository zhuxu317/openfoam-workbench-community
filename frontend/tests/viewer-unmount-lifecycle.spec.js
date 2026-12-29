import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const artifacts = mkdtempSync(path.join(tmpdir(), 'ofw-viewer-unmount-'))
let server, baseURL

// configFile:false keeps the dev-server /api proxy and PREPFOAM_* environment out of the
// fixture, so every backend call below is served by the routes in this file.
test.beforeAll(async () => {
  server = await createServer({
    configFile: false, root: frontend, cacheDir: path.join(artifacts, 'vite'),
    server: { host: '127.0.0.1', port: 0, watch: null },
    plugins: [vue(), {
      name: 'test-viewer-unmount',
      configureServer(s) {
        s.middlewares.use('/__viewer.html', (_req, res) => {
          res.setHeader('Content-Type', 'text/html')
          res.end('<html><head><meta name="viewport" content="width=device-width,initial-scale=1"></head><body><div id="app"></div><script type="module" src="/@id/virtual:viewer"></script></body></html>')
        })
      },
      resolveId(id) { if (id === 'virtual:viewer') return '\0virtual:viewer' },
      load(id) {
        if (id !== '\0virtual:viewer') return
        return `import {createApp} from 'vue'; import App from '/src/App.vue'; import '/src/style.css'; createApp(App).mount('#app');`
      },
    }],
  })
  await server.listen()
  baseURL = `http://127.0.0.1:${server.httpServer.address().port}`
})
test.afterAll(async () => { await server?.close() })

const CASE_NAME = 'lifecycle_case'
const CASE_PATH = '/data/isolated/lifecycle_case'
const RUNS = { runs: [{ id: 'run-1', label: 'isolated', cases: [{ id: 'case-1', label: CASE_NAME, variants: [] }] }] }

// `defer` holds the runs response open so it lands *after* the viewer has unmounted,
// which is the ordering that used to crash the mounted hook.
async function openWithDeferredRuns(page) {
  const state = { pageErrors: [], consoleErrors: [], pending: [], releases: [] }
  page.on('pageerror', error => state.pageErrors.push(error.message))
  page.on('console', message => { if (message.type() === 'error') state.consoleErrors.push(message.text()) })

  await page.route('**/api/**', route => route.fulfill({ json: {
    providers: [], materials: [], messages: [], references: [], mode: 'ephemeral', solvers: [], templates: [],
    cases: [], entries: [], user_entries: [], results: [], tutorials: [], source_available: false, issue: '',
  } }))
  await page.route('**/api/case/list', route => route.fulfill({ json: { cases: [
    { name: CASE_NAME, path: CASE_PATH, modified_at: 100, has_results: false, n_time_dirs: 0, bytes_on_disk: 0 },
  ] } }))
  await page.route('**/api/case/load', route => route.fulfill({ json: {
    case_name: CASE_NAME, has_mesh: false, has_results: false, n_time_dirs: 0, bytes_on_disk: 0, schema_version: '1',
    workflow_patch: { caseStatus: { has_mesh: false, has_results: false }, geometry: { case_path: CASE_PATH, case_name: CASE_NAME, success: true, mesh_kind: 'blockMesh',
      domain: [10, 7, 3], params: { source: 'openfoam-blockmesh', dimensionality: { dimensionality: 3 }, modules: [] } } },
  } }))
  await page.route('**/api/results/runs**', async route => {
    state.pending.push(route)
    await new Promise(resolve => state.releases.push(resolve))
    await route.fulfill({ json: RUNS })
  })
  await page.route('**/api/mesh/inventory**', route => route.fulfill({ json: { patches: [], diagnostics: {} } }))
  await page.route('**/api/results/inventory**', route => route.fulfill({ json: { region: 'region0', available_regions: ['region0'], snapshots: [], boundary_patches: [] } }))

  await page.route('**/api/codex-bridge/binding**', route => route.fulfill({ json: {
    case_id: 'lifecycle', case_path: CASE_PATH, name: CASE_NAME, revision: 'a'.repeat(64), case_status: {},
  } }))
  return state
}

async function loadCase(page) {
  // Project opens cases into the schematic. The Results viewer is now lazy
  // and mounts only in the solver workspace after Results is requested.
  await page.goto(`${baseURL}/__viewer.html?workspace=foam-generic&case_path=${encodeURIComponent(CASE_PATH)}#cell=Geometry`)
  await page.getByRole('button', { name: 'results', exact: true }).click()
}

async function browseTemplates(page) {
  await page.getByRole('button', { name: '← Templates' }).click()
  await expect(page.getByRole('dialog', { name: 'Templates', exact: true })).toBeVisible()
}
async function closeTemplates(page) {
  await page.getByRole('button', { name: 'Close Templates', exact: true }).click()
  await expect(page.getByRole('button', { name: '← Templates' })).toBeVisible()
}

test('template browsing retains the Case and tolerates a late results response', async ({ page }) => {
  const state = await openWithDeferredRuns(page)
  await loadCase(page)
  await expect.poll(() => state.pending.length).toBeGreaterThan(0)
  await browseTemplates(page)
  await expect(page.getByTestId('project-template-blank')).toBeVisible()
  for (const release of state.releases) release()
  await closeTemplates(page)
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toBeEnabled()
  expect(state.pageErrors).toEqual([])
  expect(state.consoleErrors.filter(text => /addEventListener|__sfc__|Vue error/i.test(text))).toEqual([])
})

test('Case reload unmounts the previous viewer safely while its results request is pending', async ({ page }) => {
  const state = await openWithDeferredRuns(page)
  await loadCase(page)
  await expect.poll(() => state.pending.length).toBeGreaterThan(0)
  await browseTemplates(page)
  await closeTemplates(page)
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  await page.getByRole('button', { name: `Open ${CASE_NAME}`, exact: true }).click()
  await page.getByRole('button', { name: 'results', exact: true }).click()
  await expect.poll(() => state.pending.length).toBeGreaterThan(1)
  for (const release of state.releases) release()
  const resultsMode = page.getByRole('button', { name: 'results', exact: true })
  await resultsMode.click()
  await expect(resultsMode).toHaveAttribute('aria-pressed', 'true')
  const viewport = page.getByRole('region', { name: 'Viewport' })
  await expect(viewport.getByText(/Waiting for the first saved result|No results available for this case/)).toBeVisible()
  const meshMode = page.getByRole('button', { name: 'mesh', exact: true })
  await meshMode.click()
  await expect(meshMode).toHaveAttribute('aria-pressed', 'true')
  await expect(viewport.getByTestId('no-mesh-state')).toBeVisible()
  expect(state.pageErrors).toEqual([])
})

test('a deferred mesh inventory can complete while Templates is open without clearing the Case', async ({ page }) => {
  const state = await openWithDeferredRuns(page)
  const meshReleases = []
  await page.route('**/api/results/mesh_preview_cache**', async route => {
    meshReleases.push(() => route.fulfill({ json: { patches: [], patch_catalog: [] } }))
  })
  await page.route('**/api/case/load', route => route.fulfill({ json: {
    case_name: CASE_NAME, has_mesh: true, has_results: false, n_time_dirs: 0, bytes_on_disk: 0, schema_version: '1',
    workflow_patch: { caseStatus: { has_mesh: true, has_results: false }, geometry: { case_path: CASE_PATH, case_name: CASE_NAME, success: true, mesh_kind: 'snappyHexMesh',
      domain: [10, 7, 3], params: { source: 'openscad', modules: [] } } },
  } }))
  await loadCase(page)
  await page.getByRole('button', { name: 'mesh', exact: true }).click()
  await expect.poll(() => meshReleases.length).toBeGreaterThan(0)
  await browseTemplates(page)
  for (const release of state.releases) release()
  for (const release of meshReleases) release()
  await closeTemplates(page)
  await expect(page.getByRole('button', { name: 'mesh', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toBeEnabled()
  expect(state.pageErrors).toEqual([])
})

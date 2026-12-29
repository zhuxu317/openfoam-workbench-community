import { expect, test } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const artifacts = mkdtempSync(path.join(tmpdir(), 'ofw-geometry-references-'))
let server, url
test.beforeAll(async () => {
  server = await createServer({ configFile: false,
    root: path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..'),
    cacheDir: path.join(artifacts, 'cache'), server: { host: '127.0.0.1', port: 0, watch: null },
    plugins: [vue(), {
      name: 'reference-test',
      resolveId: id => id === 'virtual:references' ? '\0virtual:references' : null,
      configureServer(s) {
        s.middlewares.use('/__references', (_req, res) => {
          res.setHeader('Content-Type', 'text/html')
          res.end('<meta name="viewport" content="width=device-width,initial-scale=1"><script type="module" src="/@id/virtual:references"></script>')
        })
      },
      load(id) {
        if (id === '\0virtual:references') return `import {createApp,h,reactive} from 'vue';
          import Viewport from '/src/components/Viewport.vue';
          import Viewer from '/src/components/ThreeViewport.vue'; import '/src/style.css';
          window.referenceComponents={createApp,h,reactive,Viewport,Viewer};`
      },
    }],
  })
  await server.listen()
  url = `http://127.0.0.1:${server.httpServer.address().port}/__references`
})
test.afterAll(async () => { await server?.close() })

test('Geometry parameter remains clickable after leaving Properties; menus preserve semantic identity', async ({ page }) => {
  const errors = [], writes = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/**', route => {
    if (route.request().method() !== 'GET') writes.push(new URL(route.request().url()).pathname)
    return route.fulfill({ json: { cases: [], items: [], templates: [], providers: [], messages: [] } })
  })
  await page.goto(url)
  await expect.poll(() => page.evaluate(() => Boolean(window.referenceComponents))).toBe(true)
  await page.evaluate(() => {
    const { createApp, h, reactive, Viewport } = window.referenceComponents
    const state = reactive({ hover: '', events: [], workflow: {
      caseName: 'parameter-fixture', geometry: { case_path: '/fixture/parameter', domain: [2, 2, 2],
        params: { source: 'openscad', geometry_parameters: [{ name: 'BOX_X', value: 1 }],
          modules: [{ name: 'Box', entity_id: 'box-stable', label: 'Box', bbox_min: [0, 0, 0], bbox_max: [1, 1, 1],
            primitives: [{ kind: 'cube', size: [1, 1, 1], matrix: [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1] }] }] } },
      monitors: {}, initial: {}, suppression: {},
    } })
    const host = document.createElement('div')
    host.id = 'reference-fixture'
    host.style.cssText = 'position:fixed;inset:0;display:flex;background:white;z-index:100'
    document.body.append(host)
    createApp({ render: () => h(Viewport, { workflow: state.workflow, currentNode: 'geom_params', hoverParam: state.hover,
      caseScopeKey: state.workflow.geometry.case_path, onReference: ref => state.events.push(ref) }) }).mount(host)
    window.referenceFixture = state
  })
  const host = page.locator('#reference-fixture')
  await expect(host.locator('canvas').first()).toBeVisible()
  await page.evaluate(() => { window.referenceFixture.hover = 'BOX_X' })
  const label = host.getByRole('button', { name: 'Reference Carton width', exact: true })
  await expect(label).toBeVisible()
  await page.evaluate(() => { window.referenceFixture.hover = '' })
  await expect(label).toBeVisible()
  await label.click()
  await expect(label).toHaveAttribute('aria-pressed', 'true')
  await expect(host.getByTestId('geometry-parameter-dimension')).toHaveClass(/border-amber-600/)
  expect(await page.evaluate(() => window.referenceFixture.events)).toEqual([])
  await label.dblclick()
  expect(await page.evaluate(() => window.referenceFixture.events.at(-1).reference))
    .toMatchObject({ kind: 'dimension', id: 'BOX_X', value: 1, unit: 'm' })
  await label.click({ button: 'right' })
  await page.getByRole('button', { name: 'AI suggestion', exact: true }).click()
  expect(await page.evaluate(() => window.referenceFixture.events.at(-1).target)).toBe('suggestion')
  await label.click({ button: 'right' })
  await page.mouse.click(10, 10)
  await expect(page.getByRole('menu', { name: 'Dimension reference' })).toHaveCount(0)
  await page.screenshot({ path: path.join(artifacts, 'selected-dimension.png') })
  await page.evaluate(() => { window.referenceFixture.workflow.geometry.case_path = '/fixture/other' })
  await expect(label).toHaveCount(0)
  // Viewport mounts existing preview/result children; their cache requests are mocked.
  expect(writes.filter(path => !['/api/results/mesh_preview_cache', '/api/results/vtk'].includes(path))).toEqual([])
  expect(errors).toEqual([])
})

test('native Three geometry annotations preserve declared units and support keyboard reference', async ({ page }) => {
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/**', route => route.fulfill({ json: { cases: [], templates: [], providers: [], messages: [] } }))
  await page.goto(url)
  await expect.poll(() => page.evaluate(() => Boolean(window.referenceComponents))).toBe(true)
  await page.evaluate(() => {
    const { createApp, h, reactive, Viewer } = window.referenceComponents
    const s = reactive({ hover: '', events: [] }); window.nativeRef = s
    const host = document.createElement('div'); host.id = 'native-reference'
    host.style.cssText = 'position:fixed;inset:0;background:white;z-index:100'
    document.body.append(host)
    createApp({ render: () => h(Viewer, { hoverParam: s.hover,
      meshData: { bounds: { min: [0, 0, 0], max: [1, 1, 1] }, patches: [{ name: 'Panel', color: [0.2, 0.4, 0.5], vertices: [0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0], indices: [0, 1, 2, 0, 2, 3] }] },
      paramAnnotations: [{ param: 'span', label: 'Span', kind: 'dimension', value: 1000, unit_str: ' mm', p0: [0, 0, 0], p1: [1, 0, 0], offset_dir: [0, 0, 1], offset: 0.1 }],
      onReference: ref => s.events.push(ref),
    }) }).mount(host)
  })
  await page.evaluate(() => { window.nativeRef.hover = 'span' })
  const label = page.locator('#native-reference').getByRole('button', { name: 'Reference Span', exact: true })
  await expect(label).toBeVisible()
  await label.click()
  await expect(label).toHaveAttribute('aria-pressed', 'true')
  expect(await page.evaluate(() => window.nativeRef.events)).toEqual([])
  await label.focus()
  await page.keyboard.press('Enter')
  expect(await page.evaluate(() => window.nativeRef.events.at(-1).reference)).toMatchObject({ id: 'span', value: 1000, unit: 'mm' })
  expect(errors).toEqual([])
})

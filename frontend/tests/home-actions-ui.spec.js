import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdtempSync, readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const artifacts = mkdtempSync(path.join(tmpdir(), 'ofw-home-actions-'))
const cover = readFileSync(new URL('../src/assets/template-covers/fm-cartons-tutorial.svg', import.meta.url))
let server, baseURL

// configFile:false keeps the dev-server /api proxy and PREPFOAM_* environment out
// of the fixture, so every backend call below is served by the routes in this file.
test.beforeAll(async () => {
  server = await createServer({
    configFile: false, root: frontend, cacheDir: path.join(artifacts, 'vite'),
    server: { host: '127.0.0.1', port: 0, watch: null },
    plugins: [vue(), {
      name: 'test-home-actions',
      configureServer(s) {
        s.middlewares.use('/__home_app.html', (_req, res) => {
          res.setHeader('Content-Type', 'text/html')
          res.end('<html><head><meta name="viewport" content="width=device-width,initial-scale=1"></head><body><div id="app"></div><script type="module" src="/@id/virtual:home-app"></script></body></html>')
        })
      },
      resolveId(id) { if (id === 'virtual:home-app') return '\0virtual:home-app' },
      load(id) {
        if (id !== '\0virtual:home-app') return
        return `import {createApp} from 'vue'; import App from '/src/App.vue'; import '/src/style.css'; createApp(App).mount('#app');`
      },
    }],
  })
  await server.listen()
  baseURL = `http://127.0.0.1:${server.httpServer.address().port}`
})
test.afterAll(async () => { await server?.close() })

const AI_TEMPLATE = { key: 'ai_freeform', name: 'AI Freeform', kind: 'ai_freeform', params: {}, thumbnail_url: '', caption: 'Text, images, PDFs or OpenSCAD.' }
const EXAMPLE = { key: 'image-example', name: 'Existing Image Example', kind: 'openfoam_tutorial', solver: 'fireFoam', category: 'Fire', case_path: '/server/example', params: {}, thumbnail_url: '/cover.png', caption: 'Retained example' }

let writes
async function openHome(page, { templates = [AI_TEMPLATE, EXAMPLE] } = {}) {
  writes = []
  page.on('pageerror', error => { throw error })
  page.on('request', request => {
    if (request.method() === 'GET') return
    // The Codex UI bridge registers and polls on every load; that is ambient
    // session traffic, not a Case creation/import/upload/job write.
    if (/\/api\/codex-bridge\/ui\/(register|poll)$/.test(new URL(request.url()).pathname)) return
    writes.push(`${request.method()} ${new URL(request.url()).pathname}`)
  })
  // Playwright runs the most recently registered matching route first, so the
  // generic backend stub has to go on before the catalog routes it would shadow.
  await page.route('**/api/**', route => route.fulfill({ json: {
    providers: [], materials: [], messages: [], references: [], mode: 'ephemeral', solvers: [], templates: [],
    cases: [], entries: [], user_entries: [], results: [], tutorials: [], source_available: false, issue: '',
  } }))
  await page.route('**/api/case/gallery', route => route.fulfill({ json: { user_entries: [], builtin_entries: [] } }))
  await page.route('**/api/geometry/templates', route => route.fulfill({ json: { templates } }))
  await page.route('**/cover.png', route => route.fulfill({ body: cover, contentType: 'image/svg+xml' }))
  await page.goto(`${baseURL}/__home_app.html`)
  await expect(page.locator('.schematic-window')).toBeVisible()
}

test('Project is the default entry and Templates retains examples, filters and covers', async ({ page }) => {
  await openHome(page)
  await expect(page.getByTestId('project-empty-state')).toBeVisible()
  await expect(page.locator('.system-card')).toHaveCount(0)
  await expect(page.locator('.connection-path')).toHaveCount(0)
  await expect(page.getByRole('navigation', { name: 'Project systems' }).getByRole('button', { name: 'Browse all solvers', exact: true })).toBeVisible()
  const actions = page.locator('.schematic-topbar')
  for (const name of ['Templates', 'Load Case']) {
    await expect(actions.getByRole('button', { name, exact: true })).toBeVisible()
  }
  await expect(actions.getByRole('button', { name: 'Import CAD', exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: 'Templates', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Example Cases', exact: true })).toBeVisible()
  await expect(page.getByTestId('example-case-filters').locator('select')).toHaveCount(4)
  const card = page.getByTestId('example-case-card').first()
  await expect.poll(() => card.locator('img').evaluate(img => img.naturalWidth)).toBeGreaterThan(0)
  for (const width of [1000, 1600]) {
    await page.setViewportSize({ width, height: 1000 })
    await expect(page.getByTestId('project-template-backward-step-teaching')).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
    await page.screenshot({ path: path.join(artifacts, `project-templates-${width}.png`), fullPage: true })
  }
  await page.getByRole('button', { name: 'Close Templates', exact: true }).click()
  await expect(page.locator('.schematic-window')).toBeVisible()
  expect(writes).toEqual([])
})

test('settings templates remain available with or without a server catalog', async ({ page }) => {
  for (const templates of [[AI_TEMPLATE, EXAMPLE], []]) {
    await openHome(page, { templates })
    await page.getByRole('button', { name: 'Templates', exact: true }).click()
    await expect(page.getByTestId('project-template-blank')).toBeVisible()
    await expect(page.getByTestId('project-template-channel-teaching')).toBeVisible()
    await expect(page.getByTestId('project-template-backward-step-teaching')).toBeVisible()
    await page.getByRole('button', { name: 'Close Templates', exact: true }).click()
    expect(writes).toEqual([])
  }
})

test('old unbound layout defaults cannot populate an empty Project after reload', async ({ page }) => {
  await openHome(page)
  await page.evaluate(() => localStorage.setItem('ofw:schematic:v2:unbound', JSON.stringify({
    positions: { geometry: [20, 20], simplefoam: [50, 20] },
    connections: [{ source: 'geometry-out', target: 'simplefoam-geometry-in' }],
  })))
  await page.reload()
  await expect(page.getByTestId('project-empty-state')).toBeVisible()
  await expect(page.locator('.system-card')).toHaveCount(0)
  await expect(page.locator('.connection-path')).toHaveCount(0)
  await page.getByTestId('project-empty-state').getByRole('button', { name: 'Choose template', exact: true }).click()
  await expect(page.getByTestId('project-template-blank')).toBeVisible()
  expect(writes).toEqual([])
})

test('Load Case and unbound Geometry choose an independent Case without writing inputs', async ({ page }) => {
  await openHome(page)
  await page.getByTestId('home-load-case').click()
  await expect(page.getByTestId('load-case-title')).toBeVisible()
  await page.getByRole('button', { name: 'Close Load Case' }).click()
  await page.getByRole('navigation', { name: 'Project Systems' }).getByRole('button', { name: 'Geometry', exact: true }).dblclick()
  await expect(page.getByRole('heading', { name: 'Example Cases', exact: true })).toBeVisible()
  expect(writes).toEqual([])
})

test('built-in chat and mode switch stay absent after reload and stored legacy preference', async ({page}) => {
  await openHome(page)
  for (const preference of ['copilot','codex']) {
    await page.evaluate(preference => localStorage.setItem('workbench:assistant-mode',preference), preference)
    await page.reload()
    await expect(page.getByTestId('assistant-mode-toggle')).toHaveCount(0)
    await expect(page.getByRole('textbox',{name:'Message to Co-Pilot'})).toHaveCount(0)
    await expect(page.getByRole('button',{name:'Open AI Co-Pilot'})).toHaveCount(0)
  }
  expect(writes).toEqual([])
})

test('a first visit can explore flow in either language without saving a Case', async ({ page }) => {
  await openHome(page, { templates: [] })
  const start = page.getByTestId('project-empty-state')
  const slider = start.getByRole('slider', { name: 'Inlet speed' })
  await expect(slider).toHaveValue('0.02')
  await slider.press('ArrowRight')
  await expect(start.locator('output')).toHaveText('0.60 L/min')
  await page.getByTestId('language-selector').first().selectOption('zh-CN')
  await page.setViewportSize({ width: 390, height: 720 })
  for (const name of ['求解器目录', '叶轮机械生成器', '外部 CAD']) {
    const shortcut = page.locator('.schematic-topbar').getByRole('button', { name, exact: true })
    await expect(shortcut).toBeInViewport({ ratio: 1 })
    await expect(shortcut).toHaveAttribute('title', name)
  }
  await expect(start.getByRole('slider', { name: '入口速度' })).toBeInViewport({ ratio: 1 })
  await expect(start.getByRole('button', { name: '选择模板' })).toBeInViewport({ ratio: 1 })
  await expect(start.getByRole('link')).toHaveAttribute('href', './demos.html?lang=zh-CN&speed=0.025#channel')
  await expect(start.locator('output')).toHaveText('0.60 L/min')
  expect(writes).toEqual([])
})

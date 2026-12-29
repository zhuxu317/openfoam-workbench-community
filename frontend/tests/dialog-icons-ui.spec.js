import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const artifacts = mkdtempSync(path.join(tmpdir(), 'ofw-dialog-icons-'))
const ROOT = '/data/team/cad'
let server, baseURL

test.beforeAll(async () => {
  server = await createServer({
    configFile: false, root: frontend, cacheDir: path.join(artifacts, 'vite'),
    server: { host: '127.0.0.1', port: 0, watch: null },
    plugins: [vue(), {
      name: 'test-dialog-icons',
      configureServer(s) {
        s.middlewares.use('/__icons.html', (_req, res) => {
          res.setHeader('Content-Type', 'text/html')
          res.end('<html><head><meta name="viewport" content="width=device-width,initial-scale=1"></head><body><div id="app"></div><script type="module" src="/@id/virtual:icons"></script></body></html>')
        })
      },
      resolveId(id) { if (id === 'virtual:icons') return '\0virtual:icons' },
      load(id) {
        if (id !== '\0virtual:icons') return
        return `import {createApp} from 'vue'; import App from '/src/App.vue'; import '/src/style.css'; createApp(App).mount('#app');`
      },
    }],
  })
  await server.listen()
  baseURL = `http://127.0.0.1:${server.httpServer.address().port}`
})
test.afterAll(async () => { await server?.close() })

const CASES = [
  { name: 'dam_break', path: `${ROOT}/cases/dam_break`, modified_at: 500, has_results: false, n_time_dirs: 0, bytes_on_disk: 512 },
  { name: 'rack_fire', path: `${ROOT}/cases/rack_fire`, modified_at: 300, has_results: true, n_time_dirs: 12, bytes_on_disk: 2048 },
]

let listDelay
async function openApp(page) {
  listDelay = 0
  await page.route('**/api/**', route => route.fulfill({ json: {
    providers: [], materials: [], messages: [], references: [], mode: 'ephemeral', solvers: [], templates: [],
    cases: [], entries: [], user_entries: [], results: [], tutorials: [], source_available: false, issue: '',
  } }))
  await page.route('**/api/case/list', async route => {
    if (listDelay) await new Promise(resolve => setTimeout(resolve, listDelay))
    return route.fulfill({ json: { cases: CASES } })
  })
  await page.route('**/api/freecad/import-server/list**', route => {
    const path = new URL(route.request().url()).searchParams.get('path') || ''
    if (path === '') return route.fulfill({ json: { path: '', parent: null, roots: [ROOT], directories: [{ name: 'cad', path: ROOT, kind: 'directory' }], files: [], truncated: false } })
    if (path === ROOT) return route.fulfill({ json: { path: ROOT, parent: null, roots: [ROOT], directories: [{ name: 'cases', path: `${ROOT}/cases`, kind: 'directory' }], files: [], truncated: false } })
    return route.fulfill({ json: { path: `${ROOT}/cases`, parent: ROOT, roots: [ROOT], directories: [], files: [{ name: 'part.step', path: `${ROOT}/cases/part.step`, kind: 'file', size_bytes: 1_000_000 }], truncated: false } })
  })
  await page.route('**/api/freecad/import-server/inspect', route => route.fulfill({ json: { path: `${ROOT}/cases/part.step`, name: 'part.step', extension: '.step', size_bytes: 1_000_000, receipt: 'r1' } }))
  await page.goto(`${baseURL}/__icons.html`)
  await expect(page.locator('.schematic-window')).toBeVisible()
}

const iconOnly = { hasSvg: true, name: 'Go' }

async function expectIconButton(locator, { name, title }) {
  await expect(locator).toBeVisible()
  await expect(locator).toHaveAttribute('aria-label', name)
  await expect(locator).toHaveAttribute('title', title)
  const svg = locator.locator('svg')
  await expect(svg).toHaveCount(1)
  await expect(svg).toHaveAttribute('aria-hidden', 'true')
  const box = await locator.boundingBox()
  expect(box.width).toBeGreaterThanOrEqual(28)
  expect(box.width).toBeLessThanOrEqual(34)
  expect(box.height).toBeGreaterThanOrEqual(28)
  expect(box.height).toBeLessThanOrEqual(34)
  const stroke = await svg.getAttribute('stroke-width')
  expect(Number(stroke)).toBe(2)
}

test('Load case uses icon-only Manage, Refresh and Close with accessible names', async ({ page }) => {
  await openApp(page)
  await page.getByTestId('home-load-case').click()
  await expect(page.getByTestId('load-case-title')).toBeVisible()
  await expectIconButton(page.getByRole('button', { name: 'Manage', exact: true }), { name: 'Manage', title: 'Manage' })
  await expectIconButton(page.getByRole('button', { name: 'Refresh', exact: true }), { name: 'Refresh', title: 'Refresh' })
  await expectIconButton(page.getByRole('button', { name: 'Close Load Case', exact: true }), { name: 'Close Load Case', title: 'Close Load Case' })
  await expect(page.getByRole('button', { name: 'Manage', exact: true })).toHaveAttribute('aria-pressed', 'false')

  // The text labels are gone, but the actions are still reachable by their icon names.
  await expect(page.getByRole('button', { name: 'Done', exact: true })).toHaveCount(0)
  await expect(page.getByText('refreshing…')).toHaveCount(0)
})

test('Manage toggles to a pressed Check icon and keeps bulk actions', async ({ page }) => {
  await openApp(page)
  await page.getByTestId('home-load-case').click()
  await page.getByRole('checkbox', { name: 'Select dam_break' }).count()
  const manage = page.getByRole('button', { name: 'Manage', exact: true })
  await manage.click()
  const done = page.getByRole('button', { name: 'Done', exact: true })
  await expect(done).toHaveAttribute('aria-pressed', 'true')
  await expectIconButton(done, { name: 'Done', title: 'Done' })
  await expect(page.getByRole('checkbox', { name: 'Select dam_break' })).toBeVisible()
  await done.click()
  await expect(page.getByRole('button', { name: 'Manage', exact: true })).toHaveAttribute('aria-pressed', 'false')
  await expect(page.getByRole('checkbox', { name: 'Select dam_break' })).toHaveCount(0)
})

test('Refresh is disabled and only spins while an actual refresh is running', async ({ page }) => {
  await openApp(page)
  listDelay = 1200
  await page.getByTestId('home-load-case').click()
  const refresh = page.getByRole('button', { name: 'Refresh', exact: true })
  await expect(refresh).toBeDisabled()
  const spinning = page.getByRole('button', { name: 'Refresh', exact: true }).locator('svg')
  await expect(spinning).toHaveClass(/animate-spin/)
  await expect(page.getByTestId('case-row')).toHaveCount(2)
  await expect(refresh).toBeEnabled()
  await expect(refresh.locator('svg')).not.toHaveClass(/animate-spin/)
})

test('row disclosure and overflow actions use chevrons and an overflow icon', async ({ page }) => {
  await openApp(page)
  await page.getByTestId('home-load-case').click()
  const row = page.getByTestId('case-row').first()
  const name = row.getByTestId('case-name')
  await expect(name).toHaveAttribute('aria-expanded', 'false')
  await name.click()
  await expect(name).toHaveAttribute('aria-expanded', 'true')
  await expect(page.getByTestId('case-details')).toContainText(CASES[0].path)

  const overflow = page.getByRole('button', { name: `Actions for ${CASES[0].name}` })
  await expectIconButton(overflow, { name: `Actions for ${CASES[0].name}`, title: `Actions for ${CASES[0].name}` })
  await expect(overflow.locator('svg')).toHaveCount(1)
})

test('Load case keeps text actions and fits 1000px with the icon header', async ({ page }) => {
  await openApp(page)
  await page.getByTestId('home-load-case').click()
  await expect(page.getByTestId('case-row').first()).toBeVisible()
  // Main actions keep their visible text.
  await expect(page.getByRole('button', { name: `Open ${CASES[0].name}` })).toBeVisible()
  await expect(page.getByRole('button', { name: 'New case' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Import archive…' })).toBeVisible()
  for (const width of [1000, 1600]) {
    await page.setViewportSize({ width, height: 900 })
    await expect(page.getByRole('button', { name: 'Refresh', exact: true })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
    await page.screenshot({ path: path.join(artifacts, `icons-load-${width}.png`) })
  }
})

test('icon buttons are keyboard reachable and show a visible focus ring', async ({ page }) => {
  await openApp(page)
  await page.getByTestId('home-load-case').click()
  for (const name of ['Manage', 'Refresh', 'Close Load Case']) {
    const button = page.getByRole('button', { name, exact: true })
    await button.focus()
    // A real Tab round trip gives the page keyboard modality, which :focus-visible needs;
    // a bare programmatic .focus() does not match it in Chrome.
    await page.keyboard.press('Tab')
    await page.keyboard.press('Shift+Tab')
    await expect(button).toBeFocused()
    const ring = await button.evaluate(el => getComputedStyle(el).boxShadow)
    expect(ring).not.toBe('none')
  }
})

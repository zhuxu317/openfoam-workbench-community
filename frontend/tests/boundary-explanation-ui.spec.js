import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import { mkdirSync, mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const cache = mkdtempSync(path.join(root, 'node_modules/.vite-boundary-readonly-'))
const evidence = process.env.PREPFOAM_CASE_SAVE_EVIDENCE || path.join(tmpdir(), 'ofw-boundary-readonly-evidence')
mkdirSync(evidence, { recursive: true })
let server, url
test.beforeAll(async () => {
  server = await createServer({ configFile: path.join(root, 'vite.config.js'), root, envFile: false,
    plugins: [{ name: 'isolated-boundary-view',
      configResolved(config) { config.server.proxy = undefined },
      resolveId(id) { if (id === '/boundary-test-entry.js') return '\0boundary-test-entry' },
      load(id) {
        if (id !== '\0boundary-test-entry') return
        return `import { createApp, h } from 'vue';
          import Explanation from '/src/components/BoundaryExplanation.vue';
          import Preview from '/src/components/InletFunctionPreview.vue';
          const definition = { field:'U', direction:'positive_x', patch:'boundary_xmin', spatial_profile:'parabolic_y', temporal_profile:'table', origin_y_m:0, height_m:.04, time_values_s_mps:[[0,0],[.01,0],[.02,.02],[.04,.02]] };
          const fixture = window.boundaryFixture;
          createApp({ render: () => h(fixture.preview ? Preview : Explanation, fixture.preview ? { definition: fixture.definition || definition, endTime: fixture.endTime ?? .04, compact: fixture.compact || false } : { markdown: fixture.markdown }) }).mount('#app');`
      },
    }],
    cacheDir: cache, server: { host: '127.0.0.1', port: 0, proxy: null, watch: null } })
  await server.listen()
  url = `http://127.0.0.1:${server.httpServer.address().port}/boundary-render-fixture`
})
test.afterAll(async () => { await server?.close(); rmSync(cache, { recursive: true, force: true }) })

async function mount(page, markdown, preview = false, options = {}) {
  const errors = [], forbiddenRequests = []
  page.on('pageerror', error => errors.push(error.message))
  page.on('request', request => {
    if (/evil|passwd|javascript:|file:/.test(request.url())) forbiddenRequests.push(request.url())
  })
  await page.route('**/assets/rack-fixture.png', route => route.fulfill({ contentType: 'image/svg+xml', body: readFileSync(path.join(root, 'src/assets/template-covers/fm-cartons-tutorial.svg')) }))
  await page.route('**/boundary-render-fixture', route => route.fulfill({ contentType: 'text/html', body: `<!doctype html><html><body><div id="app" style="width:${options.width || 280}px"></div>
    <script>window.boundaryFixture=${JSON.stringify({ markdown, preview, ...options }).replaceAll('<', '\\u003c')};</script>
    <script type="module" src="/boundary-test-entry.js"></script></body></html>` }))
  await page.goto(url)
  return { errors, forbiddenRequests }
}

test('bounded read-only Markdown renders a responsive app image without active HTML or unsafe fetches', async ({ page }) => {
  const { errors, forbiddenRequests } = await mount(page, `**Inlet explanation**\n\n![Actual rack illustration](/assets/rack-fixture.png)\n\n<script>window.boundaryInjected=1</script>\n\n<img src="https://evil.invalid/raw.png" onerror="window.boundaryInjected=1">\n\n![Remote](https://evil.invalid/raster.png)\n\n![Local](file:///etc/passwd)\n\n![Traversal](/assets/../passwd.png)\n\n[Active](javascript:window.boundaryInjected=1)\n\n![Attribute test " onerror="alert(1)](/assets/rack-fixture.png)`)
  const explanation = page.getByTestId('boundary-explanation')
  await expect(explanation.getByText('Inlet explanation', { exact: true })).toBeVisible()
  await expect(explanation.getByRole('img')).toHaveCount(2)
  await expect.poll(() => explanation.getByRole('img', { name: 'Actual rack illustration', exact: true }).evaluate(image => image.complete && image.naturalWidth > 0)).toBe(true)
  await expect(explanation.locator('script, iframe, object, [onerror], a[href]')).toHaveCount(0)
  expect(await page.evaluate(() => window.boundaryInjected)).toBeUndefined()
  expect(await explanation.evaluate(element => element.scrollWidth <= element.clientWidth + 1)).toBe(true)
  expect(forbiddenRequests).toEqual([])
  expect(errors).toEqual([])
  await page.screenshot({ path: path.join(evidence, 'boundary-markdown-image-280.png') })
})

test('full advanced preview keeps time exploration and correct zero/intermediate/established values', async ({ page }) => {
  const { errors } = await mount(page, '', true)
  const preview = page.getByTestId('inlet-physical-preview')
  await expect(preview).toContainText('0.0000 m/s mean')
  await preview.getByRole('slider').fill('0.015')
  await expect(preview).toContainText('0.0100 m/s mean')
  await expect(preview).toContainText('0.0150 m/s peak')
  await preview.getByRole('slider').fill('0.02')
  await expect(preview).toContainText('0.0200 m/s mean')
  await expect(preview).toContainText('0.0300 m/s peak')
  expect(errors).toEqual([])
})

for (const width of [320, 820]) for (const nonzero of [false, true]) test(`scientific inlet charts label physical axes at ${width}px with ${nonzero ? 'nonzero' : 'zero'} profile`, async ({ page }) => {
  await page.setViewportSize({ width: Math.max(900, width + 40), height: 1000 })
  const definition = { field: 'U', direction: 'positive_x', patch: 'exact-inlet', spatial_profile: 'parabolic_y',
    temporal_profile: 'constant', origin_y_m: 2, height_m: .04, time_values_s_mps: [[0, nonzero ? .02 : 0]] }
  const { errors } = await mount(page, '', true, { width, compact: width === 320, definition })
  const preview = page.getByTestId('inlet-physical-preview')
  const time = preview.getByRole('img', { name: 'Inlet mean speed versus time: t [s], mean U [m/s]', exact: true })
  const space = preview.getByRole('img', { name: 'Inlet speed versus Y position: absolute y [m], Ux [m/s]', exact: true })
  await expect(time).toBeVisible(); await expect(space).toBeVisible()
  await expect(time).toContainText('t [s]'); await expect(time).toContainText('mean U [m/s]')
  await expect(space).toContainText('y [m]'); await expect(space).toContainText('Ux [m/s]')
  await expect(space).toContainText('2.02'); await expect(space).toContainText('2.04')
  if (nonzero) expect(await time.locator('g text').allTextContents()).toEqual(['0', '0.01', '0.02', '0.03', '0.04', '0', '0.01', '0.02', '0.03', '0.04'])
  await expect(preview).toContainText(nonzero ? '0.0300 m/s peak' : '0.0000 m/s peak')
  await expect(preview).toContainText('Analytic definition'); await expect(preview).toContainText('Current time')
  await expect(preview).toContainText('not a computed flow field')
  expect(await preview.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
  for (const svg of [time, space]) {
    expect((await svg.boundingBox()).height).toBeGreaterThan(130)
    expect(await svg.evaluate(el => [...el.querySelectorAll('text')].every(text => {
      const box = text.getBoundingClientRect(), plot = el.getBoundingClientRect()
      return box.left >= plot.left && box.right <= plot.right && box.top >= plot.top && box.bottom <= plot.bottom
    }))).toBe(true)
  }
  expect(errors).toEqual([])
  await page.screenshot({ path: path.join(evidence, `inlet-labeled-${width}-${nonzero ? 'nonzero' : 'zero'}.png`) })
})

test('signed uniform and tiny absolute-coordinate ranges keep actual values visible', async ({ page }) => {
  const definition = { field: 'U', direction: 'positive_x', patch: 'exact-inlet', spatial_profile: 'uniform',
    temporal_profile: 'constant', origin_y_m: 2, height_m: 1e-6, time_values_s_mps: [[0, -1e-12]] }
  const { errors } = await mount(page, '', true, { width: 320, compact: true, definition })
  const space = page.getByTestId('inlet-space-plot')
  await expect(space).toContainText('2.000001')
  await expect(space).toContainText('e-12')
  const points = await space.locator('path.curve').getAttribute('d')
  expect(points).not.toContain('NaN'); expect(points).not.toContain('Infinity')
  const y = Number(points.split(' ')[2]); expect(y).toBeGreaterThan(16); expect(y).toBeLessThan(112)
  expect(await space.locator('svg').evaluate(el => [...el.querySelectorAll('text')].every(text => {
    const box = text.getBoundingClientRect(), plot = el.getBoundingClientRect()
    return box.left >= plot.left && box.right <= plot.right && box.top >= plot.top && box.bottom <= plot.bottom
  }))).toBe(true)
  expect(errors).toEqual([])
})

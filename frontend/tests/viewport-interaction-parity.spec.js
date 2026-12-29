import { expect, test } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { nodePolyfills } from 'vite-plugin-node-polyfills'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const artifacts = mkdtempSync(path.join(tmpdir(), 'wb-ux-vtk-'))
let server, baseURL
const vtp = `<?xml version="1.0"?>
<VTKFile type="PolyData" version="0.1" byte_order="LittleEndian"><PolyData>
<Piece NumberOfPoints="4" NumberOfVerts="0" NumberOfLines="0" NumberOfStrips="0" NumberOfPolys="4">
<PointData Scalars="T"><DataArray type="Float32" Name="T" format="ascii">300 400 500 600</DataArray></PointData><CellData/>
<Points><DataArray type="Float32" NumberOfComponents="3" format="ascii">0 0 0 1 0 0 0 1 0 0 0 1</DataArray></Points>
<Polys><DataArray type="Int32" Name="connectivity" format="ascii">0 2 1 0 1 3 1 2 3 2 0 3</DataArray><DataArray type="Int32" Name="offsets" format="ascii">3 6 9 12</DataArray></Polys>
</Piece></PolyData></VTKFile>`

test.beforeAll(async () => {
  server = await createServer({
    configFile: false, envFile: false, root: frontend, cacheDir: path.join(artifacts, 'vite'),
    optimizeDeps: {
      entries: ['src/components/VtkMeshViewer.vue', 'src/components/VtkResultViewer.vue'],
      include: ['vue'],
    },
    server: { host: '127.0.0.1', port: 0, watch: null },
    plugins: [vue(), nodePolyfills({ include: ['events', 'url', 'util', 'stream', 'buffer', 'process'], globals: { Buffer: false, global: false, process: false } }), {
      name: 'real-vtk-fixture',
      configureServer(s) {
        s.middlewares.use('/__vtk.html', (_req, res) => {
          res.setHeader('Content-Type', 'text/html')
          res.end('<div id="app"></div><script>globalThis.global=globalThis;</script><script type="module" src="/@id/virtual:real-vtk"></script>')
        })
      },
      resolveId(id) { if (id === 'virtual:real-vtk') return '\0virtual:real-vtk' },
      load(id) {
        if (id !== '\0virtual:real-vtk') return
        return `import { createApp, reactive, h } from 'vue';
          import Mesh from '/src/components/VtkMeshViewer.vue';
          import Results from '/src/components/VtkResultViewer.vue';
          import '/src/style.css';
          const state = reactive({ mounted: true, active: true, cameras: {} });
          const workflow = { caseName: 'fixture', geometry: { case_path: '/fixture', domain: [1,1,1], params: {}, patches: ['walls'] },
            caseStatus: { has_mesh: true, has_results: true }, solver: {}, sources: [], initial: { regions: [] },
            materials: { assignments: [] }, monitors: { probes: [], cross_sections: [] }, suppression: { sprinklers: [] } };
          window.fixture = state;
          createApp({ render: () => h('main', { style: 'display:flex;height:800px' },
            state.mounted ? [Mesh, Results].map((component, i) => h('section', { id: i ? 'results' : 'mesh', style: 'position:relative;width:50%;height:100%' },
              [h(component, { workflow, active: state.active, onCameraChange: camera => { state.cameras[i ? 'results' : 'mesh'] = camera } })])) : []) }).mount('#app');`
      },
    }],
  })
  await server.listen()
  baseURL = `http://127.0.0.1:${server.httpServer.address().port}`
})
test.afterAll(async () => { await server?.close() })

test('real Mesh and Results cameras support pinch, pan, alternation and remount without page zoom', async ({ page }) => {
  const errors = [], unexpected = [], assets = []
  page.on('pageerror', error => { errors.push(error.message); console.log('Fixture page error:', error.message) })
  await page.route('**/api/**', route => {
    const pathname = new URL(route.request().url()).pathname
    if (pathname.endsWith('.vtp')) {
      assets.push(pathname)
      return route.fulfill({ contentType: 'application/xml', body: vtp })
    }
    if (pathname.endsWith('/mesh_preview_cache')) return route.fulfill({ json: {
      patches: [{ name: 'walls', static_url: '/fixture/walls.vtp' }], bounds: [0,1,0,1,0,1],
    } })
    if (pathname.endsWith('/results/inventory') && route.request().method() === 'GET') return route.fulfill({ json: {
      region: 'region0', boundary_patches: ['walls'], fields_volume: [], fields_boundary: ['T'],
      snapshots: [{ time: 1, static_url: '/fixture/snapshot' }], slice_monitors: [],
    } })
    if (pathname.endsWith('/results/runs')) return route.fulfill({ json: { runs: [] } })
    if (pathname.endsWith('/results/state')) return route.fulfill({ json: {} })
    unexpected.push(pathname)
    return route.fulfill({ status: 404, json: {} })
  })
  await page.goto(`${baseURL}/__vtk.html`)
  await expect(page.locator('#mesh [data-mesh-ready="true"]')).toBeVisible({ timeout: 60000 })
  await expect.poll(() => page.evaluate(() => Object.keys(window.fixture?.cameras || {}).sort())).toEqual(['mesh', 'results'])
  const cdp = await page.context().newCDPSession(page)
  const camera = name => page.evaluate(name => JSON.parse(JSON.stringify(window.fixture.cameras[name])), name)
  const distance = c => Math.hypot(...c.position.map((v, i) => v - c.focalPoint[i]))
  const zoom = () => page.evaluate(() => [visualViewport.scale, devicePixelRatio, innerWidth])
  const initialZoom = await zoom()
  async function wheel(name, ctrl, dx, dy) {
    const box = await page.locator(`#${name} canvas`).first().boundingBox()
    await cdp.send('Input.dispatchMouseEvent', { type: 'mouseWheel', x: box.x + box.width * .45,
      y: box.y + box.height * .55, deltaX: dx, deltaY: dy, modifiers: ctrl ? 2 : 0 })
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
  }
  for (let mount = 0; mount < 2; mount++) {
    for (const name of ['mesh', 'results']) {
      for (let cycle = 0; cycle < 3; cycle++) {
        const before = await camera(name)
        await wheel(name, true, 0, -8)
        await expect.poll(async () => distance(await camera(name))).toBeGreaterThan(0)
        const pinched = await camera(name)
        expect(distance(pinched)).toBeLessThan(distance(before))
        await wheel(name, false, 8, 12)
        const panned = await camera(name)
        expect(panned.focalPoint).not.toEqual(pinched.focalPoint)
        expect(distance(panned)).toBeCloseTo(distance(pinched), 6)
        expect(await zoom()).toEqual(initialZoom)
      }
    }
    await page.screenshot({ path: path.join(artifacts, `mount-${mount}.png`) })
    if (!mount) {
      await page.evaluate(() => { window.fixture.mounted = false })
      await expect(page.locator('canvas')).toHaveCount(0)
      const detached = await page.evaluate(() => JSON.stringify(window.fixture.cameras))
      await cdp.send('Input.dispatchMouseEvent', { type: 'mouseWheel', x: 300, y: 300, deltaX: 0, deltaY: 12 })
      expect(await page.evaluate(() => JSON.stringify(window.fixture.cameras))).toBe(detached)
      await page.evaluate(() => { window.fixture.cameras = {}; window.fixture.mounted = true })
      await expect(page.locator('#mesh [data-mesh-ready="true"]')).toBeVisible()
      await expect.poll(() => page.evaluate(() => Object.keys(window.fixture.cameras).length)).toBe(2)
    }
  }
  expect(assets.some(url => url.includes('snapshot'))).toBe(true)
  expect(unexpected).toEqual([])
  expect(errors).toEqual([])
  console.log(`Real VTK fixture evidence: ${artifacts}`)
})

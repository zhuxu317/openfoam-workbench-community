import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdtempSync, readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const fixture = process.env.OFW_GEOMETRY_MESH_FIXTURE
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
let server, url, data, casePath
test.skip(!fixture, 'Explicit native mesh gate: point OFW_GEOMETRY_MESH_FIXTURE at the native test evidence directory')
test.beforeAll(async () => {
  if (!fixture) return
  data = JSON.parse(readFileSync(path.join(fixture, 'fixture.json'), 'utf8'))
  casePath = data.workflow.geometry.case_path
  server = await createServer({ root, configFile: false, cacheDir: path.join(mkdtempSync(path.join(tmpdir(), 'ofw-native-mesh-ui-')), 'vite'),
    server: { host: '127.0.0.1', port: 0, watch: null }, plugins: [vue(), {
      name: 'native-geometry-mesh-fixture', configureServer(s) {
        s.middlewares.use('/fixture.html', (_, res) => { res.setHeader('Content-Type', 'text/html'); res.end('<div id="app"></div><script type="module" src="/@id/virtual:native-mesh"></script>') })
      }, resolveId(id) { if (id === 'virtual:native-mesh') return '\0virtual:native-mesh' },
      load(id) { if (id !== '\0virtual:native-mesh') return
        return `import {createApp,h,reactive} from 'vue';import Panel from '/src/components/GeometryMeshPanel.vue';import Viewer from '/src/components/VtkMeshViewer.vue';import '/src/style.css';
          const state=reactive({workflow:${JSON.stringify(data.workflow)},blocked:false,published:[]});window.meshFixture=state;
          createApp({render:()=>h('div',{class:'flex h-screen'},[h('div',{class:'w-80 shrink-0 overflow-auto p-2'},[h(Panel,{workflow:state.workflow,selected:'mesh_overview',blocked:state.blocked,onMeshPublished:v=>state.published.push(v)})]),h('div',{class:'min-w-0 flex-1'},[h(Viewer,{workflow:state.workflow,active:true})])])}).mount('#app');`
      },
    }] })
  await server.listen(); url = `http://127.0.0.1:${server.httpServer.address().port}/fixture.html`
})
test.afterAll(async () => { await server?.close() })

async function open(page) {
  page.on('pageerror', error => { throw error })
  const writes = []
  await page.route('**/api/**', route => {
    const endpoint = new URL(route.request().url()).pathname
    if (endpoint.endsWith('/mesh_preview_cache')) return route.fulfill({ json: data.display })
    const patch = data.display.patches.find(item => '/api' + item.static_url === endpoint)
    if (patch) return route.fulfill({ contentType: 'application/xml', body: readFileSync(path.join(casePath, patch.file)) })
    if (route.request().method() !== 'GET') writes.push(endpoint)
    return route.fulfill({ json: { status: 'current' } })
  })
  await page.goto(url)
  await expect(page.locator('[data-mesh-ready="true"]')).toBeVisible()
  const panel = page.getByTestId('geometry-mesh-panel')
  await panel.locator('summary').filter({ hasText: 'Selected bodies' }).click()
  await panel.getByRole('checkbox', { name: 'Mesh obstacle obstacle', exact: true }).check()
  return writes
}

test('real published polyMesh boundaries display without generating a new task; preview and launch are explicit', async ({ page }) => {
  const writes = await open(page)
  expect(writes).toEqual([])
  await expect(page.getByText('Mesh matches recorded inputs; physics setup is separate.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Generate and check reviewed mesh' })).toHaveCount(0)
  await page.route('**/mesh/preview', async route => {
    writes.push('/mesh/preview')
    const request = route.request().postDataJSON()
    expect(request.plan.bodies).toEqual(['obstacle'])
    await route.fulfill({ json: { preview_id: 'a'.repeat(32), case_revision: 'b'.repeat(64), files: { 'system/snappyHexMeshDict': 'reviewed native input' }, effects: 'Isolated mesh trial' } })
  })
  await page.getByRole('button', { name: 'Preview native mesh inputs' }).click()
  await expect(page.getByText('system/snappyHexMeshDict', { exact: true })).toBeVisible()
  expect(writes).toEqual(['/mesh/preview'])
  await page.route('**/mesh/start', route => {
    expect(route.request().postDataJSON()).toMatchObject({ preview_id: 'a'.repeat(32), expected_revision: 'b'.repeat(64), confirm: true })
    return route.fulfill({ json: { job_id: 'fixture-job', status: 'running' } })
  })
  await page.route('**/mesh/status?*job_id=*', route => route.fulfill({ json: { status: 'current', evidence: { job_id: 'fixture-job' }, job: { job_id: 'fixture-job', status: 'done', stage: 'published' } } }))
  await page.getByRole('button', { name: 'Generate and check reviewed mesh' }).click()
  await expect.poll(() => page.evaluate(() => meshFixture.published)).toEqual([{ casePath, jobId: 'fixture-job' }])
})

test('Case drafts disable native preview and an obsolete task response cannot publish into a new Case', async ({ page }) => {
  await open(page)
  await page.evaluate(() => { meshFixture.blocked = true })
  await expect(page.getByRole('button', { name: 'Preview native mesh inputs' })).toBeDisabled()
  await page.evaluate(() => { meshFixture.blocked = false })
  await page.route('**/mesh/preview', route => route.fulfill({ json: { preview_id: 'a'.repeat(32), case_revision: 'b'.repeat(64), files: {} } }))
  await page.getByRole('button', { name: 'Preview native mesh inputs' }).click()
  let release
  await page.route('**/mesh/start', route => new Promise(resolve => { release = async () => { await route.fulfill({ json: { job_id: 'old-job' } }); resolve() } }))
  await page.getByRole('button', { name: 'Generate and check reviewed mesh' }).click()
  await expect.poll(() => Boolean(release)).toBe(true)
  await page.evaluate(() => { meshFixture.workflow.geometry.case_path = '/new-case' })
  await release()
  expect(await page.evaluate(() => meshFixture.published)).toEqual([])
})

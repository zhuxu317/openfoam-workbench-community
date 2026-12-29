import { expect, test } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdtempSync, readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const artifacts = mkdtempSync(path.join(tmpdir(), 'ofw-harness-ui-'))
const presets = JSON.parse(readFileSync(path.join(frontend, '../harness/common/sprinkler_presets.json')))
const rack = JSON.parse(readFileSync(path.join(frontend, '../harness/rack_cases/workflow_harness.json')))
let server, baseURL

test.beforeAll(async () => {
  server = await createServer({
    configFile: false, root: frontend, cacheDir: path.join(artifacts, 'vite'),
    server: { host: '127.0.0.1', port: 0, watch: null },
    plugins: [vue(), {
      name: 'test-properties',
      configureServer(s) {
        s.middlewares.use('/__harness_test.html', (_req, res) => {
          res.setHeader('Content-Type', 'text/html')
          res.end('<html><body><div id="app"></div><script type="module" src="/@id/virtual:harness-test"></script></body></html>')
        })
      },
      resolveId(id) { if (id === 'virtual:harness-test') return '\0virtual:harness-test' },
      load(id) {
        if (id !== '\0virtual:harness-test') return
        return `import { createApp, reactive, h } from 'vue';
          import Properties from '/src/components/Properties.vue';
          import '/src/style.css';
          const workflow = reactive({caseName: 'isolated',
            geometry: {case_path:'/isolated', domain:[10,7,3.2], patches:[], params:{source:'openscad', modules:[]}},
            sources:[], initial:{regions:[],uniform_defaults:[]}, materials:{assignments:[]},
            monitors:{probes:[],cross_sections:[],patch_monitors:[],volume_monitors:[],cloud_monitors:[],iso_surfaces:[]},
            suppression:{enabled:true,sprinklers:[]}, snapshots:{enabled:false}, caseStatus:{}, resultArtifacts:{}});
          const state = reactive({selected:'geom_sprinklers'});
          window.harnessTest = {workflow, state};
          createApp({render:()=>h('main',{style:'width:min(480px,100%);height:95vh'},[
            h(Properties,{workflow, selected:state.selected, dynamicChildren:{},
              onUpdate:patch=>Object.assign(workflow,patch)})])}).mount('#app');`
      },
    }],
  })
  await server.listen()
  baseURL = `http://127.0.0.1:${server.httpServer.address().port}`
})

test.afterAll(async () => { await server?.close() })

test('real Properties keeps pinned defaults, confirms upgrades and loads data-driven presets', async ({ page }) => {
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  const selected = {harness_id:rack.harness_id,title:rack.title,version:'1.0.0',definition_hash:'old',
    mesh_defaults:rack.stages.mesh.engineering_review_defaults, device_profiles:rack.device_profiles}
  let writes = 0
  await page.route('**/api/**', route => {
    const url = new URL(route.request().url())
    let data = {}
    if (url.pathname.endsWith('/device-presets')) data = {...presets, definition_hash:'presets-hash'}
    if (url.pathname.endsWith('/harnesses')) data = {harnesses:[{...selected,version:'2.0.0',definition_hash:'new',
      device_profiles:{sprinkler:{...rack.device_profiles.sprinkler,defaults:{activation_time:99}}}}],diagnostics:[]}
    if (url.pathname.endsWith('/harness/select')) {
      writes += 1
      expect(route.request().postDataJSON().expected_hash).toBe('old')
      data = {selection:{...selected,version:'2.0.0',definition_hash:'new'}}
    }
    if (url.pathname.endsWith('/solver/list')) data = {solvers:[]}
    return route.fulfill({json:data})
  })
  await page.goto(`${baseURL}/__harness_test.html`)
  await page.getByText('+ Engineering sprinkler / mist array', {exact:true}).click()
  await expect(page.getByRole('combobox').filter({has:page.locator('option[value="water_mist"]')})).toBeVisible()
  await page.getByRole('button', {name:'Add 3 × 3 array',exact:true}).click()
  expect(await page.evaluate(() => window.harnessTest.workflow.suppression.sprinklers.length)).toBe(9)
  expect(await page.evaluate(() => window.harnessTest.workflow.suppression.sprinklers[0].activation_time)).toBe(210)
  await page.evaluate(selection => { window.harnessTest.workflow.geometry.params.harness = selection }, selected)
  await expect(page.getByText(/30 s SOI/)).not.toContainText('99 s')
  await page.evaluate(() => { window.harnessTest.state.selected = 'mesh_overview' })
  const upgrade = page.getByRole('button', {name:/installed Harness version/i})
  await expect(upgrade).toBeVisible()
  page.once('dialog', dialog => dialog.dismiss())
  await upgrade.click()
  expect(writes).toBe(0)
  page.once('dialog', dialog => dialog.accept())
  await upgrade.click()
  await expect(upgrade).toHaveCount(0)
  expect(writes).toBe(1)
  for (const width of [1400, 390]) {
    await page.setViewportSize({width, height:900})
    await page.screenshot({path:path.join(artifacts, `harness-${width}.png`)})
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  }
  expect(errors).toEqual([])
  console.log(`Harness UI screenshots: ${artifacts}`)
})

test('invalid preset data is visible and cannot silently create an array', async ({ page }) => {
  await page.route('**/api/**', route => {
    if (route.request().url().endsWith('/device-presets')) {
      return route.fulfill({status:422,json:{detail:{code:'invalid_device_presets',message:'Repair preset data'}}})
    }
    return route.fulfill({json:{}})
  })
  await page.goto(`${baseURL}/__harness_test.html`)
  await page.getByText('+ Engineering sprinkler / mist array', {exact:true}).click()
  await expect(page.getByRole('alert')).toContainText('Repair preset data')
  await expect(page.getByRole('button', {name:/Add.*array/})).toBeDisabled()
  expect(await page.evaluate(() => window.harnessTest.workflow.suppression.sprinklers)).toEqual([])
})

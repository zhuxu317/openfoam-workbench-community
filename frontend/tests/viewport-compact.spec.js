import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { nodePolyfills } from 'vite-plugin-node-polyfills'
import { mkdtempSync, mkdirSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const evidence = process.env.PREPFOAM_COMPACT_EVIDENCE || mkdtempSync(path.join(tmpdir(), 'wb-compact-'))
mkdirSync(evidence, { recursive: true })
let server, url
test.beforeAll(async () => {
  server = await createServer({ configFile: false, envFile: false, root, cacheDir: path.join(evidence, 'vite'),
    optimizeDeps: { entries: ['src/components/Viewport.vue'], include: ['vue'] },
    server: { host: '127.0.0.1', port: 0, watch: null },
    plugins: [vue(), nodePolyfills({ include: ['events', 'url', 'util', 'stream', 'buffer', 'process'], globals: { Buffer: false, global: false, process: false } }), {
      name: 'compact-viewport-fixture',
      resolveId: id => id === 'virtual:compact-viewport' ? '\0virtual:compact-viewport' : null,
      configureServer(s) { s.middlewares.use('/__compact', (_req, res) => {
        res.setHeader('Content-Type', 'text/html')
        res.end('<div id="app"></div><script>globalThis.global=globalThis</script><script type="module" src="/@id/virtual:compact-viewport"></script>')
      }) },
      load(id) {
        if (id !== '\0virtual:compact-viewport') return
        return `import {createApp,h,reactive} from 'vue'; import Viewport from '/src/components/Viewport.vue'; import '/src/style.css';
          const state=reactive({visibility:{hiddenIds:[],hiddenKinds:[]},updates:[],annotations:[],scopeKey:'capture-case-a'}); window.compact=state;
          const workflow={caseName:'compact',geometry:{case_path:'/fixture/compact',domain:[3,3,3],patches:[],
            params:{source:'openscad',preview_bounds:{min:[0,0,0],max:[3,3,3]},modules:[{name:'Box',role:'visual',primitives:[{kind:'cube',size:[1,1,1],center:false,matrix:[1,0,0,1,0,1,0,1,0,0,1,1,0,0,0,1]}]}]}},
            caseStatus:{has_mesh:false,has_results:false},configurationDraft:{materials:[{name:'Solid',parameters:{geometry_targets:{value:['Box']}}}]},
            initial:{regions:[]},sources:[],suppression:{sprinklers:[]},monitors:{probes:[],cross_sections:[]},labels:[]};
          createApp({render:()=>h(Viewport,{style:'height:740px;width:100%',workflow,currentNode:'geom_params',caseScopeKey:state.scopeKey,
            onAnnotationTask:task=>state.annotations.push(task),
            engineeringMarkers:[{id:'sprinkler-1',kind:'sprinklers',symbol:'sprinkler',position:[1,1,2],direction:[0,0,-1],name:'Sprinkler 1'}],
            engineeringVisibility:state.visibility,onEngineeringVisibility:({kind,visible})=>state.visibility.hiddenKinds=visible?state.visibility.hiddenKinds.filter(value=>value!==kind):[...state.visibility.hiddenKinds,kind],
            onUpdate:value=>state.updates.push(value)})}).mount('#app');`
      },
    }],
  })
  await server.listen()
  url = `http://127.0.0.1:${server.httpServer.address().port}/__compact`
})
test.afterAll(async () => { await server?.close() })

test('real viewport panels start compact and preserve Display and marker actions at 1016px', async ({ page }) => {
  const errors = [], requests = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/**', route => {
    const pathname = new URL(route.request().url()).pathname
    requests.push([route.request().method(), pathname])
    const data = pathname.endsWith('/templates') ? { templates: [], hidden_builtin: [] }
      : pathname.endsWith('/case/gallery') ? { cases: [] }
      : pathname.endsWith('/providers') ? { providers: [] }
      : pathname.endsWith('/results/runs') ? { runs: [] }
      : pathname.endsWith('/case/practice') ? { cases: [] }
      : pathname.endsWith('/device-presets') ? { presets: [] }
      : pathname.endsWith('/harnesses') ? { harnesses: [] }
      : {}
    return route.fulfill({ json: data })
  })
  await page.setViewportSize({ width: 1016, height: 800 })
  await page.goto(url)
  const viewport = page.getByRole('region', { name: 'Viewport', exact: true })
  await expect(viewport).toBeVisible()
  const markers = page.getByTestId('engineering-marker-heading')
  await expect(markers).toHaveAttribute('aria-expanded', 'false')
  const row = page.getByTestId('engineering-marker-row-sprinklers')
  await expect(row).toBeHidden()
  const groups = page.getByRole('button', { name: /Geometry groups/ })
  await expect(groups).toHaveAttribute('aria-expanded', 'false')
  await markers.focus()
  await page.keyboard.press('Enter')
  await expect(row).toBeVisible()
  await row.getByRole('checkbox').uncheck()
  await expect.poll(() => page.evaluate(() => compact.visibility.hiddenKinds)).toContain('sprinklers')
  await row.getByRole('button', { name: 'Style Sprinklers markers' }).click()
  await page.getByTestId('engineering-marker-color').fill('#24b47e')
  await expect(row.locator('span[style]')).toHaveCSS('background-color', 'rgb(36, 180, 126)')
  await page.keyboard.press('Escape')
  await markers.click()
  await groups.focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('button', { name: /Geometry groups/ })).toHaveAttribute('aria-expanded', 'true')
  await expect(page.getByTestId('geometry-group').first()).toBeVisible()
  await page.getByRole('button', { name: /Geometry groups/ }).click()
  const display = viewport.locator('summary').filter({ hasText: 'Display' })
  await expect(display).toHaveAttribute('aria-expanded', 'false')
  await expect(page.getByTestId('geometry-section-controls')).toBeHidden()
  await expect(page.getByTestId('screenshot-ai')).toBeHidden()
  await display.focus()
  await page.keyboard.press('Enter')
  const menu = page.getByTestId('viewport-display-menu')
  await expect(menu).toBeVisible()
  await expect(menu).toContainText('Mesh statistics')
  await menu.getByLabel('Clip geometry').check()
  await expect(menu.getByRole('slider')).toBeVisible()
  await menu.getByRole('button', { name: 'y', exact: true }).click()
  await menu.getByLabel('Clip geometry').uncheck()
  await page.keyboard.press('Escape')
  await expect(menu).toBeHidden()
  await expect(display).toBeFocused()
  await expect(viewport.getByRole('button', { name: 'reset view', exact: true })).toBeVisible()
  expect(await viewport.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
  await page.screenshot({ path: path.join(evidence, 'compact-1016.png') })
  await display.click()
  await page.getByTestId('screenshot-ai').click()
  await expect(page.getByTestId('annotation-capture-error')).toHaveCount(0)
  await expect(page.getByText('Annotate & Ask AI', {exact:true})).toBeVisible({ timeout: 20000 })
  const canvas = await page.getByTestId('annotation-stage').boundingBox()
  await page.getByRole('button', { name: 'Arrow', exact: true }).click()
  await page.mouse.move(canvas.x + canvas.width * .4, canvas.y + canvas.height * .5)
  await page.mouse.down(); await page.mouse.move(canvas.x + canvas.width * .6, canvas.y + canvas.height * .5, { steps: 8 }); await page.mouse.up()
  await page.getByRole('button', { name: 'Later', exact: true }).click()
  await page.getByRole('button', { name: 'Prepare for external chat', exact: true }).click()
  const task = await page.evaluate(() => compact.annotations[0])
  expect(task.request.case_path).toBe('/fixture/compact')
  expect(task.request.annotation_document.renderer).toBe('konva')
  expect(task.request.camera.position).toHaveLength(3)
  expect(task.request.geometry_context.geometry.source).toBe('openscad')
  expect(task.request.annotations[0].world_hits).toHaveLength(3)
  await display.click(); await page.getByTestId('screenshot-ai').click()
  await expect(page.getByRole('dialog', { name: 'Annotate & Ask AI' })).toBeVisible()
  await page.evaluate(() => { compact.scopeKey = 'capture-case-b' })
  await expect(page.getByRole('dialog', { name: 'Annotate & Ask AI' })).toHaveCount(0)
  expect(await page.evaluate(() => compact.updates)).toEqual([])
  expect(requests.filter(([method]) => method !== 'GET')).toEqual([])
  expect(errors).toEqual([])
})

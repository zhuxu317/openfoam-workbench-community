import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
let server, url
test.beforeAll(async () => {
  server = await createServer({ configFile: false, envFile: false, root,
    cacheDir: mkdtempSync(path.join(tmpdir(), 'ofw-source-requests-')),
    server: { host: '127.0.0.1', port: 0, watch: null }, plugins: [vue(), {
      name: 'source-request-fixture',
      configureServer(s) { s.middlewares.use('/__source_requests', (_, res) => { res.setHeader('Content-Type', 'text/html'); res.end('<div id="app"></div><script type="module" src="/@id/virtual:source-requests"></script>') }) },
      resolveId: id => id === 'virtual:source-requests' ? '\0virtual:source-requests' : null,
      load: id => id === '\0virtual:source-requests' ? `import{createApp,h,reactive,computed}from'vue';import Source from'/src/components/SourceEditor.vue';import'/src/style.css';
        import Run from '/src/components/RunControlFields.vue'
        import Properties from '/src/components/NativeNumericsProperties.vue'
        import Changes from '/src/components/CaseInputChanges.vue'
        import {useCaseOperationsController} from '/src/lib/caseOperationsController.js'
        const state = window.sourceFixture = reactive({open:true,path:'/fixture/A',saved:[],requests:[],events:[],dirty:false})
        const workflow = reactive({geometry:{case_path:'/fixture/A'},controlDict:{end_time:2}})
        const controller = useCaseOperationsController({workflow,caseMessage:{value:''},axios:{
          get:async()=>({data:{status:'service_reachable',case_path:workflow.geometry.case_path,browser_origin:location.origin}})
        }})
        function onOpenSource(request){
          state.requests.push(request)
          if (request.preferEditor) controller.openCodeEditor({...request,
            readSource:async scope=>({...scope,editable:true,revision:'initial'})})
        }
        const fixture = new URLSearchParams(location.search).has('files')
        const app=createApp({render:()=>fixture ? [
          state.mounted!==false && h(Run,{workflow,onOpenSource}),
          h(Properties,{name:'controlDict',values:{},context:'solver_controlDict',state:{},onOpenSource}),
          h(Changes,{observation:{events:state.events},dirty:state.dirty}),
        ] : h(Source,{open:sourceFixture.open,casePath:sourceFixture.path,context:'geometry',initialPath:'system/blockMeshDict',onClose:()=>sourceFixture.open=false,onSaved:e=>sourceFixture.saved.push(e)})})
        app.provide('nativeFileScope', computed(()=>state.path))
        app.mount('#app');` : null,
    }] })
  await server.listen()
  url = `http://127.0.0.1:${server.httpServer.address().port}/__source_requests`
})
test.afterAll(async () => { await server?.close() })
const source = (casePath, content, revision = 'r1') => ({ relative_path: 'system/blockMeshDict', path: casePath + '/system/blockMeshDict', content, revision, editable: true })
async function catalog(page) {
  await page.route('**/api/solver/source/catalog', route => route.fulfill({ json: { files: [{ relative_path: 'system/blockMeshDict', label: 'blockMeshDict', group: 'Geometry', editable: true }] } }))
}

test('Source editor rejects late reads across Case changes and close reopen generations', async ({ page }) => {
  await catalog(page)
  let release, reads = 0, finished = false
  const held = new Promise(resolve => { release = resolve })
  await page.route('**/api/solver/source/file/read', async route => {
    const body = route.request().postDataJSON(), index = ++reads
    if (index === 1) await held
    await route.fulfill({ json: source(body.case_path, index === 1 ? 'obsolete A' : body.case_path + ' saved') })
    if (index === 1) finished = true
  })
  await page.goto(url)
  await expect.poll(() => reads).toBe(1)
  await page.evaluate(() => { sourceFixture.path = '/fixture/B' })
  const area = page.locator('textarea.resize-none')
  await expect(area).toHaveValue('/fixture/B saved')
  await area.fill('B unsaved draft')
  await expect(area).toHaveValue('B unsaved draft')
  await page.evaluate(() => { sourceFixture.open = false })
  await expect(area).toHaveCount(0)
  await page.evaluate(() => { sourceFixture.path = '/fixture/A'; sourceFixture.open = true })
  await expect(area).toHaveValue('/fixture/A saved')
  await area.fill('new A unsaved draft')
  release()
  await expect.poll(() => finished).toBe(true)
  await expect(area).toHaveValue('new A unsaved draft')
  expect(await page.evaluate(() => sourceFixture.saved)).toEqual([])
})

test('Source editor ignores a previous Case save acknowledgement', async ({ page }) => {
  await catalog(page)
  let release, writes = 0, finished = false
  const held = new Promise(resolve => { release = resolve })
  await page.route('**/api/solver/source/file/read', route => { const body = route.request().postDataJSON(); return route.fulfill({ json: source(body.case_path, body.case_path + ' saved') }) })
  await page.route('**/api/solver/source/file/write', async route => {
    const body = route.request().postDataJSON(); writes++; await held
    await route.fulfill({ json: source(body.case_path, body.content, 'r2') }); finished = true
  })
  await page.goto(url)
  const area = page.locator('textarea.resize-none')
  await expect(area).toHaveValue('/fixture/A saved')
  await area.fill('A submitted')
  await page.getByRole('button', { name: 'Validate & save', exact: true }).click()
  await expect.poll(() => writes).toBe(1)
  await page.evaluate(() => { sourceFixture.path = '/fixture/B' })
  await expect(area).toHaveValue('/fixture/B saved')
  await area.fill('B unsaved draft')
  release(); await expect.poll(() => finished).toBe(true)
  await expect(area).toHaveValue('B unsaved draft')
  expect(await page.evaluate(() => sourceFixture.saved)).toEqual([])
})

test('Source editor preserves newer typing and advances the saved revision during an in flight save', async ({ page }) => {
  await catalog(page)
  let release; const held = new Promise(resolve => { release = resolve }), writes = []
  await page.route('**/api/solver/source/file/read', route => route.fulfill({ json: source('/fixture/A', 'saved') }))
  await page.route('**/api/solver/source/file/write', async route => {
    const body = route.request().postDataJSON(); writes.push(body)
    if (writes.length === 1) await held
    await route.fulfill({ json: source(body.case_path, body.content, 'r' + (writes.length + 1)) })
  })
  await page.goto(url)
  const area = page.locator('textarea.resize-none'), save = page.getByRole('button', { name: 'Validate & save', exact: true })
  await expect(area).toHaveValue('saved')
  await area.fill('first edit'); await save.click()
  await expect.poll(() => writes.length).toBe(1)
  await area.fill('newer edit')
  release()
  await expect.poll(() => page.evaluate(() => sourceFixture.saved.length)).toBe(1)
  await expect(area).toHaveValue('newer edit'); await expect(save).toBeEnabled()
  await save.click()
  await expect.poll(() => page.evaluate(() => sourceFixture.saved.length)).toBe(2)
  expect(writes[1]).toMatchObject({ case_path: '/fixture/A', content: 'newer edit', revision: 'r2' })
  await expect(save).toBeDisabled()
})

test('Run and property file buttons distinguish preview and editor without replaying stale clicks', async ({page,context}) => {
  await page.route('**/?folder=*', route => route.fulfill({ contentType:'text/html', body:'<p>Editor fixture</p>' }))
  await page.goto(url + '?files')
  const run = page.getByRole('button',{name:'Open controlDict',exact:true})
  const requests = () => page.evaluate(() => sourceFixture.requests)
  await run.click()
  await expect.poll(requests).toEqual([expect.objectContaining({initialPath:'system/controlDict',preferEditor:false})])
  expect(context.pages()).toHaveLength(1)
  await run.dblclick()
  await expect.poll(()=>context.pages().length).toBe(2)
  const editor = context.pages().find(tab=>tab!==page)
  await expect(editor).toHaveURL(/folder=%2Ffixture%2FA/)
  expect(JSON.parse(new URL(editor.url()).searchParams.get('payload'))[0][1]).toContain('/fixture/A/system/controlDict')
  await page.getByText('Source mapping',{exact:true}).click()
  const icon = page.getByRole('button',{name:'Open system/controlDict',exact:true})
  await icon.dblclick()
  await icon.press('Control+Enter')
  await run.press('Enter')
  await expect.poll(async()=>(await requests()).map(r=>r.preferEditor)).toEqual([false,true,true,true,false])
  expect(context.pages()).toHaveLength(2)
  await run.click()
  await page.evaluate(() => { sourceFixture.path = '/fixture/B' })
  await run.click()
  await page.evaluate(() => { sourceFixture.mounted = false })
  await expect(run).toHaveCount(0)
  await icon.click()
  await expect.poll(async()=>(await requests()).map(r=>r.preferEditor)).toEqual([false,true,true,true,false,false])
  expect(context.pages()).toHaveLength(2)
  await expect(editor).toHaveURL(/folder=%2Ffixture%2FA/)

  const changes = page.getByTestId('case-input-changes')
  await page.evaluate(() => {sourceFixture.events = [{before_revision:'a',revision:'b',at:10,omitted:0,
    files:[{path:'.viscfd_metadata.json',origin:'workbench',status:'modified'}]}]})
  await expect(changes.getByRole('button')).toBeVisible()
  await expect(changes.getByRole('status')).toHaveCount(0)
  await changes.getByRole('button').click()
  await expect(page.getByRole('dialog')).toContainText('.viscfd_metadata.json')
  await page.keyboard.press('Escape')
  await page.evaluate(() => {sourceFixture.dirty = true})
  await expect(changes.getByRole('status')).toContainText('Local draft kept')
  await page.evaluate(() => {
    sourceFixture.dirty = false
    sourceFixture.events[0].files.push({path:'system/controlDict',origin:'external',status:'modified'})
  })
  await expect(changes.getByRole('status')).toContainText('2 saved files')
})

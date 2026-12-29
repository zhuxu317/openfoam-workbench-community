import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const artifacts = mkdtempSync(path.join(tmpdir(), 'ofw-pool-tutorial-ui-'))
let server, baseURL

test.beforeAll(async () => {
  server = await createServer({
    configFile:false, root:frontend, cacheDir:path.join(artifacts, 'vite'),
    server:{host:'127.0.0.1',port:0,watch:null},
    plugins:[vue(), {
      name:'test-pool-tutorial',
      configureServer(s) {
        s.middlewares.use('/__pool_test.html', (_req, res) => {
          res.setHeader('Content-Type', 'text/html')
          res.end('<html><head><meta name="viewport" content="width=device-width,initial-scale=1"></head><body><div id="app"></div><script type="module" src="/@id/virtual:pool-test"></script></body></html>')
        })
        s.middlewares.use('/__pool_app.html', (_req, res) => {
          res.setHeader('Content-Type', 'text/html')
          res.end('<html><body><div id="app"></div><script type="module" src="/@id/virtual:pool-app"></script></body></html>')
        })
      },
      resolveId(id) { if (['virtual:pool-test','virtual:pool-app'].includes(id)) return '\0' + id },
      load(id) {
        if (id === '\0virtual:pool-app') return `import {createApp} from 'vue'; import App from '/src/App.vue'; import '/src/style.css'; createApp(App).mount('#app');`
        if (id !== '\0virtual:pool-test') return
        return `import {createApp, reactive, h} from 'vue';
          import Tutorial from '/src/components/PoolFireTutorial.vue';
          import Annotator from '/src/components/KonvaAnnotator.vue';
          import '/src/style.css';
          const workflow=reactive({geometry:null,monitors:{probes:[],patch_monitors:[]},caseStatus:{},
            sources:[],initial:{regions:[]},suppression:{sprinklers:[]},materials:{assignments:[]}});
          const image=document.createElement('canvas'); image.width=600; image.height=500;
          const ctx=image.getContext('2d');ctx.fillStyle='#f1f5f9';ctx.fillRect(0,0,600,500);ctx.strokeRect(80,40,400,400);
          const state=reactive({node:'',start:null,draftRequest:null,deferDraft:false,annotation:null,open:false,submitted:null,geometryContext:{view:{mode:'mesh'},geometry:{source:'openfoam-blockmesh'}}});
          window.poolTest={workflow,state};
          createApp({setup(){return ()=>h('main',{
            style:'max-width:1040px;margin:16px auto;min-width:0;padding:0 12px'},[
            h(Tutorial,{workflow,
              onOpenCase:request=>{state.start=request.casePath;request.resolve()},
              onFocusStep:request=>state.node=request.node,
              onAnnotate:request=>{state.annotation=request;state.open=true},
              onDraftRequest:request=>{state.draftRequest={casePath:request.casePath,text:request.text};window.completeTutorialDraft=request.done;if(!state.deferDraft)request.done(true)}}),
            h(Annotator,{open:state.open,screenshot:image.toDataURL(),casePath:workflow.geometry?.case_path||'',
              initialIntent:state.annotation?.text||'',initialTool:state.annotation?.tool||'pencil',geometryContext:state.geometryContext,
              onClose:()=>state.open=false,onSubmit:payload=>{state.submitted=payload;state.open=false}})]);}}).mount('#app');`
      },
    }],
  })
  await server.listen()
  baseURL = `http://127.0.0.1:${server.httpServer.address().port}`
})
test.afterAll(async () => { await server?.close() })


let currentIndex, roofPassed, requests
const status = () => ({lesson_id:'pool-fire-2d-roof',version:'2.0.0',index:currentIndex,finished:false,
  completed:[],checks:{roof:{passed:roofPassed},mesh:{passed:false},probes:{passed:false},samples:{passed:false},report:{passed:false}}})

test.beforeEach(async ({page}) => {
  currentIndex=0; roofPassed=false; requests=[]
  page.on('request',req=>{if(req.method()==='POST')requests.push(req.url())})
  await page.route('**/api/**', route => route.fulfill({json:{providers:[],materials:[],messages:[],references:[],mode:'ephemeral',solvers:[],templates:[]}}))
  await page.route('**/api/case/practice',route=>route.fulfill({json:{cases:[{case_name:'my_practice',case_path:'/test/pool-copy'}],source_available:true,issue:'',suggested_case_name:'pool_fire_roof_practice_2'}}))
  await page.route('**/api/case/practice/status?**',route=>route.fulfill({json:status()}))
  await page.route('**/api/case/practice/advance',route=>{
    if(currentIndex===1&&!roofPassed) return route.fulfill({status:422,json:{detail:{stage:'learning-evidence',message:'Roof is not present in the saved Case.'}}})
    currentIndex++
    return route.fulfill({json:status()})
  })
  await page.goto(`${baseURL}/__pool_test.html`)
})

async function loadTestCase(page) {
  await page.evaluate(()=>{
    window.poolTest.workflow.geometry={case_path:'/test/pool-copy',bounds:{min:[-0.5,0,-0.01],max:[0.5,1,0.01]},
      params:{source:'openfoam-blockmesh',dimensionality:{dimensionality:2,empty_axis:'z'},learning_lesson:{id:'pool-fire-2d-roof',version:'2.0.0'}}}
  })
  await expect(page.getByText('Meet your workspace',{exact:true})).toBeVisible()
}

test('Tutorial card resumes on click and offers new or saved practices in its options', async ({page})=>{
  const errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  let created, mesh
  await page.route('**/api/case/practice/create',route=>{
    created=route.request().postDataJSON()
    return route.fulfill({json:{case_path:'/test/new-practice',case_name:created.case_name}})
  })
  await page.route('**/api/blockmesh/generate',route=>{
    mesh=route.request().postDataJSON()
    return route.fulfill({json:{generated:true}})
  })
  const card = page.getByTestId('pool-fire-tutorial-card')
  await expect(page.getByRole('heading', {name:'Tutorial',exact:true})).toBeVisible()
  await expect(page.getByLabel('Practice Case name')).toBeHidden()
  await expect.poll(()=>card.locator('img').evaluate(img=>img.naturalWidth)).toBe(448)
  for(const width of [1400,390]){
    await page.setViewportSize({width,height:950})
    const cover = await card.locator('img').boundingBox()
    expect(cover.width).toBeLessThanOrEqual(180)
    expect(cover.height).toBe(cover.width)
    expect((await card.boundingBox()).width).toBeLessThanOrEqual(180)
    const heading = await card.getByText('Pool fire 2D', {exact:true}).boundingBox()
    expect(heading.y).toBeGreaterThanOrEqual(cover.y+cover.height)
    await expect(card).not.toContainText('OpenFOAM v2206')
    await expect(card).not.toContainText('Roof + temperature probes')
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)
    await page.screenshot({path:path.join(artifacts,`practice-launch-${width}.png`),fullPage:true})
  }
  await page.getByRole('button',{name:'Open Pool fire 2D tutorial'}).click()
  await expect.poll(()=>page.evaluate(()=>window.poolTest.state.start)).toBe('/test/pool-copy')
  expect(requests).toEqual([])
  await page.getByRole('button',{name:'Tutorial options'}).click()
  await page.getByRole('button',{name:'New practice…',exact:true}).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.getByLabel('Practice Case name').fill('my_new_lesson')
  await page.getByRole('button',{name:'Create practice',exact:true}).click()
  await expect.poll(()=>page.evaluate(()=>window.poolTest.state.start)).toBe('/test/new-practice')
  await expect(page.getByRole('dialog')).toBeHidden()
  expect(created).toEqual({case_name:'my_new_lesson'})
  expect(mesh).toEqual({case_path:'/test/new-practice',confirm:true})
  await page.getByRole('button',{name:'Tutorial options'}).click()
  await page.getByRole('button',{name:'my_practice',exact:true}).click()
  expect(await page.evaluate(()=>window.poolTest.state.start)).toBe('/test/pool-copy')
  expect(requests.filter(url=>/solver\//.test(url))).toEqual([])
  expect(errors).toEqual([])
})

test('first visit creates the starting copy and mesh with one card click, without AI or solver', async ({page})=>{
  const writes=[]
  await page.route('**/api/case/practice',route=>route.fulfill({json:{cases:[],source_available:true,issue:'',suggested_case_name:'pool_fire_roof_practice'}}))
  for (const endpoint of ['case/practice/create','blockmesh/generate']) {
    await page.route(`**/api/${endpoint}`,route=>{
      writes.push([endpoint,route.request().postDataJSON()])
      return route.fulfill({json:{case_name:'pool_fire_roof_practice',case_path:'/test/new-practice'}})
    })
  }
  await page.reload()
  await page.getByRole('button',{name:'Open Pool fire 2D tutorial'}).click()
  await expect.poll(()=>page.evaluate(()=>window.poolTest.state.start)).toBe('/test/new-practice')
  expect(writes).toEqual([
    ['case/practice/create',{case_name:'pool_fire_roof_practice'}],
    ['blockmesh/generate',{case_path:'/test/new-practice',confirm:true}],
  ])
  expect(requests.length).toBe(2)
})

test('options close on Escape/outside click; cancelling new practice does not create a Case', async ({page})=>{
  const options=page.getByRole('button',{name:'Tutorial options'})
  await options.click()
  await expect(options).toHaveAttribute('aria-expanded','true')
  await page.keyboard.press('Escape')
  await expect(options).toHaveAttribute('aria-expanded','false')
  await options.click()
  await page.getByRole('heading',{name:'Tutorial',exact:true}).click()
  await expect(options).toHaveAttribute('aria-expanded','false')
  await options.click()
  await page.getByRole('button',{name:'New practice…',exact:true}).click()
  await expect(page.getByLabel('Practice Case name')).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toBeHidden()
  expect(requests).toEqual([])
})

test('heading plus offers the server-available name; polling preserves a custom name', async ({page})=>{
  await page.clock.install()
  let suggested = 'pool_fire_roof_practice_2', reads = 0
  await page.route('**/api/case/practice', route => {
    reads++
    return route.fulfill({json:{cases:[],source_available:true,issue:'',suggested_case_name:suggested}})
  })
  await page.reload()
  await page.getByRole('button',{name:'New practice',exact:true}).click()
  await expect(page.getByLabel('Practice Case name')).toHaveValue(suggested)
  await page.getByLabel('Practice Case name').fill('my_own_lesson')
  const before = reads
  suggested = 'pool_fire_roof_practice_3'
  await page.clock.fastForward(5100)
  await expect.poll(()=>reads).toBeGreaterThan(before)
  await expect(page.getByLabel('Practice Case name')).toHaveValue('my_own_lesson')
  await page.getByRole('button',{name:'Cancel',exact:true}).click()
  await page.getByRole('button',{name:'New practice',exact:true}).click()
  await expect(page.getByLabel('Practice Case name')).toHaveValue(suggested)
  for(const width of [1400,390]){
    await page.setViewportSize({width,height:900})
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)
    await page.screenshot({path:path.join(artifacts,`practice-naming-${width}.png`),fullPage:true})
  }
  expect(requests).toEqual([])
})

test('name collision opens naming dialog and never retries or meshes without confirmation', async ({page})=>{
  await page.clock.install()
  let reads = 0, attempts = [], collision = true
  await page.route('**/api/case/practice',route=>{
    reads++
    return route.fulfill({json:{cases:[],source_available:true,issue:'',suggested_case_name:'pool_fire_roof_practice_2'}})
  })
  await page.route('**/api/case/practice/create',route=>{
    attempts.push(route.request().postDataJSON())
    return collision
      ? route.fulfill({status:409,json:{detail:{stage:'practice-name-conflict',message:'Case name is already in use. The existing Case is unchanged.',suggested_case_name:'pool_fire_roof_practice_3'}}})
      : route.fulfill({json:{case_name:'pool_fire_roof_practice_3',case_path:'/test/new-practice-3'}})
  })
  await page.route('**/api/blockmesh/generate',route=>route.fulfill({json:{generated:true}}))
  await page.reload()
  await page.getByRole('button',{name:'Open Pool fire 2D tutorial'}).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('alert')).toContainText('already in use')
  await expect(page.getByLabel('Practice Case name')).toHaveValue('pool_fire_roof_practice_3')
  const before = reads
  await page.clock.fastForward(5100)
  await expect.poll(()=>reads).toBeGreaterThan(before)
  await expect(dialog.getByRole('alert')).toContainText('already in use')
  await expect(page.getByLabel('Practice Case name')).toHaveValue('pool_fire_roof_practice_3')
  expect(requests.length).toBe(1)
  expect(attempts).toEqual([{case_name:'pool_fire_roof_practice_2'}])
  collision = false
  await dialog.getByRole('button',{name:'Create practice',exact:true}).click()
  await expect.poll(()=>page.evaluate(()=>window.poolTest.state.start)).toBe('/test/new-practice-3')
  await expect(dialog).toBeHidden()
  expect(attempts).toEqual([{case_name:'pool_fire_roof_practice_2'},{case_name:'pool_fire_roof_practice_3'}])
  expect(requests.length).toBe(3)
})

test('a runtime conflict is not renamed or retried as a naming conflict', async ({page})=>{
  await page.route('**/api/case/practice/create',route=>route.fulfill({status:409,json:{detail:'Stock v2206 runtime unavailable.'}}))
  await page.getByRole('button',{name:'New practice',exact:true}).click()
  await page.getByLabel('Practice Case name').fill('keep_my_name')
  await page.getByRole('button',{name:'Create practice',exact:true}).click()
  await expect(page.getByRole('dialog').getByRole('alert')).toContainText('runtime unavailable')
  await expect(page.getByLabel('Practice Case name')).toHaveValue('keep_my_name')
  expect(requests.length).toBe(1)
})

test('failed starting mesh preserves the new Case as a resumable practice', async ({page})=>{
  await page.route('**/api/case/practice/create',route=>route.fulfill({json:{case_name:'new_lesson',case_path:'/test/new-lesson'}}))
  await page.route('**/api/blockmesh/generate',route=>route.fulfill({status:422,json:{detail:'Starting mesh failed.'}}))
  await page.getByRole('button',{name:'New practice',exact:true}).click()
  await page.getByLabel('Practice Case name').fill('new_lesson')
  await page.getByRole('button',{name:'Create practice',exact:true}).click()
  await expect(page.getByRole('dialog').getByRole('alert')).toContainText('The new Case is preserved')
  await page.getByRole('button',{name:'Cancel',exact:true}).click()
  await page.getByRole('button',{name:'Tutorial options'}).click()
  await page.getByRole('button',{name:'new_lesson',exact:true}).click()
  await expect.poll(()=>page.evaluate(()=>window.poolTest.state.start)).toBe('/test/new-lesson')
  expect(requests.length).toBe(2)
})

test('missing tutorial source blocks creation but does not block opening a saved practice',async({page})=>{
  await page.route('**/api/case/practice',route=>route.fulfill({json:{
    cases:[],source_available:false,issue:'Stock v2206 tutorial is not configured.'}}))
  await page.reload()
  await expect(page.getByText('Stock v2206 tutorial is not configured.')).toBeVisible()
  await expect(page.getByRole('button',{name:'Open Pool fire 2D tutorial'})).toBeDisabled()
  await page.route('**/api/case/practice',route=>route.fulfill({json:{
    cases:[{case_name:'my_practice',case_path:'/test/pool-copy'}],source_available:false,issue:''}}))
  await page.reload()
  await page.getByRole('button',{name:'Open Pool fire 2D tutorial'}).click()
  await expect.poll(()=>page.evaluate(()=>window.poolTest.state.start)).toBe('/test/pool-copy')
  await page.getByRole('button',{name:'Tutorial options'}).click()
  await expect(page.getByRole('button',{name:'New practice…',exact:true})).toBeDisabled()
  expect(requests).toEqual([])
})

test('sequential walkthrough checks saved evidence, focuses sections and sends an unsent roof annotation',async({page})=>{
  await loadTestCase(page)
  await expect(page.getByRole('button',{name:'Reviewed, continue'})).toBeDisabled()
  await page.getByRole('button',{name:'Open Geometry and BC',exact:true}).click()
  expect(await page.evaluate(()=>window.poolTest.state.node)).toBe('geom_params')
  await page.getByRole('button',{name:'Reviewed, continue'}).click()
  await expect(page.getByText('Draw a roof above the fire',{exact:true})).toBeVisible()
  await page.getByRole('button',{name:'Check & continue'}).click()
  await expect(page.getByRole('alert')).toContainText('Roof is not present')
  await page.getByRole('button',{name:'Screenshot + AI',exact:true}).click()
  await expect(page.locator('textarea').last()).toHaveValue('Add a wall here, 0.5 m wide and 0.1 m thick.')
  expect(await page.evaluate(()=>window.poolTest.state.annotation.tool)).toBe('rectangle')
  expect(await page.evaluate(()=>window.poolTest.state.submitted)).toBe(null)
  await page.screenshot({path:path.join(artifacts,'practice-roof-annotation.png'),fullPage:true})
  await page.keyboard.press('Escape')
  await page.evaluate(()=>{window.poolTest.state.open=false})
  roofPassed=true
  await page.getByRole('button',{name:'Check & continue'}).click()
  await expect(page.getByText('Inspect the new wall',{exact:true})).toBeVisible()
  expect(await page.evaluate(()=>window.poolTest.state.node)).toBe('bc_ceilingBlockWall')
  await page.evaluate(()=>{window.poolTest.workflow.geometry=null})
  await loadTestCaseResume(page)
  await expect(page.getByText('Inspect the new wall',{exact:true})).toBeVisible()
  expect(requests.filter(url=>/copilot\/(plan|continue)|solver\//.test(url))).toEqual([])
})

async function loadTestCaseResume(page) {
  await page.evaluate(()=>{
    window.poolTest.workflow.geometry={case_path:'/test/pool-copy',bounds:{min:[-0.5,0,-0.01],max:[0.5,1,0.01]},
      params:{source:'openfoam-blockmesh',dimensionality:{dimensionality:2,empty_axis:'z'},learning_lesson:{id:'pool-fire-2d-roof',version:'2.0.0'}}}
  })
}

test('probes are annotation-driven; lesson never inserts devices by itself',async({page})=>{
  currentIndex=6; roofPassed=true
  await loadTestCaseResume(page)
  await expect(page.getByText('Mark three temperature probes',{exact:true})).toBeVisible()
  await page.getByRole('button',{name:'Screenshot + AI',exact:true}).click()
  await expect(page.locator('textarea').last()).toHaveValue(/Add temperature probes at these three marks/)
  expect(await page.evaluate(()=>window.poolTest.state.annotation.tool)).toBe('circle')
  expect(await page.evaluate(()=>window.poolTest.workflow.monitors.probes)).toEqual([])
})

test('solver tutorial prepares an exact external request without execution and ignores late completion after Case switch',async({page})=>{
  currentIndex=7;roofPassed=true
  await loadTestCaseResume(page)
  const before=await page.evaluate(()=>JSON.stringify(window.poolTest.workflow))
  await page.getByRole('button',{name:'Prepare AI request'}).click()
  expect(await page.evaluate(()=>window.poolTest.state.draftRequest)).toEqual({casePath:'/test/pool-copy',text:'Run for 3 s and save temperatures every 0.1 s.'})
  await expect(page.getByText('Request ready. Review it in your current Codex chat.')).toBeVisible()
  expect(await page.evaluate(()=>JSON.stringify(window.poolTest.workflow))).toBe(before)
  await page.evaluate(()=>{window.poolTest.state.deferDraft=true})
  await page.getByRole('button',{name:'Prepare AI request'}).click()
  await page.evaluate(()=>{window.poolTest.workflow.geometry={...window.poolTest.workflow.geometry,case_path:'/test/other'}})
  await expect(page.getByText('Request ready. Review it in your current Codex chat.')).toHaveCount(0)
  await page.evaluate(()=>window.completeTutorialDraft(true))
  await expect(page.getByText('Request ready. Review it in your current Codex chat.')).toHaveCount(0)
  expect(requests.filter(url=>/copilot\/(plan|continue)|solver\//.test(url))).toEqual([])
})

for(const mode of ['mesh','results']) test(`${mode} screenshot marks prepare exact external image/context without model or Case application`,async({page})=>{
  currentIndex=1;await loadTestCaseResume(page)
  await page.evaluate(mode=>{window.poolTest.state.geometryContext={view:{mode,source:mode==='results'?'benchmark':'mesh',run_id:mode==='results'?'fixture-run':null,field:'T',time:4.01},geometry:{source:'openfoam-blockmesh'}}},mode)
  await page.getByRole('button',{name:'Screenshot + AI',exact:true}).click()
  const before=await page.evaluate(()=>JSON.stringify(window.poolTest.workflow))
  const canvas=page.getByTestId('annotation-stage'),box=await canvas.boundingBox()
  expect(box).not.toBeNull()
  for (const [tool,x] of [['Arrow',0.2],['Rectangle',0.55]]) {
    await page.getByRole('button',{name:tool,exact:true}).click()
    await page.mouse.move(box.x+box.width*x,box.y+box.height*0.25);await page.mouse.down()
    await page.mouse.move(box.x+box.width*(x+0.2),box.y+box.height*0.5);await page.mouse.up()
    await page.getByRole('button',{name:'Later',exact:true}).click()
  }
  await page.getByPlaceholder(/^e.g. The horizontal line/).fill('Review this field in external chat before changing any settings.')
  expect(await page.evaluate(()=>window.poolTest.state.submitted)).toBeNull()
  await page.getByRole('button',{name:'Prepare for external chat',exact:true}).click()
  const task=await page.evaluate(()=>window.poolTest.state.submitted)
  expect(task.request.case_path).toBe('/test/pool-copy')
  expect(task.request.image_data_url).toMatch(/^data:image\/png;base64,/)
  expect(Buffer.from(task.request.image_data_url.split(',')[1],'base64').byteLength).toBeGreaterThan(1000)
  expect(task.request.geometry_context.view).toMatchObject({mode,field:'T',time:4.01})
  expect(task.request.geometry_context.geometry.source).toBe('openfoam-blockmesh')
  expect(task.request.annotations.map(mark=>mark.tool)).toEqual(['arrow','rectangle'])
  expect(task.request.annotations[0].points).toHaveLength(3);expect(task.request.annotations[1].points).toHaveLength(5)
  expect(task.userIntent).toContain('Review this field in external chat')
  expect(await page.evaluate(()=>JSON.stringify(window.poolTest.workflow))).toBe(before)
  expect(requests).toEqual([])
})

test('Project Tutorials opens the practice cover in a separate workspace without starting a task',async({page:project})=>{
  const writes=[]
  project.context().on('request', req => {
    const path = new URL(req.url()).pathname
    if (req.method() === 'POST' && ['/api/codex-bridge/ui/register', '/api/codex-bridge/ui/poll'].includes(path)) return
    if (path.startsWith('/api/') && !['GET','HEAD'].includes(req.method())) writes.push(path)
  })
  await project.context().route('**/api/**',route=>route.fulfill({json:{cases:[],source_available:false,solvers:[],templates:[]}}))
  await project.goto(`${baseURL}/__pool_app.html`)
  await project.getByRole('button',{name:'Templates',exact:true}).click()
  const gallery=project.getByRole('dialog',{name:'Templates',exact:true})
  await gallery.getByRole('button',{name:'Tutorials',exact:true}).click()
  const popup=project.waitForEvent('popup')
  await gallery.getByRole('link',{name:/Pool fire 2D/}).click()
  const page=await popup
  await expect(gallery).toBeVisible()
  await expect(page.getByRole('button',{name:'Open Pool fire 2D tutorial'})).toBeDisabled()
  await expect(page.getByRole('heading',{name:'Tutorial',exact:true})).toBeVisible()
  await expect(page.getByRole('button',{name:'Open Pool fire 2D tutorial'})).toBeVisible()
  await expect.poll(()=>page.getByTestId('pool-fire-tutorial-card').locator('img').evaluate(img=>img.naturalWidth)).toBe(448)
  await expect(page.getByLabel('Practice Case name')).toBeHidden()
  await expect(page.getByRole('navigation',{name:'Pool fire tutorial steps'})).toHaveCount(0)
  await page.screenshot({path:path.join(artifacts,'practice-app-home.png'),fullPage:true})
  expect(writes).toEqual([])
  await page.close()
  console.log(`Practice browser evidence: ${artifacts}`)
})

import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const rotor = 'simple-rotor-tutorial'
const ventola = 'electronics-cooling-ventola'
const identity = { case_path: '/cases/rotor', case_revision: 'a'.repeat(64),
  plan_revision: 'b'.repeat(64), shared_revision: 'c'.repeat(64) }
const ready = { state:'ready', ticket:'1'.repeat(64), run_id:'', available:true }
const running = { ...ready, state:'running', stage:'mesh', ticket:'2'.repeat(64), run_id:'isolated', current:'blockMesh' }
const meshReady = { ...running, state:'mesh_ready', ticket:'3'.repeat(64), current:'',
  mesh:{ mesh_ok:true, cells:6376, rotor_cells:3976, ami_faces:[168,160] } }
const complete = { ...meshReady, state:'complete', stage:'solve', solve:{
  steps:250, end_time_s:0.05, max_courant:0.08246, probes:[
    { x_m:0.03, U_m_s:[0,0.0433861,0] }, { x_m:0.042, U_m_s:[0,-0.01066568,0] },
  ],
} }
let server, url

test.beforeAll(async () => {
  server = await createServer({ configFile:false, root, server:{host:'127.0.0.1',port:0},
    plugins:[vue(), {
      name:'trial-test',
      resolveId: id => id === 'virtual:trial-test' ? '\0virtual:trial-test' : null,
      configureServer(s) {
        s.middlewares.use('/__trial', (_req, res) => {
          res.setHeader('Content-Type', 'text/html')
          res.end('<style>body{font-family:system-ui}#app{max-width:370px}</style><div id="app"></div><script type="module" src="/@id/virtual:trial-test"></script>')
        })
      },
      load(id) {
        if (id !== '\0virtual:trial-test') return
        return [
          "import {createApp,h,reactive} from 'vue'",
          "import Trial from '/src/components/ProjectTrial.vue'",
          'const input = '+JSON.stringify(identity),
          'const state=window.fixture=reactive({shown:true, disabled:false, context:{case_path:input.case_path,',
          'case_revision:input.case_revision,plan:{revision:input.plan_revision}, shared:{revision:input.shared_revision},',
          'observed:{template:location.search.slice(1)}}})',
          "createApp({render:()=>state.shown?h(Trial,{context:state.context,disabled:state.disabled}):null}).mount('#app')",
        ].join('\n')
      },
    }] })
  await server.listen()
  url = 'http://127.0.0.1:'+server.httpServer.address().port+'/__trial?'
})
test.afterAll(async () => server?.close())

async function mount(page, template, response, lang='en') {
  const requests = []
  await page.addInitScript(lang => localStorage.setItem('ofw:ui-language:v1',lang),lang)
  await page.route('**/api/case/plan/trial', async route => {
    const request = route.request()
    expect(request.method()).toEqual('POST')
    expect(request.headers()['x-workbench-ui']).toBe('1')
    const body = request.postDataJSON()
    requests.push(body)
    const data = await response(body)
    if (data.status) return route.fulfill(data)
    await route.fulfill({json:data})
  })
  await page.goto(url+template)
  await page.waitForFunction(()=>window.fixture)
  return requests
}

async function confirm(page, action) {
  await page.getByTestId('trial-'+action).click()
  await page.getByTestId('trial-confirm').click()
}

test('mesh and solve require separate confirmations, poll only while running and show real probe units', async ({page}) => {
  test.setTimeout(20000)
  let row=ready
  const calls=await mount(page,rotor,({action})=>{
    if(action==='mesh')row=running
    if(action==='solve')row=complete
    return row
  })
  await page.getByTestId('trial-mesh').click()
  await page.getByTestId('trial-back').click()
  expect(calls).toEqual([{...identity,action:'status'}])
  await confirm(page,'mesh')
  await expect(page.getByRole('status')).toHaveText('blockMesh')
  expect(calls[1]).toEqual({...identity,action:'mesh',confirm:true,ticket:ready.ticket})
  row=meshReady
  await expect(page.getByTestId('trial-mesh-summary')).toContainText('6,376')
  await expect(page.getByTestId('trial-mesh-summary')).toContainText('168 / 160')
  expect(calls[2]).toEqual({...identity,action:'status'})
  await confirm(page,'solve')
  await expect(page.getByTestId('trial-solve-summary')).toContainText('0.05 s')
  await expect(page.getByTestId('trial-solve-summary')).toContainText('-0.010666')
  await expect(page.getByTestId('trial-solve-summary')).toContainText('42 mm')
  await expect(page.getByText(/Periodicity is unverified/)).toBeVisible()
  await page.getByTestId('project-trial').screenshot({path:test.info().outputPath('rotor-summary.png')})
  expect(calls[3]).toEqual({...identity,action:'solve',confirm:true,ticket:meshReady.ticket})
  await expect(page.getByTestId('trial-mesh')).toHaveCount(0)
  await expect(page.getByTestId('trial-solve')).toHaveCount(0)
  await page.waitForTimeout(2150)
  expect(calls).toHaveLength(4)
})

test('Ventola shows region counts, temperatures and signed outward flow imbalance in a narrow panel', async ({page}) => {
  await page.setViewportSize({width:290,height:720})
  const calls=await mount(page,ventola,()=>({...complete,
    mesh:{mesh_ok:true,cells:1440814,regions:[{region:'air',cells:1407580},{region:'aluminium',cells:33234}]},
    solve:{iterations:10,monitor_scope:'aluminium/heat_source',max_T_K:343.06232118,
      inlet_mass_kg_s:-0.0636876,outlet_mass_kg_s:0.063688658332},
  }),'zh-CN')
  const panel=page.getByTestId('project-trial')
  for(const value of ['1,440,814','1,407,580','33,234','加热面','69.91 °C','343.06 K','1.058e-6 kg/s','尚未验证收敛']) {
    await expect(panel).toContainText(value)
  }
  expect(await panel.evaluate(el=>el.scrollWidth<=el.clientWidth)).toBe(true)
  await panel.screenshot({path:test.info().outputPath('ventola-summary.png')})
  expect(calls.map(r=>r.action)).toEqual(['status'])
})

test('disabled controls, failed trials and explicit cancellation never start a retry automatically',async({page})=>{
  let row={...ready,state:'failed',error:'Check local runtime.'}
  const calls=await mount(page,rotor,({action})=>{
    if(action==='mesh')row=running
    if(action==='cancel')row={...running,stopping:true}
    return row
  })
  await expect(page.getByRole('alert')).toHaveText('Check local runtime.')
  await page.getByTestId('trial-mesh').click()
  await page.evaluate(()=>{window.fixture.disabled=true})
  await expect(page.getByTestId('trial-confirm')).toHaveCount(0)
  await expect(page.getByTestId('trial-mesh')).toBeDisabled()
  await page.evaluate(()=>{window.fixture.disabled=false})
  await confirm(page,'mesh')
  await confirm(page,'cancel')
  await expect(page.getByRole('status')).toHaveText('Stopping…')
  await expect(page.getByTestId('trial-cancel')).toHaveCount(0)
  row={...running,state:'cancelled'}
  await expect(page.getByTestId('trial-mesh')).toContainText('new copy')
  expect(calls.map(r=>r.action)).toEqual(['status','mesh','cancel','status'])
  expect(calls[2]).toEqual({...identity,action:'cancel',ticket:running.ticket,confirm:true})
})

test('conflict permits status refresh only and changed revisions cancel the pending action',async({page})=>{
  const calls=await mount(page,rotor,({action})=>action==='mesh'?
    {status:409,json:{detail:'The Plan changed.'}}:ready)
  await confirm(page,'mesh')
  await expect(page.getByRole('alert')).toContainText('The Plan changed.')
  await page.getByTestId('trial-refresh').click()
  await page.getByTestId('trial-mesh').click()
  await page.evaluate(()=>{window.fixture.context.plan.revision='d'.repeat(64)})
  await expect(page.getByTestId('trial-confirm')).toHaveCount(0)
  await expect(page.getByTestId('trial-mesh')).toBeEnabled()
  expect(calls.at(-1)).toEqual({...identity,plan_revision:'d'.repeat(64),action:'status'})
})

test('unsupported or unavailable case stays hidden, reasons are readable and unmount stops polling',async({page})=>{
  let row={available:false}
  const calls=await mount(page,'unknown',()=>row)
  await expect(page.getByTestId('project-trial')).toHaveCount(0)
  expect(calls).toEqual([])
  await page.evaluate(id=>{window.fixture.context.observed.template=id},ventola)
  await expect.poll(()=>calls.length).toBe(1)
  await expect(page.getByTestId('project-trial')).toHaveCount(0)
  row={available:false,reason:'Choose a local VM.'}
  await page.evaluate(id=>{window.fixture.context.observed.template=id},rotor)
  await expect(page.getByTestId('project-trial')).toContainText(row.reason)
  row=running
  await page.evaluate(()=>{window.fixture.context.case_path='/cases/another'})
  await expect(page.getByRole('status')).toHaveText('blockMesh')
  await page.evaluate(()=>{window.fixture.shown=false})
  await page.waitForTimeout(2150)
  expect(calls.map(r=>r.action)).toEqual(['status','status','status'])
})

test('the cursor snaps to recorded rotor samples by pointer and keyboard without emitting actions', async ({ page }) => {
  const samples = Array.from({length:25}, (_,i) => [(i+1)/500, i/500-0.02, 0.013-i/1000])
  const series = {kind:'rotor', source:'postProcessing/velocity_samples/0/U', samples}
  const calls = await mount(page, rotor, () => ({...complete, solve:{...complete.solve,series}}))
  const cursor = page.getByTestId('trial-cursor'), scrubber = page.getByRole('slider')
  await expect(cursor).toHaveText('0.050 s')
  await scrubber.hover()
  await expect(cursor).toHaveText('0.026 s')
  await scrubber.press('ArrowRight')
  await expect(cursor).toHaveText('0.028 s')
  await scrubber.press('Home')
  await expect(cursor).toHaveText('0.002 s')
  await expect(scrubber).toHaveAttribute('aria-valuetext',/30 mm -0.020000/)
  const rect = await scrubber.boundingBox()
  await page.mouse.move(rect.x+3, rect.y+10)
  await page.mouse.down()
  await page.mouse.move(rect.x+rect.width+5, rect.y+2)
  await page.mouse.up()
  await expect(cursor).toHaveText('0.050 s')
  await expect(page.getByTestId('trial-solve-summary')).toContainText('0.05 s')
  expect(calls).toEqual([{...identity,action:'status'}])
})

test('the aluminium log range remains distinct from the temperature monitor and incomplete traces stay hidden', async ({ page }) => {
  await page.setViewportSize({width:290,height:720})
  const series = {kind:'ventola',source:'log.chtMultiRegionSimpleFoam',
    samples:Array.from({length:10},(_,i)=>[i+1,310+i,335+i])}
  const row = {...complete, mesh:null,solve:{iterations:10,monitor_scope:'aluminium',max_T_K:343.26226,
    inlet_mass_kg_s:-0.0636876,outlet_mass_kg_s:0.063688658332,series}}
  await mount(page,ventola,()=>row,'zh-CN')
  const chart = page.getByTestId('trial-series')
  await expect(chart).toContainText('铝区温度日志 (K)')
  await expect(chart).toContainText('344.00')
  await expect(page.getByTestId('trial-solve-summary')).toContainText('343.26 K')
  expect(await chart.evaluate(el=>el.scrollWidth<=el.clientWidth)).toBe(true)
  await page.getByRole('slider').press('Home')
  await expect(page.getByTestId('trial-cursor')).toHaveText('迭代 1')
  await expect(chart).toContainText('335.00')
  series.samples.pop()
  await page.evaluate(()=>{window.fixture.context.case_path='/cases/short'})
  await expect(chart).toHaveCount(0)
  await expect(page.getByTestId('trial-solve-summary')).toContainText('343.26 K')
})

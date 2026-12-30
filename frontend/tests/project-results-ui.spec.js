import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath } from 'node:url'
import { readFile } from 'node:fs/promises'
import { handoff, startingPlan } from '../src/lib/confirmedPlan.js'

const root=fileURLToPath(new URL('../',import.meta.url))
const casePath='/fixtures/isolated/dp3'
const draftKey='ofw:plan-design:v1:'+casePath
let server,url
test.beforeAll(async()=>{
  server=await createServer({configFile:false,root,server:{host:'127.0.0.1',port:0},plugins:[vue(),{
    name:'project-results-test',
    configureServer(s){
      s.middlewares.use('/__plan',(_req,res)=>{
        res.setHeader('Content-Type','text/html')
        res.end([
          '<!doctype html><style>*{box-sizing:border-box}body{font:14px system-ui;max-width:1080px;margin:10px auto;padding:12px}</style>',
          '<div id="app"></div><script type="module" src="/@id/virtual:case-plan-test"></script>'
        ].join(''))
      })
    },
    resolveId:id=>id==='virtual:case-plan-test'?'\0virtual:case-plan-test':null,
    load(id){
      if(id!=='\0virtual:case-plan-test')return
      return [
          "import {createApp} from 'vue'",
          "import Design from '/src/components/InteractiveDesign.vue'",
          "import {writeConfirmedSeed} from '/src/lib/confirmedPlan.js'",
          'const context=await (await fetch("/api/case/plan/interactive")).json()',
          'window.setProposal=seed=>writeConfirmedSeed(context.case_path,seed)',
          'const seed=sessionStorage.getItem("propose")',
          'if(seed){window.setProposal(JSON.parse(seed));sessionStorage.removeItem("propose")}',
          'createApp(Design,{context,guided:true}).mount("#app")',
      ].join('\n')
    }
  }]})
  await server.listen()
  url='http://127.0.0.1:'+server.httpServer.address().port+'/__plan'
})
test.afterAll(async()=>server?.close())

function makeSeed(model){
  const plan=startingPlan(model,en=>en)
  return handoff({plan,planId:'12345678-1234-4000-8000-000000000001',version:2,brief:plan.title}).seed
}
const mesh={mesh_ok:true,cells:576,points:975}
const sample=[.04,1e-5,1.0000000003e-5]
const channel={state:'complete',stage:'solve',kind:'channel',ticket:'secret-ticket',available:true,run_id:'test-copy',mesh,
  solve:{steps:8,time_s:.04,inlet_flow_m3_s:sample[1],outlet_flow_m3_s:sample[2],max_courant:.09,pressure_drop_m2_s2:.001,
    series:{kind:'channel',source:'postProcessing/{inletQ,outletQ}/0/surfaceFieldValue.dat',
      samples:Array.from({length:8},(_,i)=>[(i+1)*.005,sample[1],sample[2]])}}}

async function fixture(page,{model='channel',saved=false,propose=true,lang='zh-CN',template,trial}={}){
  const seed=makeSeed(model)
  const values=model==='channel'?{...seed.fields,flow_m3_s:8e-6}:
    model==='mixer'?{omega_rad_s:6.2832}:{...seed.fields,heat_source_power_w:56.64}
  const initial={model,values,materials:'',boundaries:'',objects:[],physics:'',brief:'',goals:[],sweep:null}
  const fields=Object.keys(values)
  const catalog={models:{[model]:{fields,kinds:[],en:model,zh:model}},
    fields:Object.fromEntries(fields.map(id=>[id,{en:id,zh:id,unit:seed.model==='channel'?'m':'W'}]))}
  if(model==='channel'){
    catalog.fields.flow_m3_s.unit='m³/s'
    catalog.fields.outlet_m2_s2.unit='m²/s²'
  }
  const context={case_path:casePath,case_revision:'aaaa',catalog,
    plan:{revision:'bbbb',document:{title:'Project',design:saved?initial:null}},
    observed:{template:template??seed.template,initial},shared:{revision:'cccc',design:null},review:{changes:[]}}
  const calls=[],errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  await page.addInitScript(({propose,seed,lang})=>{
    if(propose&&!sessionStorage.getItem('once')){
      sessionStorage.setItem('once','yes')
      sessionStorage.setItem('propose',JSON.stringify(seed))
    }
    localStorage.setItem('ofw:ui-language:v1',lang)
  },{propose,seed,lang})
  await page.route('**/api/**',async route=>{
    const req=route.request(), path=new URL(req.url()).pathname
    if(path==='/api/case/plan/interactive')return route.fulfill({json:context})
    if(path==='/api/codex-bridge/binding')return route.fulfill({json:{}})
    const body=req.postDataJSON()
    calls.push(body)
    if(path==='/api/case/plan'&&req.method()==='PUT'){
      context.plan={revision:'updated',document:body.document}
      return route.fulfill({json:{}})
    }
    expect(path).toBe('/api/case/plan/trial')
    expect(req.headers()['x-workbench-ui']).toBe('1')
    const response=trial?trial(body):channel
    return route.fulfill(response.status?response:{json:response})
  })
  await page.goto(url)
  await expect.poll(async()=>errors.length?errors.join(' | '):await page.getByTestId('project-steps').isVisible(),{timeout:8000}).toBe(true)
  return {calls,context,errors,seed}
}

function checkSeed(model,key,wanted){
  return async({page})=>{
    const {calls,errors}=await fixture(page,{model})
    await expect(page.getByTestId('confirmed-plan-review')).toContainText('已确认方案')
    await expect(page.getByTestId('plan-brief')).toHaveValue('')
    expect(await page.evaluate(key=>localStorage.getItem(key),draftKey)).toBeNull()
    await page.getByTestId('apply-confirmed-plan').click()
    await expect(page.locator('[data-field="'+key+'"]')).toHaveValue(wanted)
    if(model==='cooling'){
      await page.getByTestId('plan-step-3').click()
      await expect(page.getByTestId('goal-0')).toHaveAttribute('aria-pressed','true')
      await expect(page.locator('.parameter input')).toHaveValue('85')
    }
    await page.reload()
    await expect(page.getByTestId('project-steps')).toBeVisible()
    await expect(page.getByTestId('confirmed-plan-review')).toHaveCount(0)
    await page.getByTestId('plan-step-2').click()
    await expect(page.locator('[data-field="'+key+'"]')).toHaveValue(wanted)
    expect(calls).toEqual([])
    expect(errors).toEqual([])
  }
}
test('review a confirmed channel seed once, preserve the draft on reload',checkSeed('channel','flow_m3_s','0.6'))
test('review a confirmed cooling seed once, preserve the draft on reload',checkSeed('cooling','heat_source_power_w','70'))
test('review a confirmed mixer seed once, preserve the draft on reload',checkSeed('mixer','omega_rad_s','-60'))

test('manual edits, a replaced transfer and a saved design prevent proposal overwrite',async({page})=>{
  const {calls,errors,seed}=await fixture(page)
  await page.evaluate(seed=>window.setProposal({...seed,version:3}),seed)
  await page.getByTestId('apply-confirmed-plan').click()
  await expect(page.getByTestId('confirmed-plan-review')).toContainText('已变化')
  await page.getByTestId('plan-brief').fill('Only what I typed.')
  await page.reload()
  await expect(page.getByTestId('plan-brief')).toHaveValue('Only what I typed.')
  await expect(page.getByTestId('confirmed-plan-review')).toContainText('无法直接覆盖')
  await expect(page.getByTestId('apply-confirmed-plan')).toHaveCount(0)
  expect(calls).toEqual([])
  expect(errors).toEqual([])
})

test('generic channel has no teaching writer or trial',async({page})=>{
  const {calls,errors}=await fixture(page,{template:'',saved:true,lang:'en'})
  await expect(page.getByTestId('project-steps')).toContainText('Plan only')
  await expect(page.getByTestId('apply-confirmed-plan')).toHaveCount(0)
  await expect(page.getByTestId('prepare-foam')).toHaveCount(0)
  await expect(page.getByTestId('project-trial')).toHaveCount(0)
  expect(calls).toEqual([])
  expect(errors).toEqual([])
})

test('changing area and choosing a speed creates one draft, no automatic trial',async({page})=>{
  const {calls,errors}=await fixture(page)
  await page.getByTestId('apply-confirmed-plan').click()
  await expect(page.getByTestId('channel-speed')).toContainText('0.025 m/s')
  await page.getByTestId('plan-step-1').click()
  await expect(page.locator('[data-field="length_m"]')).toHaveValue('300')
  await page.locator('[data-field="height_m"]').fill('20')
  await page.getByTestId('plan-step-2').click()
  await expect(page.getByTestId('channel-speed')).toContainText('0.0125 m/s')
  await page.getByRole('button',{name:'0.015 m/s'}).click()
  await expect(page.locator('[data-field="flow_m3_s"]')).toHaveValue('0.72')
  await page.getByRole('button',{name:'核对方案'}).click()
  await expect(page.getByTestId('plan-diff')).toContainText('0.000012 m³/s')
  expect(calls).toEqual([])
  await page.getByRole('button',{name:'确认保存方案'}).click()
  await expect(page.getByTestId('interactive-design')).toContainText('方案已保存')
  expect(calls).toHaveLength(1)
  expect(calls[0].document.design.values).toMatchObject({flow_m3_s:.000012,height_m:.02})
  expect(errors).toEqual([])
})

test('channel needs separate confirmations, report refreshes evidence and opens offline',async({page})=>{
  let failure=false
  let status={available:true,kind:'channel',state:'ready',ticket:'ready'}
  const {calls,errors}=await fixture(page,{saved:true,trial:body=>{
    if(failure)return {status:409,json:{detail:'Changed Plan'}}
    if(body.action==='mesh')status={...status,state:'mesh_ready',mesh,ticket:'mesh',run_id:'test-copy'}
    if(body.action==='solve')status=channel
    return status
  }})
  await expect(page.getByTestId('confirmed-plan-review')).toContainText('无法直接覆盖')
  await expect(page.getByTestId('apply-confirmed-plan')).toHaveCount(0)
  await expect(page.getByTestId('project-trial')).toContainText('v2306')
  await page.getByTestId('trial-mesh').click()
  expect(calls.map(c=>c.action)).toEqual(['status'])
  await page.getByTestId('trial-confirm').click()
  await expect(page.getByTestId('trial-mesh-summary')).toContainText('576')
  await page.getByTestId('trial-solve').click()
  expect(calls.map(c=>c.action)).toEqual(['status','mesh'])
  await page.getByTestId('trial-confirm').click()
  await page.getByTestId('open-trial-results').click()
  await expect(page.getByTestId('plan-step-5')).toHaveAttribute('aria-current','step')
  await expect(page.getByTestId('project-trial')).toContainText('尚未验证稳态压降')
  await expect(page.getByTestId('trial-solve-summary')).toContainText('0.001 m²/s²')
  await expect(page.getByTestId('trial-cursor')).toHaveText('0.040 s')
  await page.getByTestId('trial-scrubber').press('Home')
  await expect(page.getByTestId('trial-cursor')).toHaveText('0.005 s')
  await page.getByTestId('project-steps').screenshot({path:test.info().outputPath('project-channel.png')})
  const downloadPromise=page.waitForEvent('download')
  await page.getByTestId('trial-export').click()
  const download=await downloadPromise
  const filename=test.info().outputPath('trial.html')
  await download.saveAs(filename)
  const html=await readFile(filename,'utf8')
  expect(html).not.toMatch(/<script|secret-ticket|\/fixtures|localhost/i)
  expect(calls.map(c=>c.action)).toEqual(['status','mesh','solve','status'])
  const report=await page.context().newPage()
  await report.goto('file://'+filename)
  await expect(report.locator('h1')).toHaveText('通道流')
  await expect(report.locator('polyline')).toHaveCount(2)
  await report.locator('summary').click()
  await expect(report.locator('tbody tr')).toHaveCount(8)
  await report.setViewportSize({width:345,height:800})
  expect(await report.evaluate(()=>document.body.scrollWidth<=innerWidth)).toBe(true)
  await report.close()
  failure=true
  await page.getByTestId('trial-export').click()
  await expect(page.getByRole('alert')).toContainText('输入已变化')
  await page.getByTestId('plan-step-2').click()
  await page.locator('[data-field="flow_m3_s"]').fill('0.7')
  await expect(page.getByTestId('plan-step-5')).toHaveCount(0)
  expect(errors).toEqual([])
})

import {test,expect} from '@playwright/test'
import {createServer} from 'vite'
import vue from '@vitejs/plugin-vue'
import {mkdtempSync,mkdirSync} from 'node:fs'
import {tmpdir} from 'node:os'
import path from 'node:path'
import {fileURLToPath} from 'node:url'
import {emptySystems} from '../src/lib/customSystems.js'

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..')
const evidence=process.env.PREPFOAM_PARAMETER_STUDY_EVIDENCE || path.join(tmpdir(),'ofw-parameter-study-evidence')
mkdirSync(evidence,{recursive:true})
let server,url
test.beforeAll(async()=>{
  server=await createServer({configFile:false,envFile:false,root,cacheDir:mkdtempSync(path.join(tmpdir(),'ofw-study-ui-')),server:{host:'127.0.0.1',port:0,watch:null},plugins:[vue(),{
    name:'study-fixture',configureServer(s){s.middlewares.use('/__study',(_,res)=>{res.setHeader('Content-Type','text/html');res.end('<div id="app"></div><script type="module" src="/@id/virtual:study"></script>')})},resolveId:id=>id==='virtual:study'?'\0virtual:study':null,
    load:id=>id==='\0virtual:study'?`import{createApp,h,reactive}from'vue';import Project from'/src/components/ProjectSchematic.vue';import Panel from'/src/components/ParameterStudyPanel.vue';import'/src/style.css';window.studyFixture=reactive({mode:new URLSearchParams(location.search).get('mode')||'panel',path:'/fixture/A',id:'study_one',events:[],workflow:{caseName:'Fixture',geometry:{case_path:'/fixture/A',params:{source:'external'}},solverConfig:{application:'simpleFoam'}}});createApp({render:()=>studyFixture.mode==='panel'?h(Panel,{casePath:studyFixture.path,instanceId:studyFixture.id,onOpenWorkspace:e=>studyFixture.events.push(e)}):h(Project,{workflow:studyFixture.workflow,evidence:{case_path:'/fixture/A',revision:'inputs-0'},saveControlState:{disabled:true},onOpenWorkspace:e=>studyFixture.events.push(e)})}).mount('#app');`:null,
  }]});await server.listen();url='http://127.0.0.1:'+server.httpServer.address().port+'/__study'
})
test.afterAll(async()=>{await server?.close()})
const definition=(path='/fixture/A')=>({schema_version:1,name:'Cooling study',baseline_case_path:path,baseline_revision:'inputs-0',parameters:[],points:[],metrics:[],max_parallel:1,notes:''})
function report(document,revision='study-0'){
  return {case_path:document.baseline_case_path,instance_id:'study_one',definition:structuredClone(document),document_revision:revision,input_revision:'inputs-0',baseline_current:true,bindings:{},rows:document.points.map(p=>({...p,state:'unbound',case_path:'',metrics:{},comparable:false})),summary:{total:document.points.length,done:0,active:0,failed:0,best_point_id:null}}
}
async function routes(page,{prepared=false,lostSave=false,holdRead=null,evidenceMode=''}={}){
  let document=definition(),revision='study-0',project=emptySystems(),projectRevision='project-0',receipt=null,readCount=0
  const writes=[],computes=[]
  if(prepared){document.parameters=[{id:'p1',name:'Speed',unit:'m/s',values:[0,1],configuration_path:''}];document.points=[{id:'dp_a',name:'DP001',values:{p1:0}},{id:'dp_b',name:'DP002',values:{p1:1}}];document.metrics=[{id:'m1',name:'Pressure loss',unit:'Pa',source:'latest-native',path:'postProcessing/outlet/0/value.dat',series:'deltaP',coordinate:null,goal:'minimize',lower:null,upper:null}]}
  await page.route('**/api/case/environment?**',r=>r.fulfill({json:{status:'unbound',record:null}}))
  await page.route('**/api/systems/solver-state?**',r=>r.fulfill({json:{requested_case_path:'/fixture/A',systems:{}}}))
  await page.route('**/api/solver/runtime-catalog?**',r=>r.fulfill({json:{status:'unbound',solvers:[]}}))
  await page.route('**/api/solver/list',r=>r.fulfill({json:{solvers:[]}}))
  await page.route('**/api/systems/project',r=>{project=r.request().postDataJSON().document;projectRevision='project-1';return r.fulfill({json:{document:project,revision:projectRevision,input_revision:'inputs-0'}})})
  await page.route('**/api/systems/project?**',r=>r.fulfill({json:{project:{document:project,revision:projectRevision,input_revision:'inputs-0'}}}))
  await page.route('**/api/systems/study-state?**',r=>r.fulfill({json:{requested_case_path:'/fixture/A',studies:{}}}))
  await page.route('**/api/systems/study-cases?**',r=>r.fulfill({json:{cases:[{case_path:'/fixture/A',name:'Baseline',revision:'inputs-0'},{case_path:'/fixture/point',name:'Point Case',revision:'point-revision'}]}}))
  await page.route('**/api/systems/study?**',async r=>{
    readCount++;const path=new URL(r.request().url()).searchParams.get('case_path')
    if(holdRead&&readCount===1)await holdRead
    const data=report({...document,baseline_case_path:path},revision);data.instance_id=new URL(r.request().url()).searchParams.get('instance_id');data.requested_case_path=path
    if(prepared){data.rows=data.rows.map((row,index)=>({...row,state:'done',case_path:'/fixture/point'+index,application:'pimpleFoam',metrics:{m1:{value:index,coordinate:1,source_id:'native:job'+index,current:true}},comparable:true,feasible:true}));data.summary={...data.summary,done:2,best_point_id:'dp_a'}}
    if(evidenceMode){
      data.rows.forEach(row=>{row.screening_only=true;row.output_evidence='verified'})
      data.summary.best_point_id=null
      if(evidenceMode==='changed'){
        Object.assign(data.rows[0],{comparable:false,output_evidence:'changed'})
        data.summary.unverified_outputs=true
      } else data.summary.screening_point_id='dp_a'
    }
    return r.fulfill({json:data})
  })
  await page.route('**/api/systems/study',r=>{
    const request=r.request().postDataJSON();writes.push(request)
    if(request.command.mode==='grid')return r.fulfill({json:{result:{points:request.command.parameters[0].values.map((v,index)=>({id:'dp_'+index,name:'DP00'+(index+1),values:{[request.command.parameters[0].id]:v}}))}}})
    if(request.command.mode==='save'){document=request.command.definition;revision='study-1'}
    receipt={status:'applied',request,result:{...report(document,revision)}}
    return lostSave?r.abort('failed'):r.fulfill({json:receipt})
  })
  await page.route('**/api/systems/study-operation?**',r=>{expect(new URL(r.request().url()).searchParams.get('request_id')).toBe(receipt.request.request_id);return r.fulfill({json:receipt})})
  page.on('request',r=>{if(r.url().includes('/api/')&&r.method()!=='GET'&&!r.url().endsWith('/systems/study')&&!r.url().endsWith('/systems/project'))computes.push(r.url())})
  return {writes,computes,changeSaved(){document.parameters[0].name='Changed speed';document.parameters[0].values=[99,1];document.points[0].values.p1=99;revision='study-2'},get reads(){return readCount},get project(){return project}}
}

test('Parameter study palette creates one draggable research card and opens its design point workspace',async({page})=>{
  const calls=await routes(page)
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/systems/external-tools', route => route.fulfill({ contentType:'text/html', body:'<!doctype html><title>Proxy fallback</title>' }))
  await page.goto(url+'?mode=project')
  const palette=page.getByTestId('parameter-study-palette');await expect(palette).toBeEnabled();await expect(palette).toHaveAttribute('draggable','true');await palette.click()
  await expect.poll(()=>calls.project.instances.length).toBe(1)
  const id=calls.project.instances[0].id,card=page.locator('[data-system="'+id+'"]')
  await expect(card.locator('[data-stage]')).toHaveCount(3)
  await card.getByRole('button',{name:/Design points/}).click()
  await expect(page.getByRole('dialog',{name:'Parameter study',exact:true})).toBeVisible()
  expect(errors).toEqual([])
  expect(calls.computes).toEqual([])
})

test('Parameter study generates a bounded design point table and saves the complete definition without computing',async({page})=>{
  const calls=await routes(page);await page.goto(url)
  const panel=page.getByRole('dialog',{name:'Parameter study',exact:true})
  await expect(panel.locator('.section-help-panel:popover-open')).toHaveCount(0)
  await panel.getByRole('button',{name:'Study definition',exact:true}).click()
  await panel.getByRole('button',{name:'+ Parameter',exact:true}).click()
  await panel.getByRole('textbox',{name:'Parameter name p1',exact:true}).fill('Speed')
  await panel.getByRole('textbox',{name:'Selected values p1',exact:true}).fill('0, 1, 2')
  await panel.getByRole('textbox',{name:'Selected values p1',exact:true}).press('Tab')
  await panel.getByRole('button',{name:'Generate design-point grid',exact:true}).click()
  await expect.poll(()=>calls.writes.length).toBe(1)
  await panel.getByRole('button',{name:'Save',exact:true}).click()
  await expect.poll(()=>calls.writes.length).toBe(2)
  expect(calls.writes[1].command.definition.points).toHaveLength(3)
  await panel.getByRole('button',{name:'Design points',exact:true}).click()
  await expect(panel.getByRole('button',{name:'DP003',exact:true})).toBeVisible()
  expect(calls.computes).toEqual([])
})

test('Parameter study distinguishes screening from changed output without a best label',async({page})=>{
  for(const evidenceMode of ['screening','changed']){
    await page.unrouteAll({behavior:'wait'})
    await routes(page,{prepared:true,evidenceMode})
    await page.goto(url)
    const panel=page.getByRole('dialog',{name:'Parameter study',exact:true})
    await expect(panel.locator('tbody tr').first()).toContainText(evidenceMode==='changed'?'Output changed':'Screening only')
    await panel.getByRole('button',{name:'Comparison',exact:true}).click()
    await expect(panel).toContainText(evidenceMode==='changed'?'Ranking paused':'Screening leader')
    await expect(panel).not.toContainText('Best current feasible candidate')
  }
})

test('Parameter study comparisons preserve zero metrics and open the selected independent Case',async({page})=>{
  const calls=await routes(page,{prepared:true});await page.goto(url)
  const panel=page.getByRole('dialog',{name:'Parameter study',exact:true})
  await expect(panel.getByRole('button',{name:'DP001',exact:true})).toBeVisible()
  const row=panel.locator('tbody tr').first();await expect(row).toContainText('Current metrics');await expect(row.locator('td').nth(2)).toHaveText('0')
  await panel.getByRole('button',{name:'Comparison',exact:true}).click()
  await expect(panel.locator('.study-comparison > svg[role=group] circle')).toHaveCount(2)
  await expect(panel).toContainText('Best current feasible candidate · Pressure loss')
  await page.screenshot({path:path.join(evidence,'comparison-en.png'),fullPage:true})
  await panel.getByRole('button',{name:'DP002: 1, 1',exact:true}).click()
  await panel.getByRole('button',{name:'Geometry',exact:true}).click()
  expect(await page.evaluate(()=>studyFixture.events.at(-1))).toMatchObject({targetCasePath:'/fixture/point1',cell:'Geometry',id:'foam-generic'})
  expect(calls.computes).toEqual([])
})

test('Parameter study lost save response recovers the original request without a second write',async({page})=>{
  const calls=await routes(page,{lostSave:true});await page.goto(url)
  const panel=page.getByRole('dialog',{name:'Parameter study',exact:true})
  await panel.getByRole('button',{name:'Study definition',exact:true}).click()
  await panel.getByRole('textbox',{name:'Name',exact:true}).fill('Retained sweep')
  await panel.getByRole('button',{name:'Save',exact:true}).click()
  await expect(panel.getByRole('button',{name:'Check original request',exact:true})).toBeEnabled()
  await panel.getByRole('button',{name:'Check original request',exact:true}).click()
  await expect(panel.getByRole('button',{name:'Check original request',exact:true})).toHaveCount(0)
  await expect(panel.getByRole('textbox',{name:'Name',exact:true})).toHaveValue('Retained sweep')
  expect(calls.writes).toHaveLength(1)
})

test('Parameter study ignores a late Case read and retains the active Case draft',async({page})=>{
  let release;const holdRead=new Promise(resolve=>{release=resolve})
  const calls=await routes(page,{holdRead});await page.goto(url)
  await expect.poll(()=>calls.reads).toBe(1)
  await page.evaluate(()=>{studyFixture.path='/fixture/B'})
  const panel=page.getByRole('dialog',{name:'Parameter study',exact:true})
  await panel.getByRole('button',{name:'Study definition',exact:true}).click()
  await panel.getByRole('textbox',{name:'Name',exact:true}).fill('B unsaved study')
  release();await expect.poll(()=>calls.reads).toBe(2)
  await expect(panel.getByRole('textbox',{name:'Name',exact:true})).toHaveValue('B unsaved study')
  expect(calls.writes).toHaveLength(0)
})

test('Parameter study stays available in Chinese at a narrow Codex sidebar width',async({page})=>{
  await page.setViewportSize({width:760,height:900})
  await page.addInitScript(()=>localStorage.setItem('ofw:ui-language:v1','zh-CN'))
  const calls=await routes(page)
  await page.goto(url+'?mode=project')
  await page.locator('.study-mobile-entry').click()
  await expect.poll(()=>calls.project.instances.length).toBe(1)
  const id=calls.project.instances[0].id
  await page.locator('[data-system="'+id+'"] [data-stage="Design points"]').click()
  const panel=page.getByRole('dialog',{name:'参数研究',exact:true})
  await expect(panel).toBeVisible()
  await panel.getByRole('button',{name:'研究定义',exact:true}).click()
  await expect(panel.getByRole('button',{name:'生成设计点网格',exact:true})).toBeVisible()
  const bounds=await panel.boundingBox();expect(bounds.x).toBeGreaterThanOrEqual(0);expect(bounds.x+bounds.width).toBeLessThanOrEqual(760)
  await page.screenshot({path:path.join(evidence,'definition-zh-narrow.png'),fullPage:true})
  expect(calls.computes).toEqual([])
})


test('Parameter study hides mismatched observations after another editor changes its saved definition',async({page})=>{
  const calls=await routes(page,{prepared:true});await page.goto(url)
  const panel=page.getByRole('dialog',{name:'Parameter study',exact:true})
  await expect(panel.locator('tbody tr').first().locator('td').nth(2)).toHaveText('0')
  calls.changeSaved()
  await panel.getByRole('button',{name:'Refresh observations',exact:true}).click()
  await expect(panel.getByRole('status')).toContainText('Saved study changed elsewhere')
  await expect(panel.locator('tbody tr').first().locator('td').nth(2)).toHaveText('—')
  await expect(panel.getByRole('button',{name:'Export CSV',exact:true})).toBeDisabled()
  await panel.getByRole('button',{name:'Comparison',exact:true}).click()
  await expect(panel.locator('.study-comparison > svg[role=group]')).toHaveCount(0)
  await expect(panel).not.toContainText('Best current feasible candidate')
  await panel.getByRole('button',{name:'Load saved definition',exact:true}).click()
  await panel.getByRole('button',{name:'Design points',exact:true}).click()
  await expect(panel.getByRole('columnheader',{name:/Changed speed/})).toBeVisible()
  await expect(panel.locator('tbody tr').first().locator('td').first()).toHaveText('99')
  expect(calls.writes).toHaveLength(0)
})

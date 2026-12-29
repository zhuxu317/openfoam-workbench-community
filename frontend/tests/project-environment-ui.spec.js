import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..')
const evidence=mkdtempSync(path.join(tmpdir(),'ofw-env-project-'))
let server,url
test.beforeAll(async()=>{
 server=await createServer({configFile:false,envFile:false,root,cacheDir:path.join(evidence,'vite'),server:{host:'127.0.0.1',port:0,watch:null},plugins:[vue(),{
  name:'project-environment-fixture',configureServer(s){s.middlewares.use('/__environment',(_,res)=>{res.setHeader('Content-Type','text/html');res.end('<div id="app"></div><script type="module" src="/@id/virtual:project-environment"></script>')})},
  resolveId:id=>id==='virtual:project-environment'?'\0virtual:project-environment':null,
  load(id){if(id!=='\0virtual:project-environment')return;return `import{createApp,h,reactive}from'vue';import Panel from'/src/components/ProjectEnvironment.vue';import LanguageSelector from'/src/components/LanguageSelector.vue';import'/src/style.css';window.environmentFixture=reactive({path:'/fixture/A'});createApp({render:()=>h('main',[h(LanguageSelector),h(Panel,{casePath:environmentFixture.path})])}).mount('#app');`}
 }]});await server.listen();url=`http://127.0.0.1:${server.httpServer.address().port}/__environment`
})
test.afterAll(async()=>{await server?.close()})
const fixture=()=>({revision:'r0',case_revision:'c0',status:'unbound',record:null,application:'simpleFoam',
 inventory:{runtimes:[{id:'stock-2506',version:'v2506',configured:true,release_channel:'unclassified'},{id:'stock-2606',version:'v2606',configured:true,release_channel:'prerelease',package_version:'2606.0~rc2-1'}]},
 catalog:{versions:['v2206','v2306','v2406','v2506','v2606'],capabilities:[{id:'native-flow',label:'Native flow',version:'1.0.0',scope:'Prepared native inputs',qualification:'Startup is not convergence'}],knowledge:[{id:'opencfd-reference-2506',label:'OpenCFD v2506 reference index',version:'1.0.0',versions:['v2506'],entries:[{title:'v2506 release overview',url:'https://www.openfoam.com/news/main-news/openfoam-v2506',summary:'Official release overview'}]}]}})
async function open(page){await page.goto(url);await page.getByRole('button',{name:'Environment and capabilities'}).click();await expect(page.getByTestId('project-environment-manager')).toBeVisible()}

test('Project binds a stock environment and pinned knowledge without writing native settings',async({page})=>{
 const calls=[],state=fixture()
 await page.route('**/api/case/environment**',route=>{
  const req=route.request(),kind=new URL(req.url()).pathname.split('/').at(-1)
  if(req.method()==='GET')return route.fulfill({json:state})
  const body=req.postDataJSON();calls.push({kind,body})
  if(kind==='preview')return route.fulfill({json:{binding:{id:'stock-2506',version:'v2506',release_channel:'unclassified'},packages:{capabilities:[{}],knowledge:[{}]},case_revision:'c0',preview_hash:'review-1',scope:'Metadata only'}})
  state.record={selection:body.selection,binding:{id:'stock-2506',version:'v2506'}};state.status='bound';state.revision='r1';return route.fulfill({json:state})
 })
 await open(page)
 await page.getByLabel('OpenFOAM installation').selectOption('stock-2506')
 await page.getByRole('tab',{name:'Knowledge packages',exact:true}).click()
 await page.getByRole('checkbox',{name:/OpenCFD v2506 reference index/}).check()
 await page.getByRole('button',{name:'Preview binding',exact:true}).click()
 await expect(page.getByRole('region',{name:'Environment preview'})).toBeVisible()
 await page.getByRole('button',{name:'Save environment binding',exact:true}).click()
 await expect(page.getByRole('button',{name:'Environment and capabilities'})).toContainText('v2506')
 expect(calls.map(row=>row.kind)).toEqual(['preview','save'])
 expect(calls[1].body.selection.knowledge).toEqual(['opencfd-reference-2506'])
 expect(calls[1].body.expected_revision).toBe('r0');expect(calls[1].body.preview_hash).toBe('review-1')
 await page.screenshot({path:path.join(evidence,'project-environment-knowledge.png')})
 console.log('Project environment evidence:',evidence)
})

test('Project environment conflict keeps its draft and RC label remains explicit',async({page})=>{
 const calls=[],state=fixture()
 await page.route('**/api/case/environment**',route=>{
  const req=route.request();if(req.method()==='GET')return route.fulfill({json:state})
  const kind=new URL(req.url()).pathname.split('/').at(-1);calls.push(kind)
  if(kind==='save')return route.fulfill({status:409,json:{detail:'Environment changed elsewhere; retain the draft and refresh.'}})
  return route.fulfill({json:{binding:{id:'stock-2606',version:'v2606',release_channel:'prerelease'},packages:{capabilities:[{}],knowledge:[]},case_revision:'c0',preview_hash:'review-rc',scope:'Metadata only'}})
 })
 await open(page);await page.getByLabel('OpenFOAM installation').selectOption('stock-2606')
 await expect(page.getByText(/Package: 2606.0~rc2-1/)).toBeVisible()
 await page.getByRole('checkbox',{name:'Accept this RC-labelled installation'}).check()
 await page.getByRole('button',{name:'Preview binding',exact:true}).click();await page.getByRole('button',{name:'Save environment binding',exact:true}).click()
 await expect(page.getByRole('alert')).toContainText('Environment changed elsewhere')
 await expect(page.getByLabel('OpenFOAM installation')).toHaveValue('stock-2606')
 await expect(page.getByRole('checkbox',{name:'Accept this RC-labelled installation'})).toBeChecked()
 expect(calls).toEqual(['preview','save'])
})

test('Project rejects late environment previews after switching Case and keeps FM inspection only',async({page})=>{
 let pending
 await page.route('**/api/case/environment**',route=>{
  if(route.request().method()!=='GET'){pending=route;return}
  const state=fixture();if(new URL(route.request().url()).searchParams.get('case_path')==='/fixture/B')state.status='migration_required'
  return route.fulfill({json:state})
 })
 await open(page);await page.getByLabel('OpenFOAM installation').selectOption('stock-2506');await page.getByRole('button',{name:'Preview binding',exact:true}).click()
 await expect.poll(()=>Boolean(pending)).toBe(true)
 await page.evaluate(()=>{environmentFixture.path='/fixture/B'})
 await pending.fulfill({json:{binding:{version:'v2506'},packages:{capabilities:[],knowledge:[]},case_revision:'old',preview_hash:'old'}})
 await page.getByRole('button',{name:'Environment and capabilities'}).click()
 await expect(page.getByText(/FM FireFOAM support is retired/)).toBeVisible()
 await expect(page.getByRole('region',{name:'Environment preview'})).toHaveCount(0)
 await expect(page.getByRole('button',{name:'Preview binding',exact:true})).toBeDisabled()
 await expect(page.getByRole('button',{name:'Save environment binding',exact:true})).toBeDisabled()
})

test('Project runtime changes retain incompatible references until explicit removal and invalidate the old preview',async({page})=>{
 const state=fixture(),calls=[]
 state.record={selection:{runtime_id:'stock-2506',capabilities:['native-flow'],knowledge:['opencfd-reference-2506'],accept_prerelease:false},binding:{id:'stock-2506',version:'v2506'}}
 state.catalog.knowledge.push({...state.catalog.knowledge[0],id:'opencfd-reference-2606',label:'OpenCFD v2606 reference index',versions:['v2606']})
 await page.route('**/api/case/environment**',route=>{
  if(route.request().method()==='GET')return route.fulfill({json:state})
  const body=route.request().postDataJSON();calls.push(body)
  return route.fulfill({json:{binding:{id:body.selection.runtime_id,version:body.selection.runtime_id==='stock-2606'?'v2606':'v2506'},packages:{capabilities:[{}],knowledge:[{}]},case_revision:'c0',preview_hash:'new-preview',scope:'Metadata only'}})
 })
 await open(page);await page.getByRole('button',{name:'Preview binding',exact:true}).click()
 await expect(page.getByRole('button',{name:'Save environment binding',exact:true})).toBeEnabled()
 await page.getByLabel('OpenFOAM installation').selectOption('stock-2606')
 await expect(page.getByRole('button',{name:'Save environment binding',exact:true})).toBeDisabled()
 await page.getByRole('checkbox',{name:'Accept this RC-labelled installation'}).check()
 await page.getByRole('tab',{name:'Knowledge packages',exact:true}).click()
 await expect(page.getByText('A selected knowledge package is for another version.',{exact:false})).toBeVisible()
 await page.getByRole('button',{name:'Remove incompatible references',exact:true}).click()
 await page.getByRole('checkbox',{name:/OpenCFD v2606 reference index/}).check()
 await page.getByRole('button',{name:'Preview binding',exact:true}).click()
 await expect(page.getByRole('button',{name:'Save environment binding',exact:true})).toBeEnabled()
 expect(calls).toHaveLength(2)
 expect(calls[0].selection.knowledge).toEqual(['opencfd-reference-2506'])
 expect(calls[1].selection.knowledge).toEqual(['opencfd-reference-2606'])
 expect(calls[1].selection.accept_prerelease).toBe(true)
})

test('Project Environment language switching preserves a reviewed draft and sends no binding writes',async({page})=>{
 const state=fixture(),calls=[]
 await page.route('**/api/case/environment**',route=>{
  if(route.request().method()==='GET')return route.fulfill({json:state})
  calls.push(route.request().postDataJSON())
  return route.fulfill({json:{binding:{id:'stock-2506',version:'v2506'},packages:{capabilities:[{}],knowledge:[]},case_revision:'c0',preview_hash:'same-preview',scope:'Metadata only'}})
 })
 await open(page);await page.getByLabel('OpenFOAM installation').selectOption('stock-2506')
 await page.getByRole('button',{name:'Preview binding',exact:true}).click()
 await expect(page.getByRole('button',{name:'Save environment binding',exact:true})).toBeEnabled()
 const before=await page.evaluate(()=>sessionStorage.getItem('ofw:project-environment:v1:'+encodeURIComponent('/fixture/A')))
 await page.getByTestId('language-selector').selectOption('zh-CN')
 await expect(page.getByRole('dialog',{name:'项目环境与功能包',exact:true})).toBeVisible()
 await expect(page.getByLabel('OpenFOAM 安装')).toHaveValue('stock-2506')
 await expect(page.getByRole('button',{name:'保存环境绑定',exact:true})).toBeEnabled()
 await page.getByTestId('language-selector').selectOption('en')
 await expect(page.getByRole('button',{name:'Save environment binding',exact:true})).toBeEnabled()
 expect(await page.evaluate(()=>sessionStorage.getItem('ofw:project-environment:v1:'+encodeURIComponent('/fixture/A')))).toBe(before)
 expect(calls).toHaveLength(1)
})

function teachingFixture() {
 const state=fixture()
 state.setup={status:'unbound'}
 state.target={host:'local',files_host:'local',files_path:'/fixture/A',compute_host:'local',compute_mode:'workbench',blocker:''}
 state.application='pimpleFoam'
 state.requirements={source:'template',application:'pimpleFoam',version:'v2206',capabilities:['native-flow'],issue:''}
 state.inventory.runtimes.unshift({id:'stock-2206',version:'v2206',configured:true})
 return state
}

test('Teaching profile before controlDict allows inspection, review, cancellation and explicit binding', async({page})=>{
 const state=teachingFixture(), calls=[]
 const tools={solver_available:true,checkmesh_available:true,blockmesh_available:true,dictionary_available:true}
 const binding={id:'stock-2206',version:'v2206',application:'pimpleFoam'}
 await page.route('**/api/case/environment**',route=>{
  const req=route.request(), path=new URL(req.url()).pathname
  if(path.endsWith('/inspect'))return route.fulfill({json:{runtime:{status:'identity_verified',...tools},application:'pimpleFoam'}})
  if(req.method()==='GET')return route.fulfill({json:state})
  const body=req.postDataJSON()
  calls.push({path,...body})
  if(path.endsWith('/save'))return route.fulfill({json:{...state,status:'bound',setup:{status:'ready'},record:{binding,selection:body.selection}}})
  return route.fulfill({json:{binding,tools,target:state.target,packages:{capabilities:[{}],knowledge:[]},case_revision:'c0',preview_hash:'verified'}})
 })
 await open(page)
 const host=page.getByTestId('environment-target')
 await expect(host).toContainText('Saved template')
 await expect(host).toContainText('pimpleFoam · v2206')
 const choice=page.getByLabel('OpenFOAM installation')
 await expect(choice).toHaveValue('stock-2206')
 const preview=page.getByRole('button',{name:'Preview binding',exact:true})
 const save=page.getByRole('button',{name:'Save environment binding',exact:true})
 await choice.selectOption('stock-2506')
 await expect(preview).toBeDisabled()
 await choice.selectOption('stock-2206')
 await page.getByRole('button',{name:'Check installation'}).click()
 await expect(page.getByTestId('environment-tools')).toContainText('✓ blockMesh')
 await expect(page.getByTestId('environment-tools')).toContainText('✓ checkMesh')
 await preview.click()
 await expect(save).toBeEnabled()
 await page.getByRole('button',{name:'Cancel preview'}).click()
 await expect(save).toHaveCount(0)
 await expect(choice).toHaveValue('stock-2206')
 expect(calls.map(c=>c.path)).toEqual(['/api/case/environment/preview'])
 await preview.click()
 await save.click()
 await expect(save).toHaveCount(0)
 expect(calls.map(c=>c.path)).toEqual(['/api/case/environment/preview','/api/case/environment/preview','/api/case/environment/save'])
 expect(calls.at(-1)).toMatchObject({case_path:'/fixture/A',case_revision:'c0',preview_hash:'verified'})
})

test('A remote deployment never offers a local installation, even if a stale local inventory arrives',async({page})=>{
 const state=teachingFixture()
 Object.assign(state.target,{compute_mode:'slurm',compute_host:'compute-site',blocker:'remote_workbench_required'})
 const writes=[]
 await page.route('**/api/case/environment**',route=>{
  if(route.request().method()!=='GET')writes.push(route.request().url())
  return route.fulfill({json:state})
 })
 await open(page)
 await expect(page.getByTestId('environment-target')).toContainText('compute-site · Slurm')
 await expect(page.getByTestId('environment-target')).toContainText('No files transferred')
 await expect(page.getByLabel('OpenFOAM installation')).toBeHidden()
 await expect(page.getByRole('button',{name:'Preview binding',exact:true})).toHaveCount(0)
 expect(writes).toEqual([])
})

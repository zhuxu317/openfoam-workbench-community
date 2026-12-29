import {test,expect} from '@playwright/test'
import {createServer} from 'vite'
import vue from '@vitejs/plugin-vue'
import {mkdtempSync,mkdirSync} from 'node:fs'
import {tmpdir} from 'node:os'
import path from 'node:path'
import {fileURLToPath} from 'node:url'

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..')
const evidence=process.env.PREPFOAM_CASE_SAVE_EVIDENCE?path.join(process.env.PREPFOAM_CASE_SAVE_EVIDENCE,'turbomachinery'):mkdtempSync(path.join(tmpdir(),'ofw-turbo-'))
mkdirSync(evidence,{recursive:true})
let server,url
test.beforeAll(async()=>{
  server=await createServer({configFile:false,envFile:false,root,cacheDir:path.join(evidence,'vite'),server:{host:'127.0.0.1',port:0,watch:null},plugins:[vue(),{
    name:'turbomachinery-fixture',configureServer(s){s.middlewares.use('/__turbo',(_,res)=>{res.setHeader('Content-Type','text/html');res.end('<div id="app"></div><script type="module" src="/@id/virtual:turbo"></script>')})},
    resolveId:id=>id==='virtual:turbo'?'\0virtual:turbo':null,
    load(id){if(id!=='\0virtual:turbo')return;return `import{createApp,h,reactive}from'vue';import Panel from'/src/components/CustomSystemPanel.vue';import Project from'/src/components/ProjectSchematic.vue';import{setLanguage}from'/src/i18n/index.js';import{useCustomSystems}from'/src/lib/customSystems.js';import'/src/style.css';const project=new URLSearchParams(location.search).has('project');window.turboFixture=reactive({path:'/fixture/rotor',selected:'',creating:true,opened:[],openCase:0});window.setFixtureLanguage=setLanguage;createApp({setup(){const library=project?null:useCustomSystems(()=>turboFixture.path);return()=>project?h(Project,{workflow:{geometry:turboFixture.path?{case_path:turboFixture.path,params:{source:'fixture'}}:null,solverConfig:{application:'simpleFoam'}},saveControlState:{disabled:true,status:'Saved'},onOpenWorkspace:value=>turboFixture.opened.push(value),onLoadCase:()=>turboFixture.openCase++}):h(Panel,{library,casePath:turboFixture.path,instanceId:turboFixture.selected,creating:turboFixture.creating,onCreated:id=>{turboFixture.selected=id;turboFixture.creating=false}})}}).mount('#app');`}
  }]});await server.listen();url=`http://127.0.0.1:${server.httpServer.address().port}/__turbo`
})

test('legacy schema upgrade is an explicit draft and preserves missing saved dimensions',async({page})=>{
  const definitions=[{name:'blade_count',label:'Blade count',kind:'number'},
    {name:'tip_radius',label:'Tip radius',kind:'number'},
    {name:'mesh_rotation_model',label:'Rotation model',kind:'string'},
    {name:'mesh_rotor_patch',label:'Rotor upstream AMI patch',kind:'string'},
    {name:'mesh_stator_patch',label:'Stator upstream AMI patch',kind:'string'}]
  const added=[{name:'mesh_rotor_downstream_patch',label:'Rotor downstream AMI patch',kind:'string'},
    {name:'mesh_stator_downstream_patch',label:'Stator downstream AMI patch',kind:'string'}]
  const legacy={id:'workbench.turbomachinery',name:'Turbomachinery',version:'1.1.0',ports:[],parameters:definitions}
  const current={...legacy,version:'1.2.0',parameters:[...definitions,...added]}
  const template={id:legacy.id,plugin:{manifest:current},values:{blade_count:8,tip_radius:.1,mesh_rotation_model:'mrf',mesh_rotor_patch:'rotorInterface',mesh_stator_patch:'statorInterface',mesh_rotor_downstream_patch:'rotorDownstreamInterface',mesh_stator_downstream_patch:'statorDownstreamInterface'}}
  let saves=0,state={document:{schema_version:1,hidden_systems:[],plugins:[{manifest:legacy}],instances:[{id:'rotor_a',type_id:legacy.id,title:'Legacy rotor',values:{blade_count:12,mesh_rotation_model:'ami',mesh_rotor_patch:'savedUpstreamRotor',mesh_stator_patch:'savedUpstreamStator'},design_variables:[]}],links:[],positions:{},artifacts:[]},revision:'1'.repeat(64),input_revision:'a'.repeat(64),artifact_states:{}}
  await page.route('**/api/**',route=>{
    const request=route.request(),pathname=new URL(request.url()).pathname
    if(pathname==='/api/systems/templates')return route.fulfill({json:{templates:[template]}})
    if(pathname==='/api/systems/project'){
      if(request.method()==='PUT'){saves++;state={...state,document:request.postDataJSON().document,revision:'2'.repeat(64)}}
      return route.fulfill({json:request.method()==='PUT'?state:{project:state}})
    }
    return route.fulfill({status:404,json:{detail:'Unexpected native request'}})
  })
  await page.goto(url)
  await page.evaluate(()=>{window.turboFixture.selected='rotor_a';window.turboFixture.creating=false})
  await expect(page.getByRole('spinbutton',{name:'Tip radius',exact:true})).toHaveValue('')
  await page.getByRole('tab',{name:'Rotation & mesh',exact:true}).click()
  await expect(page.getByRole('textbox',{name:'Rotor downstream AMI patch',exact:true})).toHaveCount(0)
  await page.getByRole('button',{name:'Upgrade built-in System schema',exact:true}).click()
  expect(saves).toBe(0)
  await expect(page.getByRole('textbox',{name:'Rotor downstream AMI patch',exact:true})).toHaveValue('rotorDownstreamInterface')
  await expect(page.getByRole('textbox',{name:'Rotor upstream AMI patch',exact:true})).toHaveValue('savedUpstreamRotor')
  await page.getByRole('button',{name:'Save System',exact:true}).click()
  expect(saves).toBe(1)
  expect(state.document.plugins[0].manifest.version).toBe('1.2.0')
  expect(state.document.instances[0].values.blade_count).toBe(12)
  expect(state.document.instances[0].values).not.toHaveProperty('tip_radius')
  await page.reload()
  await page.evaluate(()=>{window.turboFixture.selected='rotor_a';window.turboFixture.creating=false})
  await expect(page.getByRole('spinbutton',{name:'Tip radius',exact:true})).toHaveValue('')
})
test.afterAll(async()=>{await server?.close()})

test('saved Turbomachinery parameters create an independent draft and never start native tasks',async({page})=>{
  const calls=[]
  let state={document:{schema_version:1,hidden_systems:[],plugins:[],instances:[],links:[],positions:{},artifacts:[]},revision:'0'.repeat(64),input_revision:'a'.repeat(64),artifact_states:{}}
  const template={id:'workbench.turbomachinery',plugin:{manifest:{id:'workbench.turbomachinery',name:'Turbomachinery',version:'1.0.0',ports:[],parameters:[{name:'blade_count',label:'Blade count',kind:'number',unit:'count'},{name:'tip_radius',label:'Tip radius',kind:'number',unit:'m'},{name:'mesh_rotation_model',label:'Rotation model',kind:'string'},{name:'mesh_rotor_radius',label:'Rotating-domain radius',kind:'number',unit:'m'},{name:'mesh_cell_zone',label:'Rotating cellZone',kind:'string'}]}},values:{blade_count:8,tip_radius:.1,mesh_rotation_model:'mrf',mesh_rotor_radius:.12,mesh_cell_zone:'rotor'}}
  await page.route('**/api/**',route=>{
    const request=route.request(),pathname=new URL(request.url()).pathname,body=request.method()==='POST' || request.method()==='PUT'?request.postDataJSON():null;calls.push({pathname,body})
    if(pathname==='/api/systems/templates')return route.fulfill({json:{templates:[template]}})
    if(pathname==='/api/systems/project'){
      if(body)state={...state,document:body.document,revision:state.revision==='0'.repeat(64)?'1'.repeat(64):'2'.repeat(64)}
      return route.fulfill({json:body?state:{project:state}})
    }
    if(pathname==='/api/systems/generate')return route.fulfill({json:body.preview?{mesh_plan:{geometry:'Solid blades are not the rotating fluid domain.',steady:'MRF cellZone review',transient:'cyclicAMI review',controls:['Blade gaps','Boundary layers'],intent:{validation:'valid-intent',cell_zone:state.document.instances[0].values.mesh_cell_zone}}}:{session_id:'gs_fixture',version:2,parameter_basis:'b'.repeat(64)}})
    return route.fulfill({status:404,json:{detail:'Unexpected native request'}})
  })
  await page.goto(url)
  await page.getByRole('combobox',{name:'Definition',exact:true}).selectOption('builtin')
  await expect(page.getByRole('combobox',{name:'Generator type',exact:true})).toHaveValue('workbench.turbomachinery')
  await page.getByRole('textbox',{name:'Instance name',exact:true}).fill('Rotor study')
  await page.getByRole('button',{name:'Add to project',exact:true}).click()
  await expect(page.getByRole('heading',{name:'Rotor study',exact:true})).toBeVisible()
  const generate=page.getByRole('button',{name:'Generate geometry draft',exact:true})
  await page.getByRole('spinbutton',{name:'Blade count',exact:true}).fill('12')
  await expect(generate).toBeDisabled()
  await expect(page.getByText('Save System parameters before generating a draft.')).toBeVisible()
  await page.getByRole('button',{name:'Save System',exact:true}).click()
  await expect(generate).toBeEnabled()
  await page.getByRole('button',{name:'Review geometry and mesh plan',exact:true}).click()
  await expect(page.getByText('Solid blades are not the rotating fluid domain.')).toBeVisible()
  await page.screenshot({path:path.join(evidence,'turbomachinery-plan.png')})
  const popupPromise=page.waitForEvent('popup');await generate.click();const popup=await popupPromise
  await expect(popup).toHaveURL(/geometry-studio=1.*case_path=%2Ffixture%2Frotor.*session_id=gs_fixture/)
  const requests=calls.filter(c=>c.pathname==='/api/systems/generate')
  expect(requests.map(c=>c.body.preview)).toEqual([true,false])
  expect(requests[1].body.expected_revision).toBe('2'.repeat(64))
  expect(state.document.instances[0].values.blade_count).toBe(12)
  expect(state.document.instances[0].title).toBe('Rotor study')
  expect(calls.every(c=>c.pathname.startsWith('/api/systems/'))).toBe(true)
  await popup.close()
  await page.getByRole('tab',{name:'Rotation & mesh',exact:true}).click()
  await expect(page.getByRole('spinbutton',{name:'Blade count',exact:true})).toHaveCount(0)
  await page.getByRole('combobox',{name:'Rotation model',exact:true}).selectOption('ami')
  await page.getByRole('spinbutton',{name:'Rotating-domain radius',exact:true}).fill('.15')
  await page.getByRole('textbox',{name:'Rotating cellZone',exact:true}).fill('rotorStudy')
  await expect(page.getByRole('button',{name:'Generate geometry draft',exact:true})).toHaveCount(0)
  await page.getByRole('button',{name:'Save System',exact:true}).click()
  await page.getByRole('button',{name:'Review geometry and mesh plan',exact:true}).click()
  await page.getByText('Derived mesh intent',{exact:true}).click()
  await expect(page.locator('pre')).toContainText('rotorStudy')
  expect(state.document.instances[0].values.mesh_rotation_model).toBe('ami')
  expect(state.document.instances[0].values.mesh_rotor_radius).toBe(.15)
  expect(state.document.instances[0].values.blade_count).toBe(12)
  expect(calls.every(c=>c.pathname.startsWith('/api/systems/'))).toBe(true)
  await page.screenshot({path:path.join(evidence,'turbomachinery-mesh-intent.png')})
  console.log('Turbomachinery UI evidence:',evidence)
})

async function generatorProject(page,{failFirstSave=false}={}){
  const calls=[],saved=[]
  const template={id:'workbench.turbomachinery',plugin:{manifest:{id:'workbench.turbomachinery',name:'Turbomachinery',category:'geometry',version:'1.2.0',ports:[],parameters:[{name:'blade_count',label:'Blade count',kind:'number',unit:'count'}]}},values:{blade_count:8}}
  let state={document:{schema_version:1,hidden_systems:[],plugins:[],instances:[],links:[],positions:{},artifacts:[]},revision:'0'.repeat(64),input_revision:'a'.repeat(64),artifact_states:{}}
  await page.route('**/api/**',route=>{
    const request=route.request(),pathname=new URL(request.url()).pathname,body=['POST','PUT'].includes(request.method())?request.postDataJSON():null
    calls.push({pathname,method:request.method(),body})
    if(pathname==='/api/systems/templates')return route.fulfill({json:{templates:[template]}})
    if(pathname==='/api/systems/project'){
      if(body){saved.push(body);if(failFirstSave && saved.length===1)return route.fulfill({status:503,json:{detail:'Temporary save failure'}});state={...state,document:body.document,revision:String(saved.length).repeat(64)}}
      return route.fulfill({json:body?state:{project:state}})
    }
    if(pathname==='/api/case/environment')return route.fulfill({json:{status:'unbound',record:null,revision:'e0',inventory:{runtimes:[]},catalog:{versions:[]}}})
    if(pathname==='/api/case/diagrams')return route.fulfill({json:{views:[],document_revision:'d0'}})
    return route.fulfill({status:404,json:{detail:'Fixture has no native operation'}})
  })
  await page.goto(url+'?project=1')
  await expect(page.getByTestId('turbomachinery-palette-entry')).toBeVisible()
  return {calls,saved,state:()=>state}
}

test('Project generator entry preselects the recipe and cancellation or opening an existing instance is read only',async({page})=>{
  const fixture=await generatorProject(page)
  const entry=page.getByTestId('turbomachinery-palette-entry')
  await expect(page.locator('.generator-mobile-entry')).not.toBeVisible()
  await expect(entry.locator('..').locator('..').getByRole('heading',{name:'Geometry & Generators',exact:true})).toBeVisible()
  await entry.focus();await page.keyboard.press('Enter')
  const dialog=page.getByRole('dialog',{name:'Turbomachinery generator',exact:true})
  await expect(dialog.getByRole('textbox',{name:'Instance name',exact:true})).toHaveValue('Turbomachinery')
  await expect(dialog.getByRole('combobox',{name:'Definition',exact:true})).toHaveCount(0)
  await dialog.getByRole('button',{name:'Close',exact:true}).first().click()
  expect(fixture.saved).toHaveLength(0)
  await entry.dblclick()
  await dialog.getByRole('textbox',{name:'Instance name',exact:true}).fill('Rotor study')
  await dialog.getByRole('button',{name:'Add to project',exact:true}).click()
  await expect(dialog).not.toBeVisible()
  await expect.poll(()=>page.evaluate(()=>turboFixture.opened.length)).toBe(1)
  const instance=fixture.state().document.instances[0]
  expect(instance.type_id).toBe('workbench.turbomachinery')
  expect(instance.values.blade_count).toBe(8)
  expect(fixture.saved).toHaveLength(1)
  await page.reload();await entry.click()
  await expect(dialog.getByRole('button',{name:'Open Rotor study',exact:true})).toBeVisible()
  await page.screenshot({path:path.join(evidence,'generator-existing-en-desktop.png')})
  await dialog.getByRole('button',{name:'Create another generator',exact:true}).click()
  await dialog.getByRole('button',{name:'Close',exact:true}).first().click()
  expect(fixture.saved).toHaveLength(1)
  await entry.click();await dialog.getByRole('button',{name:'Open Rotor study',exact:true}).click()
  await expect.poll(()=>page.evaluate(()=>turboFixture.opened.at(-1)?.instanceId)).toBe(instance.id)
  expect(fixture.state().document.instances).toHaveLength(1)
  expect(fixture.saved).toHaveLength(1)
  expect(fixture.calls.filter(call=>call.method!=='GET').every(call=>call.pathname==='/api/systems/project')).toBe(true)
  await page.screenshot({path:path.join(evidence,'generator-project-en-desktop.png')})
})

test('Project generator retry saves the same retained instance instead of creating duplicates',async({page})=>{
  const fixture=await generatorProject(page,{failFirstSave:true})
  await page.getByTestId('turbomachinery-palette-entry').click()
  const dialog=page.getByRole('dialog',{name:'Turbomachinery generator',exact:true})
  await dialog.getByRole('button',{name:'Add to project',exact:true}).click()
  await expect(dialog.getByRole('alert')).toContainText('Temporary save failure')
  await dialog.getByRole('button',{name:'Retry saving System',exact:true}).click()
  await expect(dialog).not.toBeVisible()
  expect(fixture.saved).toHaveLength(2)
  expect(fixture.saved.map(value=>value.document.instances.length)).toEqual([1,1])
  expect(fixture.saved[0].document.instances[0].id).toBe(fixture.saved[1].document.instances[0].id)
  expect(fixture.state().document.instances).toHaveLength(1)
})

test('Project generator keeps an in-flight save visible through Close and Escape until it completes',async({page})=>{
  await generatorProject(page)
  let pending,requests=0
  await page.route('**/api/systems/project',route=>{
    if(route.request().method()==='PUT'){pending=route;requests++;return}
    return route.fallback()
  })
  await page.getByTestId('turbomachinery-palette-entry').click()
  const dialog=page.getByRole('dialog',{name:'Turbomachinery generator',exact:true})
  await dialog.getByRole('button',{name:'Add to project',exact:true}).click()
  await expect.poll(()=>Boolean(pending)).toBe(true)
  await expect(dialog.getByText('Saving generator…',{exact:true})).toBeVisible()
  for(const button of await dialog.getByRole('button',{name:'Close',exact:true}).all())await expect(button).toBeDisabled()
  await page.keyboard.press('Escape');await expect(dialog).toBeVisible()
  const body=pending.request().postDataJSON()
  await pending.fulfill({json:{document:body.document,revision:'1'.repeat(64),input_revision:'a'.repeat(64),artifact_states:{}}})
  await expect(dialog).not.toBeVisible()
  await expect.poll(()=>page.evaluate(()=>turboFixture.opened.length)).toBe(1)
  expect(requests).toBe(1)
})

test('Project generator discards a late creation response after switching Case A to B to A',async({page})=>{
  await generatorProject(page)
  let pending
  await page.route('**/api/systems/project',route=>{
    if(route.request().method()==='PUT'){pending=route;return}
    return route.fallback()
  })
  await page.getByTestId('turbomachinery-palette-entry').click()
  const dialog=page.getByRole('dialog',{name:'Turbomachinery generator',exact:true})
  await dialog.getByRole('button',{name:'Add to project',exact:true}).click()
  await expect.poll(()=>Boolean(pending)).toBe(true)
  await page.evaluate(()=>{turboFixture.path='/fixture/another-rotor'})
  await expect(dialog).not.toBeVisible()
  await page.evaluate(()=>{turboFixture.path='/fixture/rotor'})
  const body=pending.request().postDataJSON()
  const obsolete=structuredClone(body.document);obsolete.instances[0].title='Obsolete response'
  await pending.fulfill({json:{document:obsolete,revision:'1'.repeat(64),input_revision:'a'.repeat(64),artifact_states:{}}})
  await page.getByTestId('turbomachinery-palette-entry').click()
  await expect(dialog.getByRole('button',{name:'Save System drafts and open Turbomachinery',exact:true})).toBeVisible()
  expect(await page.evaluate(()=>turboFixture.opened)).toEqual([])
  await expect(dialog.getByRole('button',{name:'Open Obsolete response',exact:true})).toHaveCount(0)
})

test('Project generator resumes a failed creation draft through an explicit save and open action',async({page})=>{
  const fixture=await generatorProject(page,{failFirstSave:true})
  const entry=page.getByTestId('turbomachinery-palette-entry')
  await entry.click()
  const dialog=page.getByRole('dialog',{name:'Turbomachinery generator',exact:true})
  await dialog.getByRole('button',{name:'Add to project',exact:true}).click()
  await expect(dialog.getByRole('alert')).toContainText('Temporary save failure')
  await dialog.getByRole('button',{name:'Close',exact:true}).first().click()
  await entry.click()
  await expect(dialog.getByText('System drafts are not saved yet. Save them before opening a separate workspace.',{exact:true})).toBeVisible()
  expect(fixture.saved).toHaveLength(1)
  await dialog.getByRole('button',{name:'Save System drafts and open Turbomachinery',exact:true}).click()
  await expect(dialog).not.toBeVisible()
  await expect.poll(()=>page.evaluate(()=>turboFixture.opened.length)).toBe(1)
  expect(fixture.saved).toHaveLength(2)
  expect(fixture.saved.map(body=>body.document.instances.length)).toEqual([1,1])
  expect(fixture.saved[0].document.instances[0].id).toBe(fixture.saved[1].document.instances[0].id)
})

test('Project generator remains keyboard accessible in Chinese narrow windows and guides an unbound Case without writes',async({page})=>{
  const fixture=await generatorProject(page)
  await page.evaluate(()=>setFixtureLanguage('zh-CN'))
  await page.setViewportSize({width:390,height:844})
  const entry=page.getByRole('button',{name:'叶轮机械生成器',exact:true}).filter({visible:true})
  await entry.focus();await page.keyboard.press('Enter')
  const dialog=page.getByRole('dialog',{name:'叶轮机械生成器',exact:true})
  await expect(dialog.getByRole('textbox',{name:'实例名称',exact:true})).toHaveValue('叶轮机械')
  await expect(dialog.getByRole('button',{name:'添加到项目',exact:true})).toBeEnabled()
  const box=await dialog.boundingBox();expect(box.x).toBeGreaterThanOrEqual(0);expect(box.x+box.width).toBeLessThanOrEqual(390)
  await page.screenshot({path:path.join(evidence,'generator-project-zh-narrow.png')})
  await page.evaluate(()=>{turboFixture.path=''})
  await expect(dialog).not.toBeVisible()
  await entry.click()
  await expect(dialog.getByText('请先打开或创建算例，再配置并保存生成器。')).toBeVisible()
  await dialog.getByRole('button',{name:'打开或创建算例',exact:true}).click()
  await expect.poll(()=>page.evaluate(()=>turboFixture.openCase)).toBe(1)
  expect(fixture.saved).toHaveLength(0)
  expect(fixture.calls.every(call=>call.method==='GET')).toBe(true)
  console.log('Generator Project evidence:',evidence)
})

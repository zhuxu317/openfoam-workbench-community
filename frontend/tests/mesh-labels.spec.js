import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdtempSync, readFileSync, readdirSync } from 'node:fs'
import { createHash } from 'node:crypto'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..')
const artifacts=mkdtempSync(path.join(tmpdir(),'ofw-mesh-labels-'))
let server, url
test.use({deviceScaleFactor:2})
test.beforeAll(async()=>{
  server=await createServer({configFile:false,root,cacheDir:path.join(artifacts,'vite'),
    server:{host:'127.0.0.1',port:0,watch:null},plugins:[vue(),{
      name:'isolated-mesh-labels',enforce:'pre',
      configureServer(s){s.middlewares.use('/__mesh_labels.html',(_req,res)=>{
        res.setHeader('Content-Type','text/html')
        res.end('<html><head><meta name="viewport" content="width=device-width,initial-scale=1"></head><body><div id="app"></div><script type="module" src="/@id/virtual:mesh-labels"></script></body></html>')
      })},
      resolveId(id){if(id==='virtual:mesh-labels')return '\0'+id},
      load(id){if(id!=='\0virtual:mesh-labels')return
        return `import {createApp,reactive,h} from 'vue';
          import MeshViewer from '/src/components/VtkMeshViewer.vue';
          import ResultViewer from '/src/components/VtkResultViewer.vue';import '/src/style.css';
          const Viewer=new URLSearchParams(location.search).has('results')?ResultViewer:MeshViewer;
          const workflow=reactive({geometry:{case_path:'/test/mesh-labels',domain:[1,1,.02],
            params:{source:'openfoam-blockmesh',dimensionality:{dimensionality:2,empty_axis:'z'},
              blockmesh_summary:{editable_dimensions:[
                {key:'width',label:'Width',value:1,start:[-.5,0,0],end:[.5,0,0]},
                {key:'height',label:'Height',value:1,start:[-.5,0,0],end:[-.5,1,0]},
                {key:'thin',label:'Thickness',value:.02,start:[-.5,0,-.01],end:[-.5,0,.01]}]} }},caseStatus:{has_mesh:true}});
          const state=reactive({camera:null,active:true,preview:null});window.meshTest={state,workflow};
          createApp({setup:()=>()=>h('main',{style:'height:100vh;min-width:0'},[
            h(Viewer,{ref:el=>window.meshTest.viewer=el,workflow,active:state.active,cameraState:state.camera,
              postProcessingPreview:state.preview,onCameraChange:camera=>state.camera=camera})])}).mount('#app');`
      },
    }]})
  await server.listen()
  url=`http://127.0.0.1:${server.httpServer.address().port}/__mesh_labels.html`
})
test.afterAll(async()=>{await server?.close()})

function polydata(faces){
  const points=faces.flat(2),connectivity=faces.flatMap((face,index)=>face.map((_,i)=>index*4+i))
  return `<VTKFile type="PolyData" version="0.1" byte_order="LittleEndian"><PolyData><Piece NumberOfPoints="${points.length/3}" NumberOfPolys="${faces.length}"><Points><DataArray type="Float32" NumberOfComponents="3" format="ascii">${points.join(' ')}</DataArray></Points><Polys><DataArray type="Int32" Name="connectivity" format="ascii">${connectivity.join(' ')}</DataArray><DataArray type="Int32" Name="offsets" format="ascii">${faces.map((_,i)=>(i+1)*4).join(' ')}</DataArray></Polys></Piece></PolyData></VTKFile>`
}
const bottom=(a,b)=>[[a,0,-.01],[b,0,-.01],[b,0,.01],[a,0,.01]]
const geometry={
  base:[bottom(-.5,-.05),bottom(.05,.5)], inlet:[bottom(-.05,.05)],
  outlet:[[[-.5,1,-.01],[.5,1,-.01],[.5,1,.01],[-.5,1,.01]]],
  sides:[[[-.5,0,-.01],[-.5,1,-.01],[-.5,1,.01],[-.5,0,.01]],[[.5,0,-.01],[.5,1,-.01],[.5,1,.01],[.5,0,.01]]],
  frontAndBack:[[[-.5,0,.01],[.5,0,.01],[.5,1,.01],[-.5,1,.01]]],
}
const preview={patches:Object.keys(geometry).map(name=>({name,static_url:`/test/${name}.vtp`})),
  patch_catalog:Object.keys(geometry).map(name=>({name,mesh_patch_type:name==='frontAndBack'?'empty':'patch',
    label_anchor:name==='outlet'?[0,1,0]:name==='sides'?[.5,.5,0]:[0,0,0]}))}

async function assertClear(page){
  const collisions=await page.evaluate(()=>{
    const labels=[...document.querySelectorAll('[data-testid="mesh-patch-name"],[data-testid="mesh-dimension-name"]')]
    const controls=[...document.querySelectorAll('[data-mesh-overlay-obstacle]')]
    const overlap=(a,b)=>a.left<b.right && b.left<a.right && a.top<b.bottom && b.top<a.bottom
    return labels.flatMap((a,i)=>[...labels.slice(i+1),...controls].filter(b=>overlap(a.getBoundingClientRect(),b.getBoundingClientRect())).map(b=>[a.textContent,b.textContent]))
  })
  expect(collisions).toEqual([])
}
async function anchor(page,name){
  return page.locator(`[data-label-leader="patch:${name}"] circle`).evaluate(el=>[+el.getAttribute('cx'),+el.getAttribute('cy')])
}

test('real VTK labels follow mouse/trackpad cameras and avoid duplicate anchors, dimensions and panels',async({page})=>{
  const errors=[]
  page.on('pageerror',error=>errors.push(error.message))
  await page.route('**/api/results/mesh_preview_cache',route=>route.fulfill({json:preview}))
  await page.route('**/api/test/*.vtp',route=>route.fulfill({body:polydata(geometry[path.basename(new URL(route.request().url()).pathname,'.vtp')]),contentType:'application/xml'}))
  await page.goto(url)
  await expect(page.getByTestId('mesh-patch-name')).toHaveCount(4)
  await expect(page.getByTestId('mesh-dimension-name')).toHaveCount(3)
  expect(await page.evaluate(()=>window.meshTest.viewer.confirmDisplayed('/test/mesh-labels'))).toEqual({status:'ready',view:'mesh'})
  expect(await page.evaluate(()=>window.meshTest.viewer.confirmDisplayed('/test/another-case'))).toEqual({status:'pending'})
  await assertClear(page)
  await page.getByTestId('mesh-patch-name').filter({hasText:/^inlet$/}).click({button:'right'})
  await expect(page.getByTestId('mesh-patch-context-menu')).toContainText('inlet')
  await page.keyboard.press('Escape')
  const before=await anchor(page,'inlet')
  const base=await anchor(page,'base')
  expect(Math.abs(before[0]-base[0])).toBeGreaterThan(10)
  await page.mouse.move(700,430)
  await page.mouse.down({button:'middle'})
  await page.mouse.move(740,455,{steps:8})
  // Verify while the pointer is still down, not only after interaction ends.
  await expect.poll(async()=>Math.hypot(...(await anchor(page,'inlet')).map((v,i)=>v-before[i]))).toBeGreaterThan(20)
  await page.mouse.up({button:'middle'})
  await assertClear(page)
  const panned=await anchor(page,'inlet')
  await page.locator('canvas').first().dispatchEvent('wheel',{deltaX:20,deltaY:10,deltaMode:0,bubbles:true,cancelable:true})
  await expect.poll(async()=>Math.hypot(...(await anchor(page,'inlet')).map((v,i)=>v-panned[i]))).toBeGreaterThan(3)
  // The inlet is at the rotation pivot; use an off-pivot boundary anchor.
  const beforeRotation=await anchor(page,'outlet')
  await page.mouse.move(800,420)
  await page.mouse.down()
  await page.mouse.move(860,450,{steps:8})
  await expect.poll(async()=>Math.hypot(...(await anchor(page,'outlet')).map((v,i)=>v-beforeRotation[i]))).toBeGreaterThan(3)
  await page.mouse.up()
  await assertClear(page)
  await page.screenshot({path:path.join(artifacts,'labels-desktop.png')})
  await page.getByRole('button',{name:'Hide Patches panel'}).click()
  await page.setViewportSize({width:430,height:760})
  await expect.poll(async()=>page.getByTestId('mesh-patch-name').count()).toBeGreaterThan(0)
  await assertClear(page)
  await page.screenshot({path:path.join(artifacts,'labels-mobile.png')})
  await page.evaluate(()=>{window.meshTest.state.active=false})
  expect(await page.evaluate(()=>window.meshTest.viewer.confirmDisplayed('/test/mesh-labels'))).toEqual({status:'pending'})
  await page.evaluate(()=>{window.meshTest.state.active=true})
  await expect(page.locator('[data-mesh-ready="true"]')).toBeVisible()
  await assertClear(page)
  expect(errors).toEqual([])
  console.log(`Mesh label screenshots: ${artifacts}`)
})

test('VTK result acknowledgement requires the active Case and a rendered scene',async({page})=>{
  const errors=[]
  page.on('pageerror',error=>errors.push(error.message))
  await page.route('**/api/results/runs',route=>route.fulfill({json:{runs:[{id:'history',cases:[{id:'old',variants:[{id:'free',solver_time_count:2}]}]}]}}))
  await page.route('**/api/results/run/**',route=>route.fulfill({json:{region:'region0',boundary_patches:[],snapshots:[],videos:[]}}))
  await page.route('**/api/results/state',route=>route.fulfill({json:{}}))
  await page.route('**/api/results/inventory**',route=>route.fulfill({json:{region:'region0',
    boundary_patches:['base'],fields_boundary:['T'],fields_volume:[],
    snapshots:[{name:'1',time:1,static_url:'/test/1/internal.vtu'}],slices:[]}}))
  await page.route('**/api/test/1/boundary/base.vtp',route=>route.fulfill({body:polydata(geometry.base),contentType:'application/xml'}))
  await page.goto(url+'?results')
  await expect.poll(()=>page.evaluate(()=>window.meshTest.viewer?.confirmDisplayed('/test/mesh-labels'))).toEqual({status:'ready',view:'results'})
  expect(await page.evaluate(()=>window.meshTest.viewer.confirmDisplayed('/test/another-case'))).toEqual({status:'pending'})
  const source=page.locator('select').filter({has:page.locator('option[value="benchmark"]')})
  await source.selectOption('benchmark')
  expect((await page.evaluate(()=>window.meshTest.viewer.confirmDisplayed('/test/mesh-labels'))).status).toBe('conflict')
  expect(errors).toEqual([])
})

test('blockMesh sampling references render over the real Mesh and follow its camera',async({page})=>{
  const errors=[]
  page.on('pageerror',error=>errors.push(error.message))
  await page.route('**/api/results/mesh_preview_cache',route=>route.fulfill({json:preview}))
  await page.route('**/api/test/*.vtp',route=>route.fulfill({body:polydata(geometry[path.basename(new URL(route.request().url()).pathname,'.vtp')]),contentType:'application/xml'}))
  await page.goto(url)
  await expect(page.locator('[data-mesh-ready="true"]')).toBeVisible()
  await page.evaluate(()=>{
    window.meshTest.state.preview={casePath:window.meshTest.workflow.geometry.case_path,visible:true,draft:true,status:'locationIntent',
      location:{id:'probe',name:'Cavity probe',source_id:'case',kind:'point',origin:[.1,.4,0],normal:[1,0,0]}}
  })
  const reference=page.locator('svg[data-sampling-reference="probe"]')
  const point=reference.locator('circle')
  await expect(point).toBeVisible()
  await expect(reference).toHaveAttribute('data-sampling-origin','[0.1,0.4,0]')
  await expect(page.getByTestId('post-location-preview')).toContainText('Cavity probe · Unsaved location preview')
  const original=Number(await point.getAttribute('cx'))
  await page.mouse.move(700,430)
  await page.mouse.down({button:'middle'})
  await page.mouse.move(740,455,{steps:8})
  await expect.poll(async()=>Math.abs(Number(await point.getAttribute('cx'))-original)).toBeGreaterThan(20)
  await page.mouse.up({button:'middle'})
  await page.evaluate(()=>{
    const preview=window.meshTest.state.preview
    preview.draft=false
    preview.location={...preview.location,kind:'plane',name:'Cavity section'}
  })
  await expect(reference.locator('polygon')).toBeVisible()
  await expect(page.getByTestId('post-location-preview')).toContainText('Cavity section · Saved definitions')
  await page.evaluate(()=>{window.meshTest.state.preview.visible=false})
  await expect(reference).toHaveCount(0)
  await expect(page.getByTestId('post-location-preview')).toHaveCount(0)
  expect(errors).toEqual([])
})

for(const results of [false,true]) {
  test(`${results?'Results':'Mesh'} failed assets are not acknowledged as displayed`,async({page})=>{
    await page.route('**/api/**',route=>route.fulfill({status:503,json:{detail:'Preview unavailable'}}))
    await page.goto(url+(results?'?results':''))
    await expect.poll(async()=> (await page.evaluate(()=>window.meshTest.viewer?.confirmDisplayed('/test/mesh-labels')))?.status).toBe('failed')
    await page.evaluate(()=>{
      window.meshTest.workflow.geometry.case_path='/test/empty-draft'
      window.meshTest.workflow.caseStatus={has_mesh:false,has_results:false}
    })
    await expect.poll(()=>page.evaluate(()=>window.meshTest.viewer?.confirmDisplayed('/test/empty-draft'))).toEqual({status:'ready',view:results?'results_unavailable':'mesh_unavailable'})
  })
}

test('optional existing pool practice preview is read-only and nonblank',async({page})=>{
  const source=process.env.PREPFOAM_LABEL_PREVIEW
  test.skip(!source,'Set PREPFOAM_LABEL_PREVIEW to an existing mesh-preview snapshot directory; only local cached assets are read.')
  const files=new Map(readdirSync(path.join(source,'boundary')).filter(name=>name.endsWith('.vtp'))
    .map(name=>[name,readFileSync(path.join(source,'boundary',name))]))
  files.set('internal_planar.vtp',readFileSync(path.join(source,'internal_planar.vtp')))
  const hashes=()=>[...files.keys()].map(name=>createHash('sha256').update(readFileSync(path.join(source,name==='internal_planar.vtp'?'':'boundary',name))).digest('hex'))
  const before=hashes()
  const data={patches:[...files.keys()].filter(name=>name!=='internal_planar.vtp')
    .map(file=>({name:path.basename(file,'.vtp'),static_url:`/test-live/${file}`})),
    internal_grid:{default_visible:true,plane_axis:'z',static_url:'/test-live/internal_planar.vtp'}}
  await page.route('**/api/results/mesh_preview_cache',route=>route.fulfill({json:data}))
  await page.route('**/api/test-live/*.vtp',route=>{
    const name=path.basename(new URL(route.request().url()).pathname)
    return route.fulfill({body:files.get(name),contentType:'application/xml'})
  })
  await page.goto(url)
  await expect(page.locator('[data-mesh-ready="true"]')).toBeVisible()
  await expect(page.getByTestId('mesh-patch-name')).toHaveCount(4)
  await assertClear(page)
  const png=await page.locator('canvas').first().screenshot()
  expect(png.length).toBeGreaterThan(4000)
  await page.screenshot({path:path.join(artifacts,'pool-practice-real-mesh.png')})
  expect(hashes()).toEqual(before)
  console.log(`Read-only practice mesh evidence: ${artifacts}`)
})

test('Results limits concurrent VTP reads and recovers two simultaneous disconnects without replaying writes',async({page})=>{
  const failures=[],writes=[],attempts={},patches=['inlet','outlet','walls','interface','base','source','side1','side2']
  const assets=process.env.PREPFOAM_VTP_SAMPLE_DIR
  const productFiles=assets ? readdirSync(assets).filter(name=>name.endsWith('.vtp')).sort() : []
  if(assets) expect(productFiles.length).toBeGreaterThanOrEqual(2)
  const fileFor=name=>assets ? readFileSync(path.join(assets,productFiles[patches.indexOf(name)%productFiles.length])) : polydata(geometry.base)
  let active=0,peak=0,release
  const together=new Promise(resolve=>{release=resolve})
  page.on('pageerror',e=>failures.push(e.message))
  page.on('request',request=>{if(request.method()==='POST')writes.push(new URL(request.url()).pathname)})
  await page.route('**/api/results/runs',route=>route.fulfill({json:{runs:[]}}))
  await page.route('**/api/results/state',route=>route.fulfill({json:{}}))
  await page.route('**/api/results/inventory**',route=>route.fulfill({json:{region:'region0',
    boundary_patches:patches,fields_boundary:['T'],fields_volume:[],slices:[],
    snapshots:[{name:'1',time:1,static_url:'/results/static/qa/frame/internal.vtu'}]}}))
  await page.route('**/api/results/static/qa/frame/boundary/*.vtp',async route=>{
    const name=path.basename(new URL(route.request().url()).pathname,'.vtp')
    attempts[name]=(attempts[name] || 0)+1
    peak=Math.max(peak,++active)
    try {
      await together
      if (['inlet','outlet'].includes(name) && attempts[name]===1) await route.abort('connectionreset')
      else await route.fulfill({body:fileFor(name),contentType:'application/xml'})
    } finally {active--}
  })
  await page.goto(url+'?results')
  try{
    await expect.poll(()=>active).toBe(4)
    await page.waitForTimeout(150)
    expect(Object.keys(attempts)).toHaveLength(4)
  }finally{release()}
  const shown=()=>page.evaluate(()=>window.meshTest.viewer?.confirmDisplayed('/test/mesh-labels'))
  await expect.poll(shown,{timeout:18000}).toEqual({status:'ready',view:'results'})
  expect(peak).toBe(4)
  expect(attempts).toEqual(Object.fromEntries(patches.map((p,i)=>[p,i<2?2:1])))
  expect(writes.filter(p=>/mesh|solver|execute|vtk|convert|export/.test(p))).toEqual([])
  expect(failures).toEqual([])
  if(assets){
    console.log('VTP recovery',JSON.stringify({peak,attempts,productFiles,writes}))
    await page.screenshot({path:path.join(process.env.PREPFOAM_CASE_SAVE_EVIDENCE || artifacts,'product-vtp-recovery.png')})
  }
})

test('Results drops disconnected reads and queued VTPs when the Case changes',async({page})=>{
  const errors=[],attempts=[],writes=[]
  page.on('pageerror',e=>errors.push(e.message))
  page.on('request',request=>{if(request.method()==='POST')writes.push(new URL(request.url()).pathname)})
  await page.route('**/api/results/runs',route=>route.fulfill({json:{runs:[]}}))
  await page.route('**/api/results/state',route=>route.fulfill({json:{}}))
  await page.route('**/api/results/inventory**',route=>{
    const old=new URL(route.request().url()).searchParams.get('case_path')==='/test/mesh-labels'
    const name=old?'obsolete':'current'
    return route.fulfill({json:{region:'region0',boundary_patches:old?['a','b','c','d','queued']:['fresh'],
      fields_boundary:['T'],fields_volume:[],slices:[],snapshots:[{name,time:1,static_url:'/results/static/'+name+'/internal.vtu'}]}})
  })
  await page.route('**/api/results/static/*/boundary/*.vtp',route=>{
    const uri=new URL(route.request().url()).pathname
    attempts.push(path.basename(uri))
    if(uri.includes('obsolete'))return route.fulfill({status:503,headers:{'Retry-After':'2'}})
    return route.fulfill({body:polydata(geometry.base),contentType:'application/xml'})
  })
  await page.goto(url+'?results')
  await expect.poll(()=>attempts.length).toBe(4)
  await page.evaluate(()=>window.meshTest.workflow.geometry.case_path='/test/replacement')
  await expect.poll(()=>page.evaluate(()=>window.meshTest.viewer?.confirmDisplayed('/test/replacement'))).toEqual({status:'ready',view:'results'})
  await page.waitForTimeout(2200)
  expect(attempts.sort()).toEqual(['a.vtp','b.vtp','c.vtp','d.vtp','fresh.vtp'])
  await expect(page.getByTestId('result-viewport')).toHaveAttribute('data-scene-snapshot','current')
  expect(writes.filter(p=>/mesh|solver|execute|vtk|convert|export/.test(p))).toEqual([])
  expect(errors).toEqual([])
})

import {test,expect} from '@playwright/test'
import {createServer} from 'vite'
import vue from '@vitejs/plugin-vue'
import path from 'node:path'
import {fileURLToPath} from 'node:url'
import {mkdtempSync,writeFileSync} from 'node:fs'
import {tmpdir} from 'node:os'
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..')
let server,url
const nativeCase=process.env.PREPFOAM_STL_UI_CASE
const groupCount=nativeCase?.endsWith('/plate')?3:2
const nativePreview=process.env.PREPFOAM_STL_UI_PREVIEW
test.beforeAll(async()=>{
 server=await createServer({root,configFile:false,cacheDir:mkdtempSync(path.join(tmpdir(),'ofw-regions-')),plugins:[vue(),{
 name:'boundary-region-fixture',configureServer(s){s.middlewares.use('/regions.html',(_req,res)=>{res.setHeader('Content-Type','text/html');res.end('<div id="app"></div><script type="module" src="/@id/virtual:boundary-regions"></script>')})},
 resolveId(id){if(id==='virtual:boundary-regions')return '\0virtual:boundary-regions'},
 load(id){if(id==='\0virtual:boundary-regions')return `import {createApp,h,ref} from 'vue';import Editor from '/src/components/BoundaryRegions.vue';import {i18n,setLanguage} from '/src/i18n/index.js';import '/src/style.css';const open=ref(true);window.__regionSaved=[];createApp({render:()=>h('div',[h('button',{onClick:()=>setLanguage('zh-CN')},'中文'),h('button',{onClick:()=>open.value=true},'Reopen'),open.value?h(Editor,{casePath:${JSON.stringify(nativeCase||'/cases/fixture')},bodies:${nativeCase?"[{name:'Flow',body_id:'flow-id'}]":"[{name:'DisplayFirst',body_id:'other-id'},{name:'Flow',body_id:'flow-id'}]"},initialBody:'flow-id',onSaved:value=>window.__regionSaved.push(value),onClose:()=>open.value=false}):null])}).use(i18n).mount('#app');`}
 }],server:{host:'127.0.0.1',port:0,proxy:process.env.PREPFOAM_STL_UI_BACKEND?{'/api':{target:process.env.PREPFOAM_STL_UI_BACKEND,rewrite:p=>p.replace(/^\/api/,'')}}:undefined}});await server.listen();url=`http://127.0.0.1:${server.httpServer.address().port}/regions.html`
})
test.afterAll(async()=>server?.close())
async function setup(page){
 const errors=[];page.on('pageerror',e=>errors.push(e.message))
 if(!nativeCase){
  let current=null,revision='a'.repeat(64),proposals=0
  const triangles=[[[0,0,0],[1,0,0],[1,1,0]],[[0,0,0],[1,1,0],[0,1,0]],[[0,0,1],[1,1,1],[1,0,1]],[[0,0,1],[0,1,1],[1,1,1]]]
  await page.route('**/api/surface-regions/**',async route=>{
   if(route.request().method()==='GET')return route.fulfill({json:{revision,result:{source_hash:'b'.repeat(64),bounds:{min:[0,0,0],max:[1,1,1]},triangles,saved:current,stale:false}}})
   const req=route.request().postDataJSON()
   if(req.command.mode==='preview'){proposals++;return route.fulfill({json:{revision,result:{preview_id:String(proposals).padStart(32,'0'),regions:[...req.command.regions.map(r=>({...r,triangles:r.selector.indices,triangle_count:r.selector.indices.length,area:1,bounds:{min:[0,0,0],max:[1,1,1]}})),{name:'walls',role:'wall',triangles:[],triangle_count:0,area:0,bounds:null,remainder:true}],pending_intent:false}}})}
   current={regions:req.command.preview_id?[{name:'roof',role:'wall',selector:{mode:'triangles',indices:[0,1]},triangles:[0,1]}]:[],domain_kind:'fluid_boundary'};revision='c'.repeat(64);return route.fulfill({json:{revision,status:'applied'}})
  })
 }
 await page.goto(url);await expect(page.getByRole('combobox').first()).toHaveValue('Flow');return errors
}
test('STL boundary regions preview cancel and explicit save retain Body identity',async({page})=>{
 const errors=await setup(page)
 await page.getByRole('button',{name:'+Z',exact:true}).click()
 const canvas=page.getByTestId('boundary-region-canvas');const box=await canvas.boundingBox()
 await page.getByRole('button',{name:'Pick flat surface',exact:true}).click()
 await page.mouse.click(box.x+box.width*.50,box.y+box.height*.50)
 await expect(page.getByText(/\d+ selected triangles/)).not.toHaveText('0 selected triangles')
 await page.getByRole('textbox',{name:'Region name',exact:true}).fill('roof')
 await page.getByRole('button',{name:'Name selection',exact:true}).click()
 const regionCount=page.locator('article small').first(),before=parseInt(await regionCount.textContent(),10)
 await page.getByRole('button',{name:'Subtract triangle',exact:true}).click();await page.mouse.click(box.x+box.width*.50,box.y+box.height*.50)
 await expect(regionCount).toHaveText(`${before-1} triangles`)
 await page.getByRole('button',{name:'Undo edit',exact:true}).click();await expect(regionCount).toHaveText(`${before} triangles`)
 await page.getByRole('button',{name:'● roof',exact:true}).click();await page.getByRole('checkbox',{name:'Isolate selection',exact:true}).check();await page.getByRole('checkbox',{name:'Isolate selection',exact:true}).uncheck()
 await page.getByRole('button',{name:'Preview regions',exact:true}).click()
 await expect(page.getByRole('button',{name:'Confirm and save',exact:true})).toBeEnabled()
 const pixels=await canvas.screenshot();expect(pixels.length).toBeGreaterThan(1000)
 await page.screenshot({path:path.join(process.env.PREPFOAM_CASE_SAVE_EVIDENCE||tmpdir(),'stl-regions-desktop.png')})
 await page.getByRole('button',{name:'Cancel',exact:true}).click();await page.getByRole('button',{name:'Reopen',exact:true}).click()
 await expect(page.getByRole('textbox',{name:'Rename region',exact:true})).toHaveCount(0)
 if(nativeCase){
  expect(nativePreview,'native acceptance requires the exact staged typed proposal ID').toMatch(/^[a-f0-9]{32}$/)
  const review=()=>page.locator(`[data-preview-id="${nativePreview}"]`)
  await page.getByRole('button',{name:'Find proposals',exact:true}).click();await review().click()
  await expect(page.getByRole('textbox',{name:'Rename region',exact:true})).toHaveCount(groupCount)
  if(groupCount===3)await expect(page.getByText(/heater · 8 · 1\.0000/)).toBeVisible()
  await page.screenshot({path:path.join(process.env.PREPFOAM_CASE_SAVE_EVIDENCE||tmpdir(),'stl-regions-typed-review.png')})
  await page.getByRole('button',{name:'Cancel',exact:true}).click();await page.getByRole('button',{name:'Reopen',exact:true}).click()
  await expect(page.getByRole('textbox',{name:'Rename region',exact:true})).toHaveCount(0)
  await review().click();await page.getByRole('button',{name:'Confirm and save',exact:true}).click()
  await expect(page.getByRole('status')).toContainText('Labels saved')
  await page.getByRole('button',{name:'Cancel',exact:true}).click();await page.getByRole('button',{name:'Reopen',exact:true}).click()
  await expect(page.getByRole('textbox',{name:'Rename region',exact:true})).toHaveCount(groupCount)
 }else{
  await page.getByRole('button',{name:'+Z',exact:true}).click();const reopened=await canvas.boundingBox();await page.mouse.click(reopened.x+reopened.width*.50,reopened.y+reopened.height*.50);await expect(page.getByText(/\d+ selected triangles/)).not.toHaveText('0 selected triangles')
  await page.getByRole('textbox',{name:'Region name',exact:true}).fill('roof');await page.getByRole('button',{name:'Name selection',exact:true}).click()
  await page.getByRole('button',{name:'Preview regions',exact:true}).click();await page.getByRole('button',{name:'Confirm and save',exact:true}).click()
  await expect(page.getByRole('status')).toContainText('Labels saved')
  await page.getByRole('button',{name:'Cancel',exact:true}).click();await page.getByRole('button',{name:'Reopen',exact:true}).click()
  await expect(page.getByRole('textbox',{name:'Rename region',exact:true})).toHaveValue('roof')
 }
 expect(errors).toEqual([])
})
test('STL boundary regions Chinese narrow viewport retains named regions and selection',async({page})=>{
 const errors=await setup(page);await page.getByRole('button',{name:'Cancel',exact:true}).click();await page.getByRole('button',{name:'中文',exact:true}).click();await page.getByRole('button',{name:'Reopen',exact:true}).click();await page.setViewportSize({width:600,height:850})
 await expect(page.getByRole('dialog',{name:'边界区域',exact:true})).toBeVisible();await expect(page.getByRole('button',{name:'预览区域',exact:true})).toBeEnabled()
 await page.getByRole('button',{name:'+Z',exact:true}).click();const rect=await page.getByTestId('boundary-region-canvas').boundingBox();await page.getByRole('button',{name:'框选区域',exact:true}).click();await page.mouse.move(rect.x+rect.width*.25,rect.y+rect.height*.25);await page.mouse.down();await page.mouse.move(rect.x+rect.width*.75,rect.y+rect.height*.75);await page.mouse.up()
 await expect(page.getByText(/已选择 \d+ 个三角片/)).not.toHaveText('已选择 0 个三角片');await page.screenshot({path:path.join(process.env.PREPFOAM_CASE_SAVE_EVIDENCE||tmpdir(),'stl-regions-zh-narrow.png')});expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);expect(errors).toEqual([])
})

const sampleTriangles=[[[0,0,0],[1,0,0],[1,1,0]],[[0,0,0],[1,1,0],[0,1,0]],[[0,0,1],[1,1,1],[1,0,1]],[[0,0,1],[0,1,1],[1,1,1]]]
const snapshot=value=>JSON.parse(JSON.stringify(value))
async function reviewFixture(page,{triangles=sampleTriangles,replies=[],delayed=false}={}){
 const state={revision:'a'.repeat(64),saved:null,previous:null,requests:[],reads:0,saves:0,release:null},errors=[]
 page.on('pageerror',e=>errors.push(e.message))
 function groups(command){
  const assigned=new Set(),rows=command.regions.map(r=>{
   const ids=r.selector.indices;ids.forEach(i=>assigned.add(i))
   return {...snapshot(r),triangles:[...ids],triangle_count:ids.length,area:1,bounds:{min:[0,0,0],max:[1,1,1]}}
  })
  const rest=triangles.flatMap((_,i)=>assigned.has(i)?[]:[i])
  if(rest.length&&command.remainder)rows.push({...snapshot(command.remainder),triangles:rest,triangle_count:rest.length,area:1,bounds:{min:[0,0,1],max:[1,1,1]},remainder:true})
  return rows
 }
 const ai={preview_id:'d'.repeat(32),case_revision:state.revision,domain_kind:'fluid_boundary',regions:[{name:'walls',role:'wall',intent:'',selector:{mode:'triangles',indices:[0,1]},triangles:[0,1],triangle_count:2,area:1,bounds:{min:[0,0,0],max:[1,1,0]}},{name:'mirror',role:'symmetry',triangles:[2,3],triangle_count:2,area:1,bounds:{min:[0,0,1],max:[1,1,1]},remainder:true}],pending_intent:false}
 const previews=new Map([[ai.preview_id,ai]])
 await page.route('**/api/surface-regions/**',async route=>{
  const req=route.request(),endpoint=new URL(req.url())
  if(req.method()==='GET'){
   if(endpoint.pathname.endsWith('/proposals'))return route.fulfill({json:{proposals:endpoint.searchParams.has('preview_id')?ai:[{preview_id:ai.preview_id,names:['walls','mirror']}]}})
   state.reads++;return route.fulfill({json:{revision:state.revision,result:{source_hash:'b'.repeat(64),bounds:{min:[0,0,0],max:[1,1,1]},triangles,saved:state.saved,previous:state.previous,proposals:[{preview_id:ai.preview_id,names:['walls','mirror']}],stale:false}}})
  }
  const request=req.postDataJSON();state.requests.push(snapshot(request))
  if(request.command.mode==='preview'){
   const record={preview_id:String(state.requests.length).padStart(32,'0'),regions:groups(request.command),domain_kind:request.command.domain_kind,pending_intent:false}
   previews.set(record.preview_id,record)
   if(delayed)await new Promise(resolve=>state.release=resolve)
   return route.fulfill({json:{revision:state.revision,result:record}})
  }
  const reply=replies.length?replies.shift():{status:'applied',revision:'c'.repeat(64)}
  if(reply==='abort')return route.abort('connectionreset')
  if(reply.status==='applied'&&/^[a-f0-9]{64}$/.test(reply.revision||'')){
   state.previous=state.saved;state.saved=previews.get(request.command.preview_id);state.revision=reply.revision;state.saves++
  }
  return route.fulfill({json:reply})
 })
 await page.goto(url);await expect(page.getByRole('combobox').first()).toHaveValue('Flow')
 return {state,errors}
}
async function reviewAI(page){await page.locator(`[data-preview-id="${nativeCase?nativePreview:'d'.repeat(32)}"]`).click();await expect(page.getByRole('textbox',{name:'Rename region',exact:true})).toHaveCount(1)}
const remainderRole=page=>page.getByRole('combobox',{name:'Remaining surface role',exact:true})
async function reopen(page){await page.getByRole('button',{name:'Cancel',exact:true}).click();await page.getByRole('button',{name:'Reopen',exact:true}).click();await expect(remainderRole(page)).toBeVisible()}
async function previewAndSave(page){await page.getByRole('button',{name:'Preview regions',exact:true}).click();await page.getByRole('button',{name:'Confirm and save',exact:true}).click();await expect(page.getByRole('status').filter({hasText:'Labels saved'})).toBeVisible()}

test('STL boundary regions symmetry remainder survives AI GUI preview save reopen history and undo',async({page})=>{
 const requests=[],errors=[];let state
 page.on('pageerror',e=>errors.push(e.message))
 if(nativeCase){
  page.on('request',req=>{if(req.method()==='POST'&&new URL(req.url()).pathname.endsWith('/surface-regions/command'))requests.push(req.postDataJSON())})
  await page.goto(url);await expect(page.getByRole('combobox').first()).toHaveValue('Flow')
 }else({state}=await reviewFixture(page))
 await reviewAI(page);await expect(remainderRole(page)).toHaveValue('symmetry')
 await previewAndSave(page);await reopen(page);await expect(remainderRole(page)).toHaveValue('symmetry')
 await remainderRole(page).selectOption('wall');await page.getByRole('button',{name:'Undo edit',exact:true}).click();await expect(remainderRole(page)).toHaveValue('symmetry')
 await remainderRole(page).selectOption('wall');await previewAndSave(page);await reopen(page);await expect(remainderRole(page)).toHaveValue('wall')
 await page.getByRole('button',{name:'Restore previous labels',exact:true}).click();await expect(remainderRole(page)).toHaveValue('symmetry')
 await page.getByRole('button',{name:'Undo edit',exact:true}).click();await expect(remainderRole(page)).toHaveValue('wall')
 await page.getByRole('button',{name:'Restore previous labels',exact:true}).click();await previewAndSave(page);await reopen(page);await expect(remainderRole(page)).toHaveValue('symmetry')
 await expect(page.getByRole('textbox',{name:'Name for the remaining surface',exact:true})).toHaveValue('mirror')
 const previewRequests=(nativeCase?requests:state.requests).filter(r=>r.command.mode==='preview')
 expect(previewRequests.map(r=>r.command.remainder.role)).toEqual(['symmetry','wall','symmetry'])
 expect(await page.evaluate(()=>window.__regionSaved.length)).toBe(3)
 await expect(page.locator('.region-editor')).toHaveCSS('font-size','13px')
 await page.evaluate(()=>document.documentElement.style.setProperty('--wb-text-body','17px'));await expect(page.locator('.region-editor')).toHaveCSS('font-size','17px')
 await page.evaluate(()=>document.documentElement.style.removeProperty('--wb-text-body'))
 await remainderRole(page).scrollIntoViewIfNeeded()
 await page.screenshot({path:path.join(process.env.PREPFOAM_CASE_SAVE_EVIDENCE||tmpdir(),'symmetry-remainder-reopened.png')})
 if(nativeCase)writeFileSync(path.join(process.env.PREPFOAM_CASE_SAVE_EVIDENCE||tmpdir(),'symmetry-live-api.json'),JSON.stringify({requests,savedEvents:await page.evaluate(()=>window.__regionSaved),errors},null,2))
 expect(errors).toEqual([])
})

async function checkUncertainSave(page,label,first){
 const {state,errors}=await reviewFixture(page,{replies:[first,label==='failed'?first:{status:'applied',revision:'e'.repeat(64)}]})
  await reviewAI(page);await page.getByRole('button',{name:'Confirm and save',exact:true}).click()
  const outcome=page.getByRole('alert').filter({hasText:label==='failed'?'Save failed.':'Save outcome is unknown.'})
  await expect(outcome).toBeVisible();expect(await page.evaluate(()=>window.__regionSaved)).toEqual([])
  await expect(page.getByRole('status').filter({hasText:'Labels saved'})).toHaveCount(0)
  const original=state.requests.filter(r=>r.command.mode==='apply')[0],reads=state.reads
  await page.getByRole('button',{name:'Read saved labels',exact:true}).click();await expect.poll(()=>state.reads).toBe(reads+1)
  await expect(page.getByRole('status')).toContainText('current draft is retained')
  await expect(outcome).toBeVisible();expect(state.requests.filter(r=>r.command.mode==='apply')).toHaveLength(1)
  await outcome.scrollIntoViewIfNeeded();await page.screenshot({path:path.join(process.env.PREPFOAM_CASE_SAVE_EVIDENCE||tmpdir(),label.replaceAll(' ','-')+'-save-outcome.png')})
  if(label!=='failed')await expect(page.getByRole('button',{name:'Preview regions',exact:true})).toBeDisabled()
  await page.getByRole('button',{name:'Check original save',exact:true}).click()
  await expect.poll(()=>state.requests.filter(r=>r.command.mode==='apply').length).toBe(2)
  expect(state.requests.filter(r=>r.command.mode==='apply')[1]).toEqual(original)
  if(label==='failed'){
   await expect(outcome).toBeVisible();expect(await page.evaluate(()=>window.__regionSaved)).toEqual([])
   await previewAndSave(page)
   expect(state.requests.filter(r=>r.command.mode==='apply')[2].request_id).not.toBe(original.request_id)
  }
  await expect(page.getByRole('status').filter({hasText:'Labels saved'})).toBeVisible();expect(await page.evaluate(()=>window.__regionSaved.length)).toBe(1)
  expect(errors).toEqual([])
}
test('STL boundary regions unknown save checks the same request without false success',async({page})=>checkUncertainSave(page,'unknown',{status:'unknown'}))
test('STL boundary regions failed save checks the same request without false success',async({page})=>checkUncertainSave(page,'failed',{status:'failed',error:'persisted failure'}))
test('STL boundary regions invalid revision save checks the same request without false success',async({page})=>checkUncertainSave(page,'invalid revision',{status:'applied',revision:'invalid'}))
test('STL boundary regions lost response save checks the same request without false success',async({page})=>checkUncertainSave(page,'lost response','abort'))

test('STL boundary regions delayed preview locks every draft edit and later edits invalidate it',async({page})=>{
 const {state,errors}=await reviewFixture(page,{delayed:true})
 await reviewAI(page);await page.getByRole('button',{name:'● walls',exact:true}).click();await page.getByRole('button',{name:'−Z',exact:true}).click()
 await page.getByRole('button',{name:'Subtract triangle',exact:true}).click()
 const canvas=page.getByTestId('boundary-region-canvas'),rect=await canvas.boundingBox(),counts=page.locator('article small')
 await page.getByRole('button',{name:'Preview regions',exact:true}).click();await expect.poll(()=>typeof state.release).toBe('function')
 for(const name of ['Add triangle','Subtract triangle','Pick flat surface','Box select','Undo edit','Restore previous labels']){
  const button=page.getByRole('button',{name,exact:true});if(await button.count())await expect(button).toBeDisabled()
 }
 await expect(remainderRole(page)).toBeDisabled();await expect(page.getByRole('textbox',{name:'Rename region',exact:true})).toBeDisabled()
 await page.mouse.click(rect.x+rect.width/2,rect.y+rect.height/2);await expect(counts).toHaveText('2 triangles')
 await page.screenshot({path:path.join(process.env.PREPFOAM_CASE_SAVE_EVIDENCE||tmpdir(),'delayed-preview-locked.png')})
 state.release();await expect(page.getByRole('button',{name:'Confirm and save',exact:true})).toBeEnabled();expect(state.requests[0].command.regions[0].selector.indices).toEqual([0,1])
 // View the back plane assigned to walls and edit only after the pending preview has returned.
 await page.getByRole('button',{name:'−Z',exact:true}).click();await page.mouse.click(rect.x+rect.width/2,rect.y+rect.height/2)
 await expect(counts).toHaveText('1 triangles');await expect(page.getByRole('button',{name:'Confirm and save',exact:true})).toBeDisabled()
 expect(state.requests).toHaveLength(1);expect(errors).toEqual([])
})

function hundredThousandTriangles(){
 const triangles=[]
 for(const z of [1,0])for(let x=0;x<250;x++)for(let y=0;y<100;y++){
  const a=[x/100,y/100,z],b=[(x+1)/100,y/100,z],c=[(x+1)/100,(y+1)/100,z],d=[x/100,(y+1)/100,z]
  triangles.push([a,b,c],[a,c,d])
 }
 return triangles
}
async function beginLargeBox(page){
 await expect(page.getByTestId('boundary-region-canvas')).toHaveAttribute('data-triangle-count','100000')
 await page.getByRole('button',{name:'+Z',exact:true}).click();await page.getByRole('button',{name:'Box select',exact:true}).click()
 const r=await page.getByTestId('boundary-region-canvas').boundingBox()
 await page.evaluate(()=>{window.__boxFrames=[];window.__boxActive=true;let last=performance.now();function tick(now){if(!window.__boxActive)return;window.__boxFrames.push(now-last);last=now;requestAnimationFrame(tick)}requestAnimationFrame(tick)})
 const start=Date.now();await page.mouse.move(r.x+r.width*.02,r.y+r.height*.02);await page.mouse.down();await page.mouse.move(r.x+r.width*.98,r.y+r.height*.98);await page.mouse.up()
 return start
}
test('STL boundary regions 100000 triangle box uses visible original IDs without blocking frames',async({page})=>{
 const {state,errors}=await reviewFixture(page,{triangles:hundredThousandTriangles()})
 const start=await beginLargeBox(page)
 await expect(page.getByText('50000 selected triangles',{exact:true})).toBeVisible({timeout:10000})
 const elapsed=Date.now()-start,frames=await page.evaluate(()=>{window.__boxActive=false;return window.__boxFrames})
 expect(elapsed).toBeLessThan(6000);expect(frames.length).toBeGreaterThan(2);expect(Math.max(...frames)).toBeLessThan(500)
 await page.getByRole('textbox',{name:'Region name',exact:true}).fill('front');await page.getByRole('button',{name:'Name selection',exact:true}).click();await page.getByRole('button',{name:'Preview regions',exact:true}).click()
 await expect(page.getByRole('button',{name:'Confirm and save',exact:true})).toBeEnabled()
 const ids=state.requests[0].command.regions[0].selector.indices
 expect(ids).toHaveLength(50000);expect(new Set(ids).size).toBe(50000);expect(Math.min(...ids)).toBe(0);expect(Math.max(...ids)).toBe(49999)
 const stats={triangles:100000,frontVisible:50000,selected:ids.length,elapsedMs:elapsed,frames:frames.length,maxFrameGapMs:Math.max(...frames)}
 writeFileSync(path.join(process.env.PREPFOAM_CASE_SAVE_EVIDENCE||tmpdir(),'box-100k.json'),JSON.stringify(stats,null,2));expect(errors).toEqual([])
})
test('STL boundary regions 100000 triangle box cancellation discards partial results',async({page})=>{
 const {errors}=await reviewFixture(page,{triangles:hundredThousandTriangles()})
 await beginLargeBox(page);await expect(page.getByTestId('boundary-box-progress')).toBeVisible()
 const start=Date.now();await page.getByRole('button',{name:'Cancel selection',exact:true}).click();const elapsed=Date.now()-start
 await expect(page.getByTestId('boundary-box-progress')).toHaveCount(0);await expect(page.getByText('0 selected triangles',{exact:true})).toBeVisible()
 // Drain two animation frames so an obsolete asynchronous selection cannot publish later.
 await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))))
 await expect(page.getByText('0 selected triangles',{exact:true})).toBeVisible();expect(elapsed).toBeLessThan(500)
 writeFileSync(path.join(process.env.PREPFOAM_CASE_SAVE_EVIDENCE||tmpdir(),'box-cancel-100k.json'),JSON.stringify({triangles:100000,cancelMs:elapsed,noPartialSelection:true},null,2));expect(errors).toEqual([])
})

test('STL boundary regions pathological box selection times out without applying partial IDs',async({page})=>{
 // Spread the other faces far away: stress coincident BVH leaves without billions of raster fragments.
 const triangles=Array.from({length:50000},()=>[[0,0,0],[1,0,0],[0,1,0]])
 for(let i=0;i<50000;i++){const x=10000+(i%250)/10,y=10000+Math.floor(i/250)/10;triangles.push([[x,y,0],[x+.05,y,0],[x,y+.05,0]])}
 const {errors}=await reviewFixture(page,{triangles})
 const start=await beginLargeBox(page)
 await expect(page.getByRole('alert').filter({hasText:'Box selection exceeded its time limit'})).toBeVisible({timeout:8000})
 await expect(page.getByText('0 selected triangles',{exact:true})).toBeVisible();await expect(page.getByTestId('boundary-box-progress')).toHaveCount(0)
 const elapsed=Date.now()-start,frames=await page.evaluate(()=>{window.__boxActive=false;return window.__boxFrames})
 expect(elapsed).toBeLessThan(6500);expect(frames.length).toBeGreaterThan(2);expect(Math.max(...frames)).toBeLessThan(500)
 writeFileSync(path.join(process.env.PREPFOAM_CASE_SAVE_EVIDENCE||tmpdir(),'box-timeout-100k.json'),JSON.stringify({triangles:100000,elapsedMs:elapsed,frames:frames.length,maxFrameGapMs:Math.max(...frames),noPartialSelection:true},null,2));expect(errors).toEqual([])
})

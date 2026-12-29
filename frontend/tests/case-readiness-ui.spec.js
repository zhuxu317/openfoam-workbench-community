import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
const artifacts = mkdtempSync(path.join(tmpdir(), 'ofw-daily-ui-'))
let server, url
test.beforeAll(async () => {
  server = await createServer({ configFile: false, root: path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..'),
    cacheDir: path.join(artifacts, 'cache'), server: { host: '127.0.0.1', port: 0, watch: null }, plugins: [vue(), {
      name: 'readiness-test', resolveId: id => id === 'virtual:readiness' ? '\0virtual:readiness' : null,
      configureServer(s) { s.middlewares.use('/__test', (_req, res) => { res.setHeader('Content-Type', 'text/html'); res.end('<meta name="viewport" content="width=device-width,initial-scale=1"><div id="app"></div><script type="module" src="/@id/virtual:readiness"></script>') }) },
      load(id) { if (id === '\0virtual:readiness') return `import {createApp,h,reactive} from 'vue'; import Panel from '/src/components/CaseReadiness.vue'; import '/src/style.css';
        const w=reactive({workflow:{caseName:'same-name',geometry:{case_path:'/workspace/a'}},dirty:false,
          saved:{name:'same-name',case_path:'/workspace/a',host:'linux-host',workspace_id:'workspace-one',case_id:'case-a',revision:'a',case_status:{preparation_stage:'solver',has_mesh:true,mesh_synchronization:'stale_or_pending',inspection_status:'not_checked',next_action:{node:'solver_select',label:'Select Simulation type'}}},
          connection:{targets:[],view_sessions:[]},file:'',node:'',draft:false}); window.w=w;
        createApp({render:()=>h('header',{style:'display:flex;max-width:100%;padding:12px;background:white'},[h(Panel,{ref:el=>window.panel=el,workflow:w.workflow,saved:w.saved,connection:w.connection,dirty:w.dirty,interaction:w.interaction,
          onFile:f=>w.file=f,onNavigate:n=>w.node=n,onDraft:()=>w.draft=true,onChecked:()=>{w.saved.case_status.inspection_status='current'}}),
          h('button',{disabled:!w.saved?.case_id,onClick:()=>window.panel?.checkCase()},'Check Case')])}).mount('#app')` },
    }] })
  await server.listen(); url = `http://127.0.0.1:${server.httpServer.address().port}/__test`
})
test.afterAll(async () => { await server?.close(); console.log('Daily UI evidence: '+artifacts) })
const report = (id = 'case-a') => ({ case_id:id, input_revision:'a', preparation_stage:'solver', scope:'read-only-static-saved-case', checked_at:'2026-09-19T00:00:00Z',
  overall:{status:'needs_preparation',errors:0,warnings:1}, mesh:{dictionary_background_bounds:{max:[1,1,1]},final_mesh_bounds:{status:'not_checked'}},
  not_checked:[{status:'not_checked',scope:'checkMesh and solver'}], findings:[{id:'scene-background-bounds-mismatch',severity:'warning',
    observed:'Scene and background differ; final mesh not inferred.',basis:'Dictionary bounds are not final mesh bounds.',
    suggested_action:'Review the intended domain.',evidence:[{source:'system/blockMeshDict',sha256:'abc',hash_scope:'full'}]}] })
test('identity, mismatch, static evidence, draft and file navigation at narrow widths', async ({ page }) => {
  const errors=[], calls=[]
  page.on('pageerror', e=>errors.push(e.message))
  await page.route('**/api/**', route=>{calls.push([route.request().method(),route.request().url()]); return route.fulfill({json:route.request().url().endsWith('/check')?report():{report:null,status:'not_checked'}})})
  await page.goto(url)
  await expect(page.getByRole('button',{name:'Case identity',exact:true})).toContainText('same-name')
  await expect(page.locator('.case-readiness .identity-line')).not.toContainText('Mesh needs review')
  await page.evaluate(()=>{w.connection.targets=[{identity_id:'mac',case_id:'case-b',operation:'check',at:1}]})
  await expect(page.getByText('Case mismatch',{exact:true})).toBeVisible()
  await page.getByRole('button',{name:'Case identity',exact:true}).click()
  await expect(page.getByText('View unavailable (optional)',{exact:true})).toBeVisible()
  await expect(page.getByText('No task bound to this page',{exact:true})).toBeVisible()
  await expect(page.getByText('Not confirmed',{exact:true})).toBeVisible()
  await expect(page.getByText('Different Case ID',{exact:true})).toBeVisible()
  await page.getByText('Case files and status').click()
  await expect(page.getByText('Mesh needs review', {exact:true})).toBeVisible()
  await page.getByRole('button',{name:'Close identity'}).click()
  await page.getByRole('button',{name:'Check Case',exact:true}).click()
  await expect(page.getByText('Saved Case needs review')).toBeVisible()
  await expect(page.getByText('Scene background bounds mismatch')).toBeVisible()
  await expect(page.getByText('scene-background-bounds-mismatch',{exact:true})).toBeHidden()
  await page.getByText('Technical details and evidence',{exact:true}).first().click()
  await page.getByRole('button',{name:'system/blockMeshDict',exact:true}).click()
  await expect.poll(()=>page.evaluate(()=>w.file)).toBe('system/blockMeshDict')
  await page.getByRole('button',{name:'Check Case',exact:true}).click()
  await page.evaluate(()=>{w.dirty=true})
  await expect(page.getByText(/This report is outdated/)).toBeVisible()
  for (const width of [1440,680,390]) {
    await page.setViewportSize({width,height:900})
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)
    await page.screenshot({path:path.join(artifacts,`inspection-${width}.png`),fullPage:true})
  }
  await page.getByRole('button',{name:'View settings',exact:true}).click()
  await expect.poll(()=>page.evaluate(()=>w.node)).toBe('mesh_overview')
  await page.getByRole('button',{name:'Check Case',exact:true}).click()
  await page.getByRole('button',{name:'Review engineering draft'}).click()
  await expect.poll(()=>page.evaluate(()=>w.draft)).toBe(true)
  expect(calls.every(([method])=>method==='GET')).toBe(true)
  expect(calls.some(([,url])=>url.includes('/copilot/'))).toBe(false)
  expect(errors).toEqual([])
})
test('checklist compares only matching saved goals on demand and keeps stale points out', async ({page})=>{
  const reads=[]
  const source={study:'channel',metric:'q',revision:'s'}
  const goal={name:'Outlet flow',unit:'L/min',mode:'gte',limit:.45,source}
  const study={instance_id:'channel',case_path:'/workspace/a',requested_case_path:'/workspace/a',
    input_revision:'a',document_revision:'s',baseline_current:true,summary:{},
    definition:{metrics:[{id:'q',unit:'L/min'}]},
    rows:[.24,.48,.72].map((value,i)=>({id:String(i),name:'DP'+(i+1),state:'done',comparable:true,screening_only:true,
      metrics:{q:{evidence:'verified',current:true,value}}}))}
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname
    reads.push([path,route.request().method()])
    return route.fulfill({json:path.endsWith('/check')?report():path.endsWith('/plan')?
      {document:{design:{goals:[goal]}}}:study})
  })
  await page.setViewportSize({width:390,height:720})
  await page.goto(url)
  await page.getByRole('button',{name:'Check Case',exact:true}).click()
  const panel=page.locator('.saved-goals')
  await expect(panel).toBeVisible()
  expect(reads).toHaveLength(1)
  await panel.locator('summary').click()
  await expect(panel).toContainText('≥ 0.45 L/min')
  expect(reads).toHaveLength(2)
  const compare=panel.getByRole('button',{name:'Compare points'})
  await compare.click()
  await expect(panel.locator('.met')).toHaveCount(2)
  await expect(panel.locator('.miss')).toHaveCount(1)
  await expect(panel).toContainText('Screening results')
  study.rows[1].state='stale'
  await compare.click()
  await expect(panel.locator('.reading').nth(1)).toContainText('Stale')
  await expect(panel.locator('.met')).toHaveCount(1)
  study.document_revision='other'
  await compare.click()
  await expect(panel).toContainText('Unavailable or changed')
  await expect(panel.locator('.reading')).toHaveCount(0)
  expect(reads.every(([,method])=>method==='GET')).toBeTruthy()
  await page.getByRole('navigation',{name:'Study checklist'}).getByRole('button',{name:/Boundaries/}).click()
  expect(await page.evaluate(()=>w.node)).toBe('bc_overview')
})
test('late response for same-name different Case never contaminates the new Case', async ({page})=>{
  let release
  const delayed = new Promise(resolve=>release=resolve)
  await page.route('**/api/**',async route=>{await delayed;return route.fulfill({json:report('case-a')})})
  await page.goto(url)
  await page.getByRole('button',{name:'Check Case',exact:true}).click()
  await page.evaluate(()=>{w.workflow.geometry.case_path='/workspace/b';w.saved={...w.saved,case_id:'case-b',case_path:'/workspace/b',revision:'b'}})
  release()
  await expect(page.getByText('Scene background bounds mismatch')).toHaveCount(0)
  await expect(page.getByText(/No current inspection is available/)).toBeVisible()
})
test('connection failure and check rejection cannot render success', async ({page})=>{
  await page.route('**/api/**',route=>route.fulfill({status:409,json:{detail:{code:'inspection_inputs_changed'}}}))
  await page.goto(url)
  await page.evaluate(()=>{w.connection={error:'expired'}})
  await expect(page.getByText('Offline',{exact:true})).toBeVisible()
  await page.getByRole('button',{name:'Check Case',exact:true}).click()
  await expect(page.getByRole('alert')).toContainText('inspection_inputs_changed')
  await expect(page.getByRole('alert')).toContainText('No successful check')
})
test('no Case and long Case identity remain readable', async ({page})=>{
  await page.goto(url)
  await page.evaluate(()=>{w.workflow={caseName:'',geometry:null};w.saved=null})
  await expect(page.getByRole('button',{name:'Check Case',exact:true})).toBeDisabled()
  await expect(page.getByRole('button',{name:'Case identity',exact:true})).toContainText('No Case selected')
  await page.evaluate(()=>{w.workflow.caseName='very-long-case-name-'.repeat(20)})
  await page.setViewportSize({width:390,height:900})
  await page.getByRole('button',{name:'Case identity',exact:true}).click()
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)
})
test('identity never presents a saved workflow revision as a confirmed display', async ({page})=>{
  await page.goto(url)
  await page.evaluate(()=>{w.workflow.pluginRevision='saved-but-not-rendered'})
  await page.getByRole('button',{name:'Case identity',exact:true}).click()
  await expect(page.getByText('Not confirmed',{exact:true})).toBeVisible()
  await expect(page.getByText('saved-but-not-rendered',{exact:true})).toHaveCount(0)
  await page.evaluate(()=>{w.interaction={status:'synced',binding:{case_id:'case-a'},saved:{case_id:'case-a',revision:'actually-rendered'}}})
  await expect(page.getByText('actually-rendered',{exact:true})).toBeVisible()
  await page.evaluate(()=>{w.interaction.status='pending'})
  await expect(page.getByText('Not confirmed',{exact:true})).toBeVisible()
})
test('directed inspection returns its failure to the display controller', async ({page})=>{
  await page.route('**/api/**',route=>route.fulfill({status:503,json:{detail:{code:'inspection_unavailable'}}}))
  await page.goto(url)
  expect(await page.evaluate(()=>window.panel.openReport())).toEqual({status:'failed',detail:'inspection_unavailable'})
  await expect(page.getByRole('alert')).toContainText('HTTP 503 · inspection_unavailable')
  await expect(page.getByRole('alert')).toContainText('retry the static check')
})
test('freshness and failures stay visible without technical header clutter', async ({page})=>{
  await page.route('**/api/**',route=>route.fulfill({json:report()}))
  await page.goto(url)
  await page.getByRole('button',{name:'Check Case',exact:true}).click()
  await expect(page.locator('.case-readiness .identity-line')).not.toContainText('needs_preparation')
  await page.evaluate(()=>{w.saved.case_status.primary_blocker={id:'missing-field',observed:'Missing required field T',suggested_action:'Review fields'};w.saved.case_status.inspection_result={status:'blocked'}})
  await expect(page.locator('.case-readiness .identity-line')).not.toContainText('Missing required field T')
  await page.evaluate(()=>{w.saved.revision='new-saved-inputs'})
  await expect(page.getByText(/This report is outdated/)).toBeVisible()
})

test('late cached inspection cannot replace a fresh manual check for the same Case', async ({ page }) => {
  let release
  const delayed = new Promise(resolve => { release = resolve })
  await page.route('**/api/**', async route => {
    if (route.request().url().endsWith('/inspection')) {
      await delayed
      return route.fulfill({ json: { report: { ...report(), input_revision: 'old' }, status: 'stale' } })
    }
    return route.fulfill({ json: report() })
  })
  await page.goto(url)
  await page.evaluate(() => { window.oldInspection = window.panel.openReport() })
  await page.evaluate(() => { w.saved.case_status.inspection_status = 'stale' })
  await page.getByRole('button', { name: 'Close inspection' }).click()
  await page.getByRole('button', { name: 'Check Case', exact: true }).click()
  await expect(page.getByText('Saved Case needs review')).toBeVisible()
  await expect(page.getByText(/This report is outdated/)).toHaveCount(0)
  release()
  await page.evaluate(() => window.oldInspection)
  await expect(page.getByText('Saved Case needs review')).toBeVisible()
  await expect(page.getByText(/This report is outdated/)).toHaveCount(0)
})

test('late connection checks and timeouts do not mislabel a tab as a different Case', async ({ page }) => {
  await page.goto(url)
  const mismatch = page.getByRole('button', { name: 'Case mismatch' })
  await page.evaluate(() => { window.w.connection = { pendingCheck:true, targets:[{case_id:'case-b'}] } })
  await expect(page.getByText('Checking connection…')).toBeVisible()
  await expect(mismatch).toBeHidden()
  await page.evaluate(() => { window.w.connection = { timedOut:true, error:'timeout', targets:[{case_id:'case-b'}] } })
  await expect(page.getByText('Check timed out')).toBeVisible()
  await expect(mismatch).toBeHidden()
  await page.evaluate(() => { window.w.connection = { targets:[{case_id:'case-b'}] } })
  await expect(mismatch).toBeVisible()
  await mismatch.click()
  await expect(page.getByText(/Switch to the matching tab/)).toBeVisible()
})

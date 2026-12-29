import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdtempSync, readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const artifacts = mkdtempSync(path.join(tmpdir(), 'ofw-studio-session-'))
let server, url
test.beforeAll(async () => {
  server = await createServer({ root, configFile: false, cacheDir: path.join(artifacts, 'vite'),
    server: { host: '127.0.0.1', port: 0, watch: null }, plugins: [vue(), {
      name: 'studio-session-fixture',
      configureServer(s) { s.middlewares.use('/fixture.html', (_req, res) => {
        res.setHeader('Content-Type', 'text/html'); res.end('<div id="app"></div><script type="module" src="/@id/virtual:studio-session"></script>')
      }) },
      resolveId(id) { if (id === 'virtual:studio-session') return '\0virtual:studio-session' },
      load(id) { if (id === '\0virtual:studio-session') return `import {createApp,h,reactive} from 'vue';
        import Studio from '/src/components/GeometryStudio.vue'; import '/src/style.css';
        const state=reactive({path:'/case/a',open:true,imported:[]});window.studioFixture=state;
        createApp({render:()=>h(Studio,{open:state.open,casePath:state.path,onClose:()=>state.open=false,onImported:result=>state.imported.push(result)})}).mount('#app');` },
    }] })
  await server.listen(); url = `http://127.0.0.1:${server.httpServer.address().port}/fixture.html`
})
test.afterAll(async () => { await server?.close() })

function session(casePath, version = 1) {
  return { session_id: 'gs_' + (casePath.endsWith('/a') ? 'a' : 'b').repeat(32), version, cursor: 0,
    spec: { units: 'm', tolerance: .01, operations: [], patches: {}, groups: {} },
    preview: { points: [], triangles: [], bodies: [], faces: [] },
    validation: { status: 'passed', errors: [] }, commit_scope: 'surface-checked', groups: [], history: [], compute: { stage: 'idle' } }
}
async function setup(page, sourceParameters = null, inspectionOnly = false) {
  page.on('pageerror', error => { throw error })
  const records = []
  const versions = new Map([['/case/a', 1], ['/case/b', 1]])
  await page.route('**/api/geometry-studio/**', async route => {
    const request = route.request(), endpoint = new URL(request.url()).pathname
    if (request.method() === 'GET') return route.fulfill({ json: endpoint.endsWith('/capabilities')
      ? { adapters: [{ adapter: 'build123d', available: true, kernel: 'Fixture kernel' }] }
      : endpoint.endsWith('/examples') ? { examples: [] } : { revision: null } })
    const body = request.postDataJSON(); records.push({ endpoint, ...body })
    if (endpoint.endsWith('/open')) {
      const opened = session(body.case_path, versions.get(body.case_path))
      if (sourceParameters) {
        opened.spec.units = 'mm'
        opened.spec.source = { parameters: sourceParameters }
        opened.validation = { status: 'passed', watertight: true, surface_area: 2400, volume: 12000, errors: [] }
      }
      if (inspectionOnly) {
        opened.commit_scope = 'inspection'
        opened.validation = { status: 'failed', watertight: false, volume: 12000, errors: ['Export surface is not watertight'] }
      }
      return route.fulfill({ json: opened })
    }
    if (body.version !== versions.get(body.case_path)) return route.fulfill({ status: 409, json: { detail: 'stale fixture session' } })
    versions.set(body.case_path, body.version + 1)
    const next = session(body.case_path, body.version + 1)
    return route.fulfill({ json: endpoint.endsWith('/commit') ? { revision: 'r000001', session: next } : next })
  })
  await page.goto(url)
  await expect(page.getByText('Fixture kernel connected')).toBeVisible()
  await page.getByTestId('open-parameter-links').click()
  if(!sourceParameters)await page.getByRole('tab',{name:'Operations',exact:true}).click()
  return records
}

test('reference surfaces can be saved for inspection while failed checks remain visible', async ({ page }) => {
  await setup(page, null, true)
  await expect(page.getByText('Reference surface · save for inspection.', {exact:false})).toBeVisible()
  await expect(page.getByText('Export surface is not watertight', {exact:true})).toBeVisible()
  await expect(page.getByTitle('Commit immutable geometry revision')).toBeEnabled()
  await expect(page.getByTestId('geometry-apply-workbench')).toBeEnabled()
  await expect(page.getByTestId('geometry-studio-properties')).not.toContainText('Volume 12000')
})

test('Commit nested session refreshes the version used by the next geometry operation', async ({ page }) => {
  const requests = await setup(page)
  await page.getByTitle('Create box', { exact: true }).click()
  await expect(page.getByText('box added', { exact: true })).toBeVisible()
  await page.getByTitle('Commit immutable geometry revision').click()
  await expect(page.getByText(/r000001 committed/)).toBeVisible()
  await page.getByTitle('Create box', { exact: true }).click()
  await expect(page.getByText('box added', { exact: true })).toBeVisible()
  expect(requests.filter(item => !item.endpoint.endsWith('/open')).map(item => item.version)).toEqual([1, 2, 3])
  await expect(page.getByText('stale fixture session')).toHaveCount(0)
  await expect(page.getByTitle('Import revision into Workbench')).toHaveCount(0)
})

test('adoption consumes its returned session version before the next edit', async ({ page }) => {
  const requests = await setup(page)
  await page.getByTitle('Commit immutable geometry revision').click()
  await page.route('**/revisions/import', async route => {
    const body = route.request().postDataJSON()
    requests.push({ endpoint: '/adopt', ...body })
    expect(body.version).toBe(2)
    await route.fulfill({ json: { revision: 'r000001', mesh_stale: true, session: { ...session('/case/a', 3), base_revision: 'r000001', committed_revision: 'r000001' } } })
  })
  let version
  await page.route('**/sessions/operation', async route => {
    const body = route.request().postDataJSON(); version = body.version
    await route.fulfill({ json: session('/case/a', 4) })
  })
  await page.getByTitle('Import revision into Workbench').click()
  await expect(page.getByText(/imported · mesh marked stale/)).toBeVisible()
  await page.getByTitle('Create box', { exact: true }).click()
  await expect(page.getByText('box added', { exact: true })).toBeVisible()
  expect(version).toBe(3)
  await expect(page.getByTitle('Import revision into Workbench')).toHaveCount(0)
})

test('obsolete geometry response cannot replace the new Case session or its commit', async ({ page }) => {
  await setup(page)
  let release
  await page.route('**/sessions/operation', route => new Promise(resolve => {
    release = async () => { await route.fulfill({ json: session('/case/a', 2) }); resolve() }
  }))
  await page.getByTitle('Create box', { exact: true }).click()
  await expect.poll(() => Boolean(release)).toBe(true)
  await page.evaluate(() => { studioFixture.path = '/case/b' })
  await expect(page.getByText('/case/b · revision draft', { exact: true })).toBeVisible()
  await page.getByTitle('Commit immutable geometry revision').click()
  await expect(page.getByText(/r000001 committed/)).toBeVisible()
  await release()
  await expect(page.getByText('/case/b · revision r000001', { exact: true })).toBeVisible()
  await expect(page.getByText('box added', { exact: true })).toHaveCount(0)
})

test('obsolete adoption completion does not emit into a different Case', async ({ page }) => {
  await setup(page)
  await page.getByTitle('Commit immutable geometry revision').click()
  await expect(page.getByText(/r000001 committed/)).toBeVisible()
  let release
  await page.route('**/revisions/import', route => new Promise(resolve => {
    release = async () => { await route.fulfill({ json: { revision: 'r000001', mesh_stale: true } }); resolve() }
  }))
  await page.getByTitle('Import revision into Workbench').click()
  await expect.poll(() => Boolean(release)).toBe(true)
  await page.evaluate(() => { studioFixture.path = '/case/b' })
  await expect(page.getByText('/case/b · revision draft', { exact: true })).toBeVisible()
  await release()
  expect(await page.evaluate(() => studioFixture.imported)).toEqual([])
  await expect(page.getByText(/imported · mesh marked stale/)).toHaveCount(0)
})

test('a late session-open failure cannot replace the new Case error state', async ({ page }) => {
  await setup(page)
  await page.getByLabel('Close Geometry Studio').click()
  let release
  await page.route('**/sessions/open', route => {
    if (route.request().postDataJSON().case_path !== '/case/a') return route.fallback()
    return new Promise(resolve => { release = async () => {
      await route.fulfill({ status: 503, json: { detail: 'old session unavailable' } }); resolve()
    } })
  })
  await page.evaluate(() => { studioFixture.open = true })
  await expect.poll(() => Boolean(release)).toBe(true)
  await page.evaluate(() => { studioFixture.path = '/case/b' })
  await expect(page.getByText('/case/b · revision draft', { exact: true })).toBeVisible()
  await release()
  await expect(page.getByText('old session unavailable')).toHaveCount(0)
})

test('closing and reopening Studio offers the saved draft and resumes its exact optimistic version', async ({ page }) => {
  await setup(page)
  await page.getByLabel('Close Geometry Studio').click()
  const id = 'gs_' + 'a'.repeat(32)
  await page.route('**/sessions?*', route => route.fulfill({ json: { sessions: [{ session_id: id,
    status: 'open', version: 8, edits: 3, label: 'Move imported bracket', updated_at: 1793000000, base_is_current: true }] } }))
  await page.route('**/sessions/' + id + '?*', route => route.fulfill({ json: { ...session('/case/a', 8), history: ['Open', 'Imported', 'Move imported bracket'] } }))
  await page.evaluate(() => { studioFixture.open = true })
  await expect(page.getByTestId('geometry-session-recovery')).toBeVisible()
  await page.getByRole('button', { name: 'Resume', exact: true }).click()
  await expect(page.getByTestId('geometry-session-recovery')).toHaveCount(0)
  await expect(page.getByTitle('Create box', { exact: true })).toBeVisible()
  let requestedVersion
  await page.route('**/sessions/operation', route => {
    requestedVersion = route.request().postDataJSON().version
    return route.fulfill({ json: session('/case/a', 9) })
  })
  await page.getByTitle('Create box', { exact: true }).click()
  await expect(page.getByText('box added', { exact: true })).toBeVisible()
  expect(requestedVersion).toBe(8)
})

test('unit changes preserve physical dimensions and unapplied edits survive selection and Commit', async ({ page }) => {
  await setup(page)
  const populated = { ...session('/case/a', 2), spec: { ...session('/case/a').spec,
    operations: [{ id: 'box', type: 'box', size: [1, 2, 3] }, { id: 'other', type: 'box', size: [2, 2, 2] }] },
    preview: { bodies: [{ id: 'box', label: 'First body' }, { id: 'other', label: 'Second body' }], faces: [] } }
  await page.route('**/sessions/operation', route => route.fulfill({ json: populated }))
  await page.getByTitle('Create box', { exact: true }).click()
  await page.getByRole('tab',{name:'Dimensions',exact:true}).click()
  await page.getByLabel('Document units', { exact: true }).selectOption('mm')
  await expect(page.getByLabel('Size x', { exact: true })).toHaveValue('1000')
  await page.getByLabel('Size x', { exact: true }).fill('1200')
  await page.getByRole('button', { name: /First body/ }).click()
  await page.getByRole('button', { name: /Second body/ }).click()
  await expect(page.getByLabel('Size x', { exact: true })).toHaveValue('1200')
  await expect(page.getByText(/Recompute or reset the edited dimensions and apply/)).toBeVisible()
  await page.getByTitle('Commit immutable geometry revision').click()
  await expect(page.getByText(/r000001 committed/)).toHaveCount(0)
  let spec
  await page.route('**/sessions/settings', route => {
    spec = route.request().postDataJSON().spec
    return route.fulfill({ json: { ...populated, version: 3, spec } })
  })
  await page.getByRole('button', { name: 'Recompute', exact: true }).click()
  await expect(page.getByText('parameters applied to draft', { exact: true })).toBeVisible()
  expect(spec.operations.map(op => op.size)).toEqual([[1200, 2000, 3000], [2000, 2000, 2000]])
  expect(spec.tolerance).toBe(10)
})

test('source documents expose declared parameters and retain a single modeling authority', async ({ page }) => {
  await setup(page)
  const code = 'result = {"bracket": Box(params["length"], 2, 3)}'
  const populated = { ...session('/case/a', 2), source_text: code,
    spec: { ...session('/case/a').spec, source: { language: 'build123d-safe-v1', parameters: { length: { value: 1, unit: 'm' } } } } }
  await page.route('**/sessions/operation', route => route.fulfill({ json: populated }))
  await page.getByTitle('Create box', { exact: true }).click()
  await expect(page.getByLabel('CAD construction source')).toHaveValue(code)
  await expect(page.getByTitle('Create box', { exact: true })).toBeDisabled()
  await page.getByRole('tab',{name:'Dimensions',exact:true}).click()
  await expect(page.getByLabel('Document units', { exact: true })).toBeDisabled()
  await page.getByLabel('Source parameter length').fill('2')
  let spec
  await page.route('**/sessions/settings', route => {
    spec = route.request().postDataJSON().spec
    return route.fulfill({ json: { ...populated, version: 3, spec } })
  })
  await page.getByRole('button', { name: 'Recompute', exact: true }).click()
  await expect(page.getByText('parameters applied to draft', { exact: true })).toBeVisible()
  expect(spec.source.parameters.length).toEqual({ value: 2, unit: 'm' })
  expect(spec.operations).toEqual([])
})

test('legacy geometry copy is explicit, hash scoped and retained as an isolated draft', async ({ page }) => {
  await setup(page)
  await page.getByLabel('Close Geometry Studio').click()
  const item = { id: '.prepfoam/freecad/revisions/rlegacy/exports/model.step', sha256: 'a'.repeat(64),
    label: 'saved-bracket.step', kind: 'current CAD export' }
  await page.route('**/legacy-sources?*', route => route.fulfill({ json: { sources: [item] } }))
  await page.evaluate(() => { studioFixture.open = true })
  const section = page.getByTestId('legacy-geometry-import')
  await section.locator('summary').click()
  await section.getByRole('checkbox').check()
  let payload
  await page.route('**/sessions/migrate', route => {
    payload = route.request().postDataJSON()
    return route.fulfill({ json: { ...session('/case/a', 2),
      preview: { bodies: [{ id: 'imported_bracket', label: 'Saved bracket' }], faces: [] } } })
  })
  await section.getByRole('button', { name: 'Copy selected to draft' }).click()
  await expect(page.getByText(/Saved geometry copied to this draft/)).toBeVisible()
  expect(payload).toMatchObject({ case_path: '/case/a', version: 1, confirm: true,
    sources: [{ id: item.id, sha256: item.sha256 }] })
  await expect(page.getByTitle('Import revision into Workbench')).toHaveCount(0)
  expect(await page.evaluate(() => studioFixture.imported)).toEqual([])
})


test('docked Studio panels leave a clear viewport and readable source dimensions at laptop size', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 })
  await setup(page, { length: { value: 60, unit: 'mm', label: 'Overall length' }, thickness: { value: 5, unit: 'mm', label: 'Plate thickness' } })
  const tree = await page.getByTestId('geometry-studio-tree').boundingBox()
  const viewport = await page.getByTestId('geometry-studio-viewport').boundingBox()
  const properties = await page.getByTestId('geometry-studio-properties').boundingBox()
  expect(tree.x + tree.width).toBeLessThanOrEqual(viewport.x + 1)
  expect(viewport.x + viewport.width).toBeLessThanOrEqual(properties.x + 1)
  expect(viewport.width).toBeGreaterThan(650)
  for (const name of ['length', 'thickness']) {
    const input = page.getByLabel(`Source parameter ${name}`, { exact: true })
    await expect(input).toBeVisible()
    const label = await input.locator('xpath=ancestor::div[contains(@class,"property-row")]').locator('.property-label').boundingBox(), control = await input.boundingBox()
    expect(label.width).toBeGreaterThan(80)
    expect(label.x + label.width).toBeLessThanOrEqual(control.x)
    expect(control.x + control.width).toBeLessThan(properties.x + properties.width)
  }
  await expect(page.getByTestId('geometry-studio-properties')).toContainText('2400.0 mm²')
  await expect(page.getByTestId('geometry-studio-properties')).toContainText('12000 mm³')
  await page.getByLabel('Source parameter length', { exact: true }).fill('61')
  await expect(page.getByLabel('Source parameter length', { exact: true })).toHaveValue('61')
  await page.screenshot({ path: path.join(artifacts, 'docked-studio-1280x720.png') })
})

async function editableSource(page){
  const records=[],state={...session('/case/a'),base_revision:'r000001',source_text:'result = {"rack_a": Box(params["length"], 1, 1), "rack_b": Pos(4,0,0) * Box(1,1,1)}',
    spec:{...session('/case/a').spec,source:{language:'build123d-safe-v1',parameters:{length:{value:2,unit:'m',label:'Rack length'}}}},
    preview:{triangle_count:12,bodies:['rack_a','rack_b'].map((id,index)=>({id,label:id,capabilities:['inspect','placement','cad_boolean'],
      bounds:{min:[index*4,0,0],max:[index*4+1,1,1]}})),faces:[]}}
  const copy=value=>JSON.parse(JSON.stringify(value))
  let history=[copy(state)],cursor=0
  await page.route('**/yacv/index.html*',route=>route.fulfill({contentType:'text/html',body:'<div>Fixture CAD view</div>'}))
  await page.route('**/api/geometry-studio/**',async route=>{
    const request=route.request(),endpoint=new URL(request.url()).pathname
    const reply=(body,status=200)=>route.fulfill({json:copy(body),status})
    if(request.method()==='GET'){
      if(endpoint.endsWith('/capabilities'))return reply({adapters:[{adapter:'build123d',available:true,kernel:'Fixture kernel',source_available:true}]})
      if(endpoint.endsWith('/current'))return reply({revision:state.base_revision})
      if(endpoint.endsWith('/examples'))return reply({examples:[]})
      if(endpoint.endsWith('/legacy-sources'))return reply({sources:[]})
      if(endpoint.endsWith('/sessions'))return reply({sessions:[{session_id:state.session_id,status:'open',edits:cursor,version:state.version,label:'Source draft',base_is_current:true}]})
      return reply(state)
    }
    const body=request.postDataJSON();records.push({endpoint,...body})
    if(endpoint.endsWith('/open'))return reply(state)
    if(body.version!==state.version)return reply({detail:'Source draft changed'},409)
    if(endpoint.endsWith('/source')&&body.source_code.includes('import os'))return reply({detail:{message:'Only bounded build123d source is supported'}},422)
    const version=state.version+1
    if(endpoint.endsWith('/settings'))state.spec=body.spec
    if(endpoint.endsWith('/operation')){
      const operation=body.operation;state.spec.operations.push(operation)
      if(operation.type==='translate'){
        const target=state.preview.bodies.find(item=>item.id===operation.target)
        for(const key of ['min','max'])target.bounds[key]=target.bounds[key].map((value,index)=>value+operation.vector[index])
      }
    }
    if(endpoint.endsWith('/source')){state.source_text=body.source_code;state.spec.source.parameters=body.source_parameters}
    if(endpoint.endsWith('/undo')||endpoint.endsWith('/redo')){
      cursor+=endpoint.endsWith('/undo')?-1:1
      Object.assign(state,copy(history[cursor]))
    }else if(!endpoint.endsWith('/commit')&&!endpoint.endsWith('/revisions/import')){
      history=history.slice(0,cursor+1);history.push(copy(state));cursor++
    }
    state.version=version;state.cursor=cursor;state.can_redo=cursor<history.length-1
    state.history=history.map((_,index)=>index?'Draft edit':'Saved geometry')
    if(endpoint.endsWith('/commit')){state.committed_revision='r000002';return reply({revision:'r000002',session:state})}
    if(endpoint.endsWith('/revisions/import')){
      state.base_revision='r000002'
      return reply({revision:'r000002',mesh_stale:true,impact:{mesh:'stale',boundary_conditions:'stale'},session:state})
    }
    return reply(state)
  })
  await page.goto(url)
  await expect(page.getByRole('tab',{name:'Dimensions',exact:true})).toHaveAttribute('aria-selected','true')
  await expect(page.getByLabel('Source parameter length')).toHaveValue('2')
  return {state,records}
}

test('source dimensions body transforms undo and one Apply retain source authority and exact revision handoff',async({page})=>{
  const {state,records}=await editableSource(page)
  await page.getByLabel('Source parameter length').fill('3')
  await page.getByRole('button',{name:'Recompute',exact:true}).click()
  await expect.poll(()=>state.spec.source.parameters.length.value).toBe(3)
  await page.getByRole('tab',{name:'Transform',exact:true}).click()
  await page.getByLabel('Translate Y',{exact:true}).fill('2')
  await page.getByRole('button',{name:'Apply transform',exact:true}).click()
  await expect.poll(()=>state.spec.operations.length).toBe(1)
  expect(state.spec.operations[0]).toMatchObject({type:'translate',target:'rack_a',vector:[0,2,0]})
  expect(state.preview.bodies[1].bounds).toEqual({min:[4,0,0],max:[5,1,1]})
  await page.getByTitle('Undo',{exact:true}).click()
  await expect.poll(()=>state.spec.operations.length).toBe(0)
  await page.getByTitle('Redo',{exact:true}).click()
  await expect.poll(()=>state.spec.operations.length).toBe(1)
  await page.getByRole('button',{name:'Saved r000001',exact:true}).click()
  await expect(page.locator('iframe')).toHaveAttribute('src',/revisions%2Fr000001%2Fartifact%2Fmodel.glb/)
  await page.getByRole('button',{name:'Draft',exact:true}).click()
  await expect(page.locator('iframe')).toHaveAttribute('src',/sessions%2Fgs_/)
  await page.getByTestId('geometry-apply-workbench').click()
  await expect.poll(()=>records.filter(item=>item.endpoint.endsWith('/revisions/import')).length).toBe(1)
  const adoption=records.find(item=>item.endpoint.endsWith('/revisions/import'))
  expect(adoption).toMatchObject({expected_revision:'r000001',revision:'r000002',confirm:true})
  expect(adoption.version).toBe(records.find(item=>item.endpoint.endsWith('/commit')).version+1)
  await expect(page.getByTestId('geometry-local-edit-recovery')).toHaveCount(0)
  expect(state.spec.source.parameters.length.value).toBe(3)
  expect(state.spec).not.toHaveProperty('design_variables')
})

test('failed source rebuild retains edits across reload and explicit recovery without changing the model',async({page})=>{
  const {state,records}=await editableSource(page)
  await page.getByRole('tab',{name:'Operations',exact:true}).click()
  await page.getByTestId('geometry-source-editor').locator('summary').click()
  await page.getByLabel('CAD construction source').fill('import os\nresult = {}')
  await page.getByRole('button',{name:'Rebuild source',exact:true}).click()
  await expect(page.getByRole('alert')).toContainText('Only bounded build123d')
  expect(state.version).toBe(1);expect(state.source_text).not.toContain('import os')
  page.once('dialog',dialog=>dialog.accept())
  await page.reload()
  await page.getByRole('button',{name:'Resume',exact:true}).click()
  await expect(page.getByTestId('geometry-local-edit-recovery')).toBeVisible()
  await page.getByRole('button',{name:'Restore local edits',exact:true}).click()
  await page.getByRole('tab',{name:'Operations',exact:true}).click()
  await page.getByTestId('geometry-source-editor').locator('summary').click()
  await expect(page.getByLabel('CAD construction source')).toHaveValue('import os\nresult = {}')
  expect(records.filter(item=>item.endpoint.endsWith('/revisions/import'))).toHaveLength(0)
  await page.getByTestId('geometry-source-editor').getByRole('button',{name:'Reset',exact:true}).click()
  await expect(page.getByLabel('CAD construction source')).toHaveValue(state.source_text)
  const code='result = {"rack_a": Box(params["length"], 2, 1)}'
  await page.getByLabel('CAD construction source').fill(code)
  await page.getByRole('button',{name:'Rebuild source',exact:true}).click()
  await expect.poll(()=>state.source_text).toBe(code)
  await expect(page.getByTestId('geometry-local-edit-recovery')).toHaveCount(0)
})

test('stale retained source edits remain exportable and cannot overwrite a newer session',async({page})=>{
  const {state,records}=await editableSource(page)
  await page.getByLabel('Source parameter length').fill('9')
  await expect.poll(()=>page.evaluate(()=>Object.keys(localStorage).some(key=>key.startsWith('ofw:studio-edits:v1:')))).toBe(true)
  state.version=2
  page.once('dialog',dialog=>dialog.accept())
  await page.reload();await page.getByRole('button',{name:'Resume',exact:true}).click()
  const recovery=page.getByTestId('geometry-local-edit-recovery')
  await expect(recovery.getByRole('button',{name:'Restore local edits',exact:true})).toBeDisabled()
  await expect(page.getByTestId('geometry-apply-workbench')).toBeDisabled()
  const download=page.waitForEvent('download')
  await recovery.getByRole('button',{name:'Export local edits',exact:true}).click()
  const exported=JSON.parse(readFileSync(await (await download).path(),'utf8'))
  expect(exported.parameters.sourceParameters.length.value).toBe(9)
  await recovery.getByRole('button',{name:'Discard local edits',exact:true}).click()
  await expect(page.getByLabel('Source parameter length')).toHaveValue('2')
  expect(records.filter(item=>item.endpoint.endsWith('/settings')||item.endpoint.endsWith('/source'))).toHaveLength(0)
})

test('recovering another tab preserves its copy without repeatedly blocking applied dimensions',async({page})=>{
  const {state}=await editableSource(page)
  await page.getByLabel('Source parameter length').fill('4')
  await expect.poll(()=>page.evaluate(()=>Object.keys(localStorage).some(key=>key.startsWith('ofw:studio-edits:v1:')))).toBe(true)
  await page.evaluate(()=>{
    const key=Object.keys(localStorage).find(key=>key.startsWith('ofw:studio-edits:v1:'))
    const record=JSON.parse(localStorage.getItem(key))
    localStorage.removeItem(key)
    record.tabId='other-tab'
    localStorage.setItem(key.slice(0,key.lastIndexOf(':')+1)+'other-tab',JSON.stringify(record))
  })
  page.once('dialog',dialog=>dialog.accept())
  await page.reload();await page.getByRole('button',{name:'Resume',exact:true}).click()
  await page.getByRole('button',{name:'Restore local edits',exact:true}).click()
  await page.getByRole('button',{name:'Recompute',exact:true}).click()
  await expect.poll(()=>state.spec.source.parameters.length.value).toBe(4)
  await expect(page.getByTestId('geometry-local-edit-recovery')).toHaveCount(0)
  expect(await page.evaluate(()=>Object.keys(localStorage).some(key=>key.endsWith(':other-tab')))).toBe(true)
})

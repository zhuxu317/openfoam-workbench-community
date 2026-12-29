import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdtempSync, mkdirSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const evidence = process.env.PREPFOAM_TREE_EVIDENCE || mkdtempSync(path.join(tmpdir(), 'wb-tree-'))
mkdirSync(evidence, { recursive: true })
let server, url
async function collapseAll(nav) {
  const expand = nav.getByRole('button', { name: 'Expand all', exact: true })
  if (await expand.isVisible()) await expand.click()
  await nav.getByRole('button', { name: 'Collapse all', exact: true }).click()
}
test.beforeAll(async () => {
  server = await createServer({ configFile: false, envFile: false, root,
    cacheDir: path.join(evidence, 'vite'), server: { host: '127.0.0.1', port: 0, watch: null },
    plugins: [vue(), {
      name: 'tree-hierarchy-fixture',
      configureServer(s) { s.middlewares.use('/__tree', (_req, res) => {
        res.setHeader('Content-Type', 'text/html')
        res.end('<div id="app"></div><script type="module" src="/@id/virtual:tree-hierarchy"></script>')
      }) },
      resolveId: id => id === 'virtual:tree-hierarchy' ? '\0virtual:tree-hierarchy' : null,
      load(id) {
        if (id !== '\0virtual:tree-hierarchy') return
        return `import {createApp,h,reactive,ref,toRef,provide} from 'vue'; import Tree from '/src/components/TreeNav.vue'; import '/src/style.css';
          import {createSurfaces,surfaceKey} from '/src/lib/surfaceSelection.js'
          import SelectionEditor from '/src/components/SurfaceSelectionEditor.vue'
          const state=reactive({selected:'mesh_overview', events:[], telemetry:[], navigation:{nodes:[
            {id:'mesh',children:[{id:'mesh-method',label:'Mesh method',status:'missing',refs:[]}]},
            {id:'automation',label:'Automation',refs:[{path:'.prepfoam_sources.json',status:'generated',editable:false}]},
            {id:'scenes',label:'Scenes',refs:[{path:'VTK',status:'generated'}]}
          ]}}); window.treeFixture=state;
          const workflow=reactive({caseName:'Tree_fixture_long_case_identity',geometry:{case_path:'/fixture',domain:[2,1,1],patches:['inlet','walls'],params:{source:'blockmesh'}},
            labels:[{patch:'walls',role:'wall'}],sources:[],solverConfig:{application:'pimpleFoam'},initial:{regions:[],uniform_defaults:[]},
            monitors:{probes:[],patch_monitors:[],cross_sections:[],volume_monitors:[],cloud_monitors:[],iso_surfaces:[]},suppression:{sprinklers:[]}});
          state.workflow=workflow;
          createApp({setup(){
            provide(surfaceKey,createSurfaces({workflow,node:toRef(state,'selected'),scope:ref('fixture'),
              generation:ref(1),revision:ref('abc'),selectNode:id=>state.selected=id,showMesh:()=>{}}))
          },render:()=>h('main',{style:'width:300px;height:100vh'},[h(SelectionEditor),h(Tree,{workflow,selected:state.selected,
            caseNavigation:state.navigation,liveResiduals:state.telemetry,dynamicChildren:{geometry:[],bcs:[],mesh:[],solver:[],ics:[],monitor:[],results:[]},
            onSelect:value=>{state.selected=value;state.events.push(['select',value])},
            onOpenSource:value=>state.events.push(['source',value]),
            onOpenExternalCad:()=>state.events.push(['external-cad']),
            onResultsProperties:value=>state.events.push(['results-properties',value]),
            onAssignGeometryBoundary:value=>state.events.push(['boundary',value])})])}).mount('#app');`
      },
    }],
  })
  await server.listen()
  url = `http://127.0.0.1:${server.httpServer.address().port}/__tree`
})

test('geometry authoring routes blockMeshDict to its dictionary and solid models to External CAD', async ({ page }) => {
  const errors=[];page.on('pageerror',error=>errors.push(error.message))
  await page.goto(url)
  const nav=page.getByRole('navigation',{name:'Simulation tree'})
  await expect(nav).toBeVisible()
  expect(errors).toEqual([])
  await collapseAll(nav)
  await nav.getByRole('button',{name:'Expand all',exact:true}).click()
  const author=nav.getByTestId('geometry-authoring')
  await expect(author).toHaveText('blockMeshDict')
  await author.click()
  await expect.poll(()=>page.evaluate(()=>treeFixture.events.find(e=>e[0]==='source')?.[1]?.initialPath)).toBe('system/blockMeshDict')
  await page.evaluate(()=>{treeFixture.workflow.geometry.params.source='external-cad'})
  await expect(author).toHaveText('External CAD')
  await author.click()
  await expect.poll(()=>page.evaluate(()=>treeFixture.events.at(-1))).toEqual(['external-cad'])
  await expect(nav.getByRole('button',{name:'Open Geometry Studio',exact:true})).toHaveCount(0)
})

test('all sections collapse together and external navigation reveals only the selected branch', async ({ page }) => {
  await page.goto(url)
  const nav = page.getByRole('navigation', { name: 'Simulation tree' })
  const before = await page.evaluate(() => JSON.stringify(treeFixture.workflow))
  await collapseAll(nav)
  await expect(nav.locator('.tree-group-header[aria-expanded="true"]')).toHaveCount(0)
  await expect(nav.getByRole('button', { name: 'Open Geometry Studio', exact: true })).toBeHidden()
  await expect(nav.getByText('.prepfoam_sources.json', { exact: true })).toHaveCount(0)
  await expect(nav.getByRole('button', { name: 'Export', exact: true })).toBeHidden()
  await page.evaluate(() => { treeFixture.selected='geom_params' })
  await expect(nav.getByTestId('geometry-parameters-node')).toBeVisible()
  await expect(nav.locator('.tree-group-header[aria-expanded="true"]')).toHaveCount(1)
  await nav.getByRole('button', { name: 'Expand all', exact: true }).click()
  await expect(nav.getByRole('button', { name: 'Export', exact: true })).toBeVisible()
  await expect(nav.getByText('.prepfoam_sources.json', { exact: true })).toHaveCount(0)
  await collapseAll(nav)
  await nav.getByRole('button', { name: 'Locate selected item' }).click()
  await expect(nav.getByTestId('geometry-parameters-node')).toBeVisible()
  await expect(nav.getByTestId('geometry-parameters-node')).toHaveAttribute('aria-current', 'page')
  await page.evaluate(() => { treeFixture.selected='run_execution' })
  const execution = nav.getByTestId('run-execution-node')
  await expect(execution).toBeVisible()
  expect(await execution.evaluate(el => {
    const nav=el.closest('nav'), a=el.getBoundingClientRect(), b=nav.getBoundingClientRect();
    return a.top >= b.top + nav.querySelector('header').offsetHeight && a.bottom <= b.bottom + 1;
  })).toBe(true)
  expect(await page.evaluate(() => JSON.stringify(treeFixture.workflow))).toBe(before)
  await page.evaluate(() => { treeFixture.telemetry=[{time:0.1,residuals:{Ux:{initial:0.01,final:0.001,iterations:1}}}] })
  const log = nav.getByRole('button', { name: /open Solver › Live log/ })
  await expect(log).toBeVisible()
  await log.click()
  await expect(log).toHaveAttribute('aria-current','page')
  await expect.poll(() => page.evaluate(() => treeFixture.selected)).toBe('solver_log')
})

test('add menus are independent, keyboard accessible and stay within the viewport', async ({ page }) => {
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.setViewportSize({ width: 600, height: 500 })
  await page.goto(url)
  const nav = page.getByRole('navigation', { name: 'Simulation tree' })
  await collapseAll(nav)
  const geometry = nav.getByTestId('studio-add-capability')
  await geometry.press('Enter')
  await expect(page.getByTestId('studio-add-menu')).toBeVisible()
  await expect(page.locator('[data-tree-add-menu]')).toHaveCount(1)
  await expect(page.getByTestId('geometry-add-menu')).toHaveCount(0)
  const menu = page.getByRole('menu', { name: 'Add geometry capability' })
  await expect(menu.getByRole('menuitem').first()).toBeFocused()
  await page.keyboard.press('ArrowDown')
  await expect(menu.getByRole('menuitem').nth(1)).toBeFocused()
  await page.keyboard.press('End')
  await expect(menu.getByRole('menuitem').last()).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(page.locator('[data-tree-add-menu]')).toHaveCount(0)
  await expect(geometry).toBeFocused()
  await geometry.click()
  await geometry.click()
  await expect(page.locator('[data-tree-add-menu]')).toHaveCount(0)
  await nav.getByTestId('geometry-add-capability').click()
  await expect(page.getByTestId('geometry-add-menu')).toBeVisible()
  await nav.getByRole('button', { name: 'Expand all', exact: true }).click()
  await nav.getByTestId('monitor-add-capability').click()
  const monitors = page.getByTestId('monitor-add-menu')
  await expect(monitors).toBeVisible()
  await expect(page.locator('[data-tree-add-menu]')).toHaveCount(1)
  const box = await monitors.boundingBox()
  expect(box.y).toBeGreaterThanOrEqual(8)
  expect(box.y + box.height).toBeLessThanOrEqual(492)
  await page.getByRole('menuitem', { name: 'Add Probes', exact: true }).click()
  await expect(nav.getByTestId('monitor-probes-node')).toBeVisible()
  await expect(nav.getByTestId('monitor-probes-node')).toHaveAttribute('aria-current', 'page')
  await expect(nav.locator('.tree-group-header').filter({ hasText:'Monitor' })).toHaveAttribute('aria-expanded','true')
  await expect(page.locator('[data-tree-add-menu]')).toHaveCount(0)
  expect(errors).toEqual([])
})
test.afterAll(async () => { await server?.close() })

test('internal Workbench records are absent from the simulation tree', async ({ page }) => {
  await page.goto(url)
  const nav = page.getByRole('navigation', { name: 'Simulation tree' })
  await expect(nav.getByRole('button', { name: 'Workbench Records', exact: true })).toHaveCount(0)
  await expect(nav.getByTestId('case-section-automation')).toHaveCount(0)
  await expect(nav.getByTestId('case-section-workbench_records')).toHaveCount(0)
  await expect(nav.getByTestId('case-section-stopping_criteria')).toHaveCount(0)
  await expect(nav.getByText('.prepfoam_sources.json', { exact: true })).toHaveCount(0)
  expect(await page.evaluate(() => treeFixture.navigation.nodes.find(node => node.id === 'automation').refs[0].path))
    .toBe('.prepfoam_sources.json')
  const order = await nav.locator('.tree-section').evaluateAll(elements => elements.map(el => ({
    label: el.querySelector('.tree-group-header')?.getAttribute('aria-label'), y: el.getBoundingClientRect().top,
  })).filter(item => item.label).sort((a, b) => a.y - b.y))
  expect(order.at(-1).label).toBe('Run')
  await page.screenshot({ path: path.join(evidence, 'openfoam-navigation.png') })
})

test('Results context Properties preserves the requested section for pointer and keyboard users', async ({ page }) => {
  await page.goto(url)
  const nav = page.getByRole('navigation', { name: 'Simulation tree' })
  const locations = nav.getByRole('button', { name: 'Sampling Locations', exact: true })
  await locations.click({ button: 'right' })
  const menu = page.getByTestId('settings-target-menu')
  await expect(menu.getByRole('menuitem', { name: 'Properties', exact: true })).toBeFocused()
  await menu.getByRole('menuitem', { name: 'Properties', exact: true }).click()
  await expect(menu).toHaveCount(0)
  expect(await page.evaluate(() => treeFixture.events)).toEqual([['results-properties', 'results_locations']])
  const quantities = nav.getByRole('button', { name: 'Engineering Quantities', exact: true })
  await quantities.focus()
  await quantities.press('Shift+F10')
  await menu.getByRole('menuitem', { name: 'Properties', exact: true }).click()
  expect(await page.evaluate(() => treeFixture.events.at(-1))).toEqual(['results-properties', 'results_quantities'])
})

test('Tree press and overflow respect row targets, motion, cancellation and scene expansion', async ({page})=>{
  await page.route('**/api/results/catalog?**',route=>route.fulfill({json:{sources:[{fields:[{path:'0/U'}]}]}}))
  await page.goto(url)
  const nav = page.getByRole('navigation', { name:'Simulation tree' })
  const loc = nav.getByRole('button',{name:'Sampling Locations',exact:true})
  const menu = page.getByTestId('settings-target-menu')
  await loc.evaluate(el=>el.scrollIntoView({block:'center'}))
  await loc.hover()
  await page.mouse.down()
  await expect(menu).toBeVisible()
  await page.mouse.up()
  await expect(menu).toContainText('Sampling Locations')
  await expect(menu.getByText('Sources',{exact:true})).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(loc).toBeFocused()
  expect(await page.evaluate(()=>treeFixture.events)).toEqual([])
  await loc.locator('..').locator('.tree-row-more').click()
  await expect(menu).toContainText('Sampling Locations')
  await page.keyboard.press('Escape')
  for (const action of ['move','escape','scroll','cancel']) {
    await loc.hover()
    const {x,y,width,height}=await loc.boundingBox()
    await page.mouse.down()
    if(action==='move')await page.mouse.move(x+width/2+10,y+height/2)
    if(action==='escape')await page.keyboard.press('Escape')
    if(action==='scroll')await nav.dispatchEvent('scroll')
    if(action==='cancel')await loc.dispatchEvent('pointercancel')
    await page.waitForTimeout(565)
    await page.mouse.up()
    await expect(menu).toHaveCount(0)
  }
  expect(await page.evaluate(()=>treeFixture.events)).toEqual([])
  await loc.click()
  expect(await page.evaluate(()=>treeFixture.events.at(-1))).toEqual(['select','results_locations'])
  await loc.dblclick()
  expect(await page.evaluate(()=>treeFixture.events.at(-1))).toEqual(['results-properties','results_locations'])
  const scenes=nav.getByTestId('scene-tree-header').locator('button').first()
  await scenes.click({delay:620})
  await expect(page.getByRole('menu',{name:'Scene actions'})).toBeVisible()
  await expect(scenes).toHaveAttribute('aria-expanded','true')
  await page.keyboard.press('Escape')
  await expect(scenes).toBeFocused()
  await nav.getByRole('button',{name:'Export',exact:true}).press('Shift+F10')
  await expect(menu).toContainText('Export')
  await expect(menu).not.toContainText('AI suggestion')
})

test('regional numerics share a compact entry and preserve a related source shortcut', async ({ page }) => {
  await page.goto(url)
  await page.evaluate(() => { treeFixture.navigation.nodes.push({ id: 'numerics', label: 'Numerics', refs: [
    { path: 'system/controlDict', status: 'present' },
    { path: 'system/air/fvSolution', status: 'present', editable: true },
    { path: 'system/metal/fvSolution', status: 'missing', editable: false },
  ] }) })
  const nav = page.getByRole('navigation', { name: 'Simulation tree' })
  await expect(nav.getByRole('button', { name: 'fvSolution', exact: true })).toHaveCount(0)
  await expect(nav.getByRole('button', { name: 'metal / fvSolution', exact: true })).toHaveCount(0)
  const entry = nav.getByRole('button', { name: 'Configure numerics', exact: true })
  await entry.click()
  expect(await page.evaluate(() => treeFixture.selected)).toBe('numerics')
  await entry.dblclick()
  const source = await page.evaluate(() => treeFixture.events.find(e => e[0] === 'source')?.[1])
  expect(source.initialPath).toBe('system/controlDict')
  expect(source.fileRefs).toContainEqual(expect.objectContaining({ path: 'system/air/fvSolution', status: 'present' }))
})

test('compact hierarchy preserves identity, collapse, selection, source location and boundary actions', async ({ page }) => {
  const errors = [], requests = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/**', route => { requests.push(route.request().url()); return route.abort() })
  await page.goto(url)
  const nav = page.getByRole('navigation', { name: 'Simulation tree' })
  await expect(nav).toBeVisible()
  await expect(nav.locator('[aria-current="page"]')).toHaveCount(1)
  await expect(nav.getByText('Simulation Tree', { exact: true })).toHaveCount(0)
  await expect(nav.getByText('Tree_fixture_long_case_identity', { exact: true })).toHaveCount(0)
  const boundaryHeader = nav.locator('.tree-group-header').filter({ hasText: 'Boundary Conditions' })
  await expect(boundaryHeader).toHaveAttribute('aria-expanded', 'true')
  await collapseAll(nav)
  await expect(boundaryHeader).toHaveAttribute('aria-expanded', 'false')
  await expect(nav.getByTestId('mesh-boundary-node').first()).toBeHidden()
  await nav.getByRole('button', { name: 'Expand all', exact: true }).click()
  await expect(boundaryHeader).toHaveAttribute('aria-expanded', 'true')
  const inlet = nav.getByTestId('mesh-boundary-node').filter({ hasText: 'inlet' })
  await expect(inlet).toHaveText(/inlet\s*Unclassified/)
  await expect(inlet.locator('[data-tree-status]')).toHaveCount(0)
  await expect(inlet).toHaveAttribute('title', /Semantic role: not classified/)
  const walls = nav.getByTestId('mesh-boundary-node').filter({ hasText: 'walls' })
  await expect(walls).toHaveText(/walls\s*Wall/)
  await expect(nav.getByTestId('mesh-boundary-node').first()).toHaveAttribute('data-patch-name', 'walls')
  await expect(walls.locator('.tree-attention-dot')).toHaveCount(0)
  await expect(walls).toHaveAttribute('title', /Semantic role: wall/)
  await expect(nav.locator('.tree-section .ml-auto')).toHaveCount(0)
  await expect(nav.locator('.tree-group-header').filter({ hasText: 'Mesh' }).locator('[data-tree-status]')).toHaveCount(1)
  await inlet.click()
  await expect.poll(() => page.evaluate(() => treeFixture.selected)).toBe('bc_inlet')
  await expect(inlet).toHaveCSS('background-color','rgb(228, 241, 255)')
  await expect(inlet).toHaveCSS('color','rgb(24, 78, 181)')
  await expect(boundaryHeader).toHaveCSS('color','rgb(24, 78, 181)')
  await expect(boundaryHeader).toHaveCSS('font-weight','650')
  await inlet.dblclick()
  await expect.poll(() => page.evaluate(() => treeFixture.events.filter(e => e[0] === 'source').at(-1)?.[1]))
    .toEqual({ context: 'bc:inlet', title: 'Boundary patch › inlet', initialPath: '0/T', focusText: 'inlet' })
  await inlet.click({ button: 'right' })
  await page.getByRole('button', { name: 'Wall', exact: true }).click()
  await expect.poll(() => page.evaluate(() => treeFixture.events.filter(e => e[0] === 'boundary').at(-1)?.[1]))
    .toEqual({ faceId: 'inlet', role: 'wall' })
  await expect(nav).toHaveCSS('background-color','rgb(255, 255, 255)')
  await expect(nav.locator('.tree-section').filter({has:page.locator('[aria-current=page]')})).toHaveCSS('background-color','rgb(255, 255, 255)')
  await expect(nav.getByRole('button',{name:'Mesh',exact:true})).toHaveCSS('font-weight','500')
  expect(await nav.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
  expect((await nav.locator('header').boundingBox()).height).toBeLessThanOrEqual(36)
  await page.screenshot({ path: path.join(evidence, 'tree-hierarchy.png') })
  expect(errors).toEqual([])
  expect(requests).toEqual([])
  console.log('Tree hierarchy evidence:', evidence)
})

test('boundary tree reads missing pressure evidence only for an identifiable outlet', async ({ page }) => {
  const requests = []
  await page.route('**/api/solver/source/fields', route => {
    requests.push(route.request().postDataJSON())
    return route.fulfill({ json: { patch: 'DT_OUTLET', fields: [{ field: 'p', patch_type: 'fixedValue' }] } })
  })
  await page.goto(url)
  await page.evaluate(() => {
    const workflow = treeFixture.workflow
    workflow.geometry.patches = ['walls', 'DT_OUTLET', 'SC_Inlet', 'spare']
    workflow.caseStatus = {
      mesh_boundary_patches: workflow.geometry.patches.map(name => ({ name, mesh_patch_type: name === 'walls' ? 'wall' : 'patch' })),
      native_boundary_conditions: {
        SC_Inlet: { U: { type: 'flowRateInletVelocity' } },
        DT_OUTLET: { U: { type: 'pressureInletOutletVelocity' } },
        spare: { U: { type: 'pressureInletOutletVelocity' } },
      },
    }
  })
  const rows = page.getByTestId('mesh-boundary-node')
  await expect(rows).toHaveText([/SC_Inlet\s*Inlet/, /DT_OUTLET\s*Outlet/, /walls\s*Wall/, /spare\s*Unclassified/])
  expect(requests).toEqual([{ case_path: '/fixture', context: 'bc:DT_OUTLET' }])
})

test('focused tree keeps same-name regional members distinct across collapse, menus and edits', async ({page}) => {
  let saved = {revision:'abc',document_revision:'v1',groups:[]}
  await page.route('**/api/case/study/surface-selections*',route=>{
    if(route.request().method()==='PUT') saved={...saved,document_revision:'v2',groups:route.request().postDataJSON().groups}
    return route.fulfill({json:saved})
  })
  await page.goto(url)
  const nav=page.locator('.tree-nav')
  await expect(nav).toBeVisible()
  await page.evaluate(()=>{
    document.querySelector('main').style.width='204px'
    const regions=['air','aluminium']
    treeFixture.workflow.caseStatus={boundary_review:{regions,patches:regions.flatMap(region=>
      ['walls',region==='air'?'inlet':'insulated_base'].map(name=>({region,name,id:region+'/'+name,issues:[]})))}}
  })
  const list=nav.locator('[data-surfaces=tree]')
  const air=list.locator('[data-region=air][data-patch-name=walls]')
  const metal=list.locator('[data-region=aluminium][data-patch-name=walls]')
  const header=nav.getByRole('button',{name:'Boundary Conditions',exact:true})
  const selected=list.locator('[aria-pressed=true][data-region]')
  await air.click()
  await list.getByRole('button',{name:'Multi'}).click()
  await metal.click()
  await expect(selected).toHaveCount(2)
  await expect(list.locator('.region-line.path')).toHaveCount(2)
  await expect(header).toHaveCSS('color','rgb(24, 78, 181)')
  await expect(list.locator('.surface-row.chosen').first()).toHaveCSS('background-color','rgb(228, 241, 255)')
  await list.locator('[aria-expanded][title=aluminium]').click()
  await expect(metal).toHaveCount(0)
  await nav.getByRole('button',{name:'Locate selected item'}).click()
  await expect(metal).toHaveAttribute('aria-current','page')
  await expect(selected).toHaveCount(2)
  await metal.press('Shift+F10')
  await page.getByRole('button',{name:'New group',exact:true}).click()
  const editor=page.locator('[data-surface-editor]')
  await editor.getByRole('textbox').fill('Both walls')
  await editor.getByRole('textbox').press('Enter')
  await expect(list.getByText('Both walls')).toBeVisible()
  expect(saved.groups[0].member_ids).toEqual(['air/walls','aluminium/walls'])
  await list.locator('[data-patch-name=inlet]').click()
  await list.getByRole('button',{name:'Edit Both walls'}).click()
  await page.getByRole('button',{name:'Rename or edit members'}).click()
  await expect(editor.getByRole('checkbox',{checked:true})).toHaveCount(2)
  await expect(editor.getByRole('checkbox',{name:'air/inlet'})).not.toBeChecked()
  await editor.getByRole('button',{name:'Cancel'}).click()
  await nav.locator('[data-tree-section=mesh] button').first().click()
  await expect(list.locator('.surface-row.chosen')).toHaveCount(0)
  await expect(header).toHaveCSS('font-weight','500')
  expect(await nav.evaluate(n=>n.scrollWidth<=n.clientWidth)).toBe(true)
})

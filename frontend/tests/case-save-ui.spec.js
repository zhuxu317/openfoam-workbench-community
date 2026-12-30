import { test, expect, chromium } from '@playwright/test'
import { spawn } from 'node:child_process'
import { suggestionReferenceToken } from '../src/lib/suggestionAnnotation.js'
import { createServer } from 'vite'
import { mkdirSync, mkdtempSync, rmSync, symlinkSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { boxConfiguration, starterBoxForm } from '../src/utils/nativeBoxSetup.js'
import { emptyPlan } from '../src/lib/simulationPlan.js'
import { defaultProjectDeployment } from '../src/lib/projectDeployment.js'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const release = JSON.parse(readFileSync(path.join(root, '../release.json'), 'utf8'))
const evidence = process.env.PREPFOAM_CASE_SAVE_EVIDENCE || path.join(tmpdir(), 'ofw-case-save-evidence')
mkdirSync(evidence, { recursive: true })
const viteCache = mkdtempSync(path.join(tmpdir(), 'ofw-vite-case-save-'))
// Vite polyfill chunks resolve bare imports from the cache; reuse existing dependencies.
symlinkSync(path.join(root, 'node_modules'), path.join(viteCache, 'node_modules'), 'dir')
const casePath = '/tmp/ofw-isolated-save-test/Case_A'
const caseName = 'Ren2017_2x6x3_FMFire_20260926_long_name_review'
const initialRevision = 'a'.repeat(64)
const nextRevision = 'b'.repeat(64)
const preset = { key: 'fm-firefoam-v2306', application: 'fireFoam', openfoam_version: 'v2306',
  transient: true, description: 'FM FireFOAM v2306', atomic_bundles: ['fm-charring-rack'], available: true }
const flowPreset = { key: 'pimpleFoam-v2206', application: 'pimpleFoam', openfoam_version: 'v2206', transient: true, description: 'pimpleFoam v2206', atomic_bundles: [], available: true }
const stepExample = JSON.parse(readFileSync(path.join(root, '../harness/common/backward_step_example.json'), 'utf8'))
const stepPreset = { key: 'simpleFoam-v2206', application: 'simpleFoam', openfoam_version: 'v2206', transient: false, description: 'SST step', atomic_bundles: [], available: true }
const thermalPreset = { key: 'buoyantPimpleFoam-v2206', application: 'buoyantPimpleFoam', openfoam_version: 'v2206', transient: true, description: 'buoyantPimpleFoam v2206', atomic_bundles: [], available: true }
let server, url

const sceneVtp=`<?xml version="1.0"?><VTKFile type="PolyData" version="0.1" byte_order="LittleEndian"><PolyData><Piece NumberOfPoints="3" NumberOfPolys="1"><PointData><DataArray type="Float32" Name="T" format="ascii">300 350 400</DataArray><DataArray type="Float32" Name="p" format="ascii">0 1 2</DataArray></PointData><Points><DataArray type="Float32" NumberOfComponents="3" format="ascii">0 0 0 1 0 0 0 1 0</DataArray></Points><Polys><DataArray type="Int32" Name="connectivity" format="ascii">0 1 2</DataArray><DataArray type="Int32" Name="offsets" format="ascii">3</DataArray></Polys></Piece></PolyData></VTKFile>`
const sceneCamera={position:[3,4,5],focalPoint:[.5,.5,0],viewUp:[0,0,1],parallelProjection:true,parallelScale:2,viewAngle:30}

async function expandGuidedAdvanced(page, label, heading) {
  const entry = page.getByRole('button', { name: label, exact: true })
  if (await entry.isVisible()) await entry.click()
  else await page.getByRole('navigation', { name: 'Simulation tree' }).getByRole('button', { name: heading, exact: true }).click()
  const advanced = page.getByTestId('guided-advanced')
  if ((await advanced.getAttribute('open')) === null) await advanced.locator(':scope > summary').click()
  return advanced
}

const openNumerics = page => expandGuidedAdvanced(page, 'Configure numerics', 'Numerics')

async function openNumericsFile(page, name) {
  await (await openNumerics(page)).getByRole('button', { name, exact: true }).click()
}

async function openInitialAdvanced(page) {
  await expandGuidedAdvanced(page, 'Configure initial conditions', 'Initial Conditions')
}

async function selectLanguage(page, locale) {
  const select = page.getByTestId('language-selector')
  if (!await select.isVisible()) await page.locator('.view-menu summary').click()
  await select.selectOption(locale)
}

test('UI language switching retains navigation and an unsaved scientific draft without writing inputs', async ({ page }) => {
  const scenario=genericThermalFixture();await install(page,scenario);await openRunControls(page)
  const language=page.getByTestId('language-selector')
  await expect(language).toHaveValue('en')
  const panel=page.getByTestId('run-execution-panel')
  await panel.getByRole('tab',{name:'Resources',exact:true}).click()
  await panel.getByTestId('run-cpu-processes').fill('3')
  const revision=scenario.state.revision,before=scenario.calls.length
  const selection=await page.locator('nav[aria-label="Simulation tree"] [aria-current="page"]').first().getAttribute('class')
  await page.screenshot({path:path.join(evidence,'i18n-en-draft.png')})
  await selectLanguage(page, 'zh-CN')
  await expect(page.getByRole('button',{name:'项目示意图',exact:true})).toBeVisible()
  await expect(page.locator('.save-status')).toHaveText('未保存更改')
  await expect(panel.getByTestId('run-cpu-processes')).toHaveValue('3')
  expect(await page.locator('nav[aria-label="仿真树"] [aria-current="page"]').first().getAttribute('class')).toBe(selection)
  await page.screenshot({path:path.join(evidence,'i18n-zh-draft.png')})
  await selectLanguage(page, 'en')
  await expect(panel.getByTestId('run-cpu-processes')).toHaveValue('3')
  expect(scenario.state.revision).toBe(revision)
  expect(scenario.calls.slice(before).filter(c=>c.method!=='GET' && c.pathname!=='/api/codex-bridge/ui/poll')).toEqual([])
  await selectLanguage(page, 'zh-CN');await visitWorkbench(page)
  await expect(page.getByTestId('language-selector')).toHaveValue('zh-CN')
  await expect(page.locator('html')).toHaveAttribute('lang','zh-CN')
  expectCleanFixture(scenario)
})

test('Chinese core controls fit a narrow window and preserve raw solver identifiers',async({page})=>{
  const scenario=nativeStartupFixture();await install(page,scenario);await openRunControls(page)
  await selectLanguage(page, 'zh-CN')
  await page.getByTestId('native-startup-panel').getByRole('button',{name:'启动限制帮助',exact:true}).click()
  await expect(page.getByRole('dialog',{name:'启动限制',exact:true})).toContainText('原生启动')
  await page.keyboard.press('Escape')
  await expect(page.getByRole('button',{name:'运行',exact:true})).toBeVisible()
  await page.setViewportSize({width:900,height:760})
  const properties=page.getByRole('region',{name:'属性',exact:true})
  expect(await properties.evaluate(el=>el.scrollWidth<=el.clientWidth+1)).toBe(true)
  await page.screenshot({path:path.join(evidence,'i18n-zh-narrow.png')})
  expect(scenario.state.workflow.solverConfig.application).toBe('interFoam')
  expectCleanFixture(scenario)
})

test('a missing UI message falls back to English in the real Save control and is counted',async({page})=>{
  const scenario=fixture();await install(page,scenario)
  await page.evaluate(async()=>{
    const module=await import('/src/i18n/index.js')
    const messages=module.i18n.global.getLocaleMessage('zh-CN')
    const common={...messages.common};delete common.save
    module.i18n.global.setLocaleMessage('zh-CN',{...messages,common})
    module.setLanguage('zh-CN')
  })
  await expect(page.locator('.save-button')).toHaveAccessibleName('Save')
  await expect(page.getByRole('button',{name:'项目示意图',exact:true})).toBeVisible()
  expect(await page.evaluate(async()=>{const m=await import('/src/i18n/index.js');return m.missingTranslations().some(r=>r.locale==='zh-CN' && r.key==='common.save')})).toBe(true)
  expectCleanFixture(scenario)
})

test('Chinese Project Systems and Load Case preserve custom names and native identities',async({page})=>{
  const scenario=removableSystemScenario();await install(page,scenario)
  await selectLanguage(page, 'zh-CN')
  await page.getByRole('button',{name:'项目示意图',exact:true}).click()
  await expect(page.getByTestId('language-selector')).toHaveCount(1)
  await selectLanguage(page, 'en')
  await expect(page.getByRole('button',{name:'Load Case',exact:true})).toBeVisible()
  await selectLanguage(page, 'zh-CN')
  await expect(page.locator('[data-system="geometry"] h2')).toHaveText('几何')
  await expect(page.locator('[data-system="report"] h2')).toHaveText('报告')
  await expect(page.locator('[data-system="cad_a"] h2')).toHaveText('CAD A')
  await page.screenshot({path:path.join(evidence,'i18n-zh-project.png')})
  await page.getByRole('button',{name:'加载算例',exact:true}).first().click()
  await expect(page.getByTestId('load-case-title')).toHaveText('加载算例')
  await expect(page.getByLabel('搜索算例')).toBeVisible()
  await page.screenshot({path:path.join(evidence,'i18n-zh-load-case.png')})
  expect(scenario.state.revision).toBe(initialRevision)
  expectCleanFixture(scenario)
})
test('Two-layer draft shows planned regional boundaries without requesting a missing mesh or native fields', async ({ page }) => {
  const scenario = fixture()
  const { workflow } = scenario.state
  const config = JSON.parse(readFileSync(path.join(root, '../examples/tutorial-projects/cht-two-layer-tutorial/case/.prepfoam_configuration.json')))
  workflow.configurationDraft = scenario.state.configuration.configuration = config
  workflow.geometry.params = { source: 'cht-two-layer', topology: 'cht-two-layer-v1', mesh_pending: true }
  const groups = { air: ['cold', 'sides', 'air_to_plate'], plate: ['hot', 'sides', 'plate_to_air'] }
  const patches = Object.entries(groups).flatMap(([region, names]) => names.map(name => ({
    id: region + '/' + name, region, name, planned: true, generated: false, issues: [], provenance: 'cht-two-layer-v1',
    parameters: name === 'hot' ? { hot_temperature: { value: 350, unit: 'K' } } : {},
  })))
  workflow.caseStatus = scenario.state.case_status = { has_mesh: false, boundary_review: {
    regions: Object.keys(groups), planned: true, patches, estimated_cells: 320, blocks: [{}, {}], issues: [],
  } }
  await install(page, scenario)
  await expect(page.getByTestId('geometry-pending-state')).toBeVisible()
  await expect(page.getByTestId('reviewed-boundary')).toHaveCount(6)
  await page.locator('[data-testid="reviewed-boundary"][data-region="plate"][data-patch-name="hot"]').click()
  const review = page.getByTestId('native-boundary-review')
  await expect(review).toContainText('Planned · not written')
  await expect(review).toContainText('350 K')
  await expect(page.getByTestId('native-patch-fields')).toHaveCount(0)
  expect(scenario.calls.filter(c => ['/api/geometry/mesh-data','/api/solver/source/fields'].includes(c.pathname))).toEqual([])
  expectCleanFixture(scenario)
})

test('Ventola keeps regional walls distinct and shares one guarded mesh preview across entry points', async ({ page }) => {
  const scenario = fixture()
  scenario.navigation = { registryVersion: 2, nodes: [{ id: 'mesh', children: [{ id: 'mesh_controls', label: 'Mesh controls', semanticKey: 'mesh-controls', refs: [] }] }] }
  const { workflow } = scenario.state
  const config = JSON.parse(readFileSync(path.join(root, '../examples/tutorial-projects/electronics-cooling-ventola/case/.prepfoam_configuration.json')))
  workflow.configurationDraft = scenario.state.configuration.configuration = config
  workflow.geometry.params.mesh_pending = true
  workflow.geometry.params.modules = [{
    name: 'HeatSink', role: 'Solid', bbox_min: [0,0,0], bbox_max: [1,1,1],
    primitives: [{ kind: 'cube', size: [1,1,1], matrix: [1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1] }],
  }]
  const groups = { air: ['inlet', 'outlet', 'walls', 'air_to_aluminium'], aluminium: ['walls', 'heat_source', 'insulated_base', 'aluminium_to_air'] }
  const patches = Object.entries(groups).flatMap(([region, names]) => names.map(name => ({
    id: region + '/' + name, region, name, generated: false, source_face_count: 1,
    issues: [], missing_fields: [], provenance: 'system/blockMeshDict',
  })))
  workflow.caseStatus = scenario.state.case_status = { has_mesh: false, boundary_review: {
    blocks: [{region:'air', min:[0,0,1], max:[1,1,2]}, {region:'aluminium', min:[0,0,0], max:[1,1,1]}],
    block_sides: { 'air/walls': [[0,1,0]], 'aluminium/walls': [[1,1,0]] },
    regions: Object.keys(groups), adapter: 'ventola-v1', patches, estimated_cells: 1440814, issues: [],
  } }
  let denied = true
  const starts = []
  await page.route('**/api/case/study/ventola/**', route => {
    const req = route.request()
    if (req.method() === 'POST') starts.push(req.postDataJSON())
    if (req.url().includes('status')) return route.fulfill({ json: { status: 'not_run' } })
    return route.fulfill({ json: { revision: initialRevision, preview_hash: 'c'.repeat(64), can_queue: !denied,
      reason: denied ? 'host_review_required' : null, commands: [['blockMesh'], ['splitMeshRegions'], ['checkMesh'], ['foamToVTK']] } })
  })
  await page.route('**/api/solver/source/fields', route => {
    const { region, context } = route.request().postDataJSON()
    const field = region === 'air' ? 'U' : 'T'
    return route.fulfill({ json: { region, context, patch: 'walls', input_revision: initialRevision, regions: Object.keys(groups),
      fields: [{ field, relative_path: '0/' + region + '/' + field, patch_type: region === 'air' ? 'noSlip' : 'zeroGradient', status: 'present' }] } })
  })
  await install(page, scenario)
  const tree = page.getByTestId('reviewed-boundary')
  await expect(tree).toHaveCount(8)
  for (const [region, condition] of [['air', 'noSlip'], ['aluminium', 'zeroGradient']]) {
    await page.locator(`[data-testid="reviewed-boundary"][data-region="${region}"][data-patch-name="walls"]`).click()
    await expect(page.getByTestId('native-boundary-review')).toContainText('Declared · unverified')
    await expect(page.getByTestId('geometry-three-canvas')).toHaveAttribute('data-rendered-boundary-patch', region + '/walls')
    await expect(page.getByTestId('boundary-surface-source')).toContainText('Planned surface')
    await expect(page.getByTestId('native-patch-fields')).toContainText(condition)
  }
  await page.getByRole('button', { name: 'Mesh controls', exact: true }).first().click()
  const panel = page.getByTestId('ventola-mesh')
  await expect(panel).toContainText('A Linux operator')
  await expect(page.getByTestId('mesh-header-generate')).toBeDisabled()
  await expect(panel.getByRole('button', { name: 'Generate mesh' })).toBeDisabled()
  await expect(page.getByTestId('no-mesh-state').getByRole('button', { name: 'Generate mesh' })).toBeDisabled()
  denied = false
  await panel.getByRole('button', { name: 'Refresh' }).click()
  await page.getByTestId('mesh-header-generate').click()
  await expect(panel.getByText('splitMeshRegions')).toBeVisible()
  await panel.getByRole('button', { name: 'Cancel' }).click()
  await expect(panel.getByRole('button', { name: 'Confirm generation' })).toHaveCount(0)
  await selectLanguage(page, 'zh-CN')
  await expect(panel).toContainText('分区网格')
  expect(starts).toEqual([])
  expect(scenario.calls.filter(c => c.pathname === '/api/openscad/mesh/start')).toEqual([])
  expectCleanFixture(scenario)
})

test('Channel verification gates explicit confirmation and recovers a disconnected task without resubmitting', async ({ page }) => {
  const scenario = flowFixture()
  scenario.state.case_status = { channel_verification: true }
  scenario.hostDenied = true
  scenario.channelTask = { status: 'not_run' }
  scenario.channelStarts = []
  await install(page, scenario)
  await openRunControls(page)
  const panel = page.getByTestId('channel-verification')
  await expect(panel).toContainText('approve this channel copy')
  await expect(page.getByTestId('run-execution-start')).toHaveCount(0)
  await expect(panel.getByTestId('channel-start')).toHaveCount(0)
  scenario.hostDenied = false
  await panel.getByRole('button', { name: 'Refresh task' }).click()
  await expect(panel).toContainText('576 cells')
  expect(scenario.channelStarts).toHaveLength(0)
  await panel.getByRole('button', { name: 'Confirm & run channel' }).click()
  await expect(panel).toContainText('Refresh the task before retrying')
  await panel.getByRole('button', { name: 'Refresh task' }).click()
  await expect(panel).toContainText('channel-test')
  await expect(panel.getByTestId('channel-start')).toHaveCount(0)
  scenario.channelTask = { ...scenario.channelTask, status: 'done', blocking: false, result: { mesh: { cells: 576 }, last_native_coordinate: '0.04' } }
  await expect(panel).toContainText('Done')
  expect(scenario.channelStarts).toHaveLength(1)
  expect(scenario.channelStarts[0]).toMatchObject({ confirm: true, preview: false, expected_revision: initialRevision,
    action: { kind: 'channel_verification', command: { mode: 'start', preview_hash: 'c'.repeat(64) } } })
  expectCleanFixture(scenario)
})

function nativeStartupFixture() {
  const scenario = fixture()
  scenario.state.workflow.configurationDraft = null
  scenario.state.configuration = { schema_version: 1, configuration: null, stage: 'not_managed', preparation: { status: 'not_managed' } }
  scenario.state.workflow.solverConfig = { application: 'interFoam', transient: true }
  scenario.state.case_status = { has_mesh: true, native_startup_eligible: true }
  scenario.nativeStarts = []; scenario.workflowCheckpoints = []; scenario.nativeTask = { status: 'not_run' }
  scenario.nativeAdmission = { state: 'available', can_queue: true, reason: 'reviewed_managed_native_runtime', profile: { ranks: 1, memory_min_mib: 512, memory_max_mib: 2560 } }
  scenario.nativePlan = { preview_hash: 'f'.repeat(64), input_revision: initialRevision,
    limits: { run_bytes: 512000000 },
    preflight: { ready: true, application: 'interFoam', runtime: { version: 'v2306' },
      axis: { kind: 'pseudo', label: 'Pseudo-time iteration' }, snapshot_bytes: 10000, dependencies: [], findings: [] }, mesh: { failed_checks: 4 } }
  return scenario
}
test('native startup previews exact limits retains one task across reload and exposes stop without legacy solver writes', async ({ page }) => {
  const scenario = nativeStartupFixture(); await install(page, scenario); await openRunControls(page)
  let panel = page.getByTestId('native-startup-panel')
  await expect(panel.getByRole('button', { name: 'Start bounded run', exact: true })).toBeDisabled()
  await panel.getByLabel('Steps / iterations', { exact: true }).fill('3')
  await panel.getByLabel('Memory limit', { exact: true }).fill('2048')
  await expect(panel.getByRole('button', { name: 'Preview startup', exact: true })).toBeEnabled({ timeout: 5000 })
  await panel.getByRole('button', { name: 'Preview startup', exact: true }).click()
  await expect(panel).toContainText('Pseudo-time iteration')
  await expect(panel.getByLabel('Time step', { exact: true })).toHaveCount(0)
  await panel.getByRole('button', { name: 'Start bounded run', exact: true }).click()
  await expect(panel.getByRole('button', { name: 'Stop', exact: true })).toBeVisible()
  await expect.poll(() => page.locator('.save-status:visible').allTextContents()).not.toContain('Unsaved changes')
  expect(scenario.nativeStarts).toHaveLength(1)
  expect(scenario.nativeStarts[0].action.command).toMatchObject({ steps: 3, preview_hash: 'f'.repeat(64), mode: 'start' })
  await visitWorkbench(page); await loadNamedCase(page); await openRunControls(page)
  await expect.poll(() => scenario.workflowCheckpoints.length).toBe(1)
  panel = page.getByTestId('native-startup-panel')
  await expect(panel.getByLabel('Steps / iterations', { exact: true })).toHaveValue('3')
  await expect(panel.getByRole('button', { name: 'Stop', exact: true })).toBeVisible()
  await panel.getByRole('button', { name: 'Stop', exact: true }).click()
  await expect(panel).toContainText('Cancelled by user')
  expect(scenario.nativeStarts).toHaveLength(1)
  expect(scenario.calls.filter(c => ['/api/solver/run', '/api/solver/prepare'].includes(c.pathname))).toEqual([])
  await page.screenshot({ path: path.join(evidence, 'native-startup-stop.png') })
  await page.getByRole('button', { name: 'Project Schematic', exact: true }).click()
  await expect(page.locator('[data-system="foam-generic"] [data-stage="Solution"]')).toHaveAttribute('data-state', 'review')
  expectCleanFixture(scenario)
})
test('native startup invalidates changed previews and recovers a lost launch response without resubmitting', async ({ page }) => {
  const scenario = nativeStartupFixture(); scenario.nativeLoseResponse = true
  await install(page, scenario); await openRunControls(page)
  const panel = page.getByTestId('native-startup-panel')
  await panel.getByLabel('Memory limit', { exact: true }).fill('2048')
  await panel.getByRole('button', { name: 'Preview startup', exact: true }).click()
  await expect(panel.getByRole('button', { name: 'Start bounded run', exact: true })).toBeEnabled()
  await panel.getByLabel('Steps / iterations', { exact: true }).fill('2')
  await expect(panel.getByRole('button', { name: 'Start bounded run', exact: true })).toBeDisabled()
  await panel.getByRole('button', { name: 'Preview startup', exact: true }).click()
  await panel.getByRole('button', { name: 'Start bounded run', exact: true }).click()
  await expect(panel).toContainText('Use Refresh task to recover')
  await expect(panel.getByRole('button', { name: 'Start bounded run', exact: true })).toBeDisabled()
  await panel.getByRole('button', { name: 'Refresh task', exact: true }).click()
  await expect(panel.getByRole('button', { name: 'Stop', exact: true })).toBeVisible()
  expect(scenario.nativeStarts).toHaveLength(1)
  expectCleanFixture(scenario)
})
test('native managed admission rejects 4096 then queues explicit 2048 and keeps unknown held busy', async ({ page }) => {
  const scenario = nativeStartupFixture(); scenario.nativePhase = 'queued'
  await install(page, scenario); await openRunControls(page)
  const panel = page.getByTestId('native-startup-panel')
  await expect(panel.getByLabel('Memory limit', { exact: true })).toHaveValue('4096')
  await panel.getByRole('button', { name: 'Preview startup', exact: true }).click()
  await expect(panel.getByTestId('native-admission')).toContainText('512–2560 MiB')
  await expect(panel.getByRole('button', { name: 'Start bounded run', exact: true })).toBeDisabled()
  expect(scenario.nativeStarts).toHaveLength(0)
  await panel.getByLabel('Memory limit', { exact: true }).fill('2048')
  await panel.getByRole('button', { name: 'Preview startup', exact: true }).click()
  await expect(panel.getByRole('button', { name: 'Start bounded run', exact: true })).toBeEnabled()
  await panel.getByRole('button', { name: 'Start bounded run', exact: true }).click()
  await expect(panel).toContainText('Queued')
  expect(scenario.nativeStarts[0].action.command.memory_mb).toBe(2048)
  await expect(panel.getByLabel('Memory limit', { exact: true })).toBeDisabled()
  scenario.nativeTask = { ...scenario.nativeTask, status: 'observation_unknown', blocking: true,
    admission: { state: 'observation_unknown', reason: 'Outside owner is unavailable', rank_reservation: { state: 'held', slots: 1 } } }
  await panel.getByRole('button', { name: 'Refresh task', exact: true }).click()
  await expect(panel).toContainText('Case remains blocked')
  await expect(panel.getByRole('button', { name: 'Preview startup', exact: true })).toBeDisabled()
  await expect(panel.getByRole('button', { name: 'Start bounded run', exact: true })).toBeDisabled()
  await panel.getByRole('button', { name: 'Stop', exact: true }).click()
  await expect(panel).toContainText('Cancelled by user')
  expect(scenario.nativeStarts).toHaveLength(1)
  expect(scenario.calls.filter(c => ['/api/solver/run', '/api/solver/prepare'].includes(c.pathname))).toEqual([])
  expectCleanFixture(scenario)
})


function removableSystemScenario(){
  const scenario=fixture();scenario.systems={document:{schema_version:1,hidden_systems:[],plugins:[{manifest:{id:'qa.cad',name:'CAD type',version:'1.0.0',category:'geometry',icon:'geometry',ports:[{id:'source',label:'Source',direction:'in',data_type:'geometry'},{id:'result',label:'Result',direction:'out',data_type:'geometry'}],parameters:[]}}],instances:[{id:'cad_a',type_id:'qa.cad',title:'CAD A',archived:false,values:{},design_variables:[]}],links:[{source:'cad_a:result',target:'foam-generic-geometry-in'}],positions:{cad_a:[16,70]},artifacts:[{id:'export_a',instance_id:'cad_a',filename:'retained.step'}]},revision:'d'.repeat(64),input_revision:initialRevision,artifact_states:{export_a:'recorded'}};return scenario
}
test('Project deletes custom and builtin Systems at narrow width with undo and saved restore',async({page})=>{
  await page.setViewportSize({width:1000,height:900})
  const scenario=removableSystemScenario();await install(page,scenario)
  await page.getByRole('button',{name:'Project Schematic',exact:true}).click()
  const card=page.locator('[data-system="cad_a"]')
  await expect(card.getByRole('button',{name:'Delete CAD A',exact:true})).toBeEnabled()
  await card.getByRole('button',{name:'Delete CAD A',exact:true}).click()
  await expect(card).toHaveCount(0);expect(scenario.systems.document.instances[0].archived).toBe(true);expect(scenario.systems.document.artifacts[0].filename).toBe('retained.step')
  await page.getByRole('button',{name:'Undo delete',exact:true}).click();await expect(card).toBeVisible()
  expect(scenario.systems.document.links).toHaveLength(1)
  await card.click({button:'right'});await page.getByRole('menuitem',{name:'Delete System',exact:true}).click();await expect(card).toHaveCount(0)
  await visitWorkbench(page);await loadNamedCase(page);await page.getByRole('button',{name:'Project Schematic',exact:true}).click()
  await expect(card).toHaveCount(0)
  await page.getByTestId('removed-systems').locator('summary').click();await page.getByRole('button',{name:'Restore CAD A',exact:true}).click();await expect(card).toBeVisible()
  await card.press('Delete');await expect(card).toHaveCount(0)
  await page.getByRole('button',{name:'Undo delete',exact:true}).click();await expect(card).toBeVisible()
  await page.getByRole('button',{name:'Delete Geometry',exact:true}).click();await expect(page.locator('[data-system="geometry"]')).toHaveCount(0)
  await visitWorkbench(page);await loadNamedCase(page);await page.getByRole('button',{name:'Project Schematic',exact:true}).click();await expect(page.locator('[data-system="geometry"]')).toHaveCount(0)
  await page.getByTestId('removed-systems').locator('summary').click();await page.getByRole('button',{name:'Restore Geometry',exact:true}).click();await expect(page.locator('[data-system="geometry"]')).toBeVisible()
  expect(scenario.state.revision).toBe(initialRevision);expect(scenario.systems.document.artifacts).toHaveLength(1);expectCleanFixture(scenario)
})
test('Project deletion conflict retains the visible System and existing files',async({page})=>{
  const scenario=removableSystemScenario();scenario.systemConflict=true;await install(page,scenario)
  await page.getByRole('button',{name:'Project Schematic',exact:true}).click()
  await page.getByRole('button',{name:'Delete CAD A',exact:true}).click()
  await expect(page.getByRole('alert')).toContainText('changed elsewhere');await expect(page.locator('[data-system="cad_a"]')).toBeVisible()
  expect(scenario.systems.document.instances[0].archived).toBe(false);expect(scenario.systems.document.artifacts).toHaveLength(1);expect(scenario.state.revision).toBe(initialRevision);expectCleanFixture(scenario)
})
test('custom Systems add repeated types and open exact independent workspaces without native writes',async({page})=>{
  const scenario=fixture();await install(page,scenario)
  await page.getByRole('button',{name:'Project Schematic',exact:true}).click()
  await page.getByRole('button',{name:'New System',exact:true}).click()
  const panel=page.getByTestId('custom-system-panel')
  await panel.getByRole('textbox',{name:'Instance name',exact:true}).fill('Blade generator A')
  await panel.getByRole('textbox',{name:'Type ID',exact:true}).fill('example.blade')
  await panel.getByRole('button',{name:'Add parameter',exact:true}).click()
  await panel.getByRole('textbox',{name:'Parameter 1 label',exact:true}).fill('Chord')
  await panel.getByRole('button',{name:'Add to project',exact:true}).click()
  await expect(panel).not.toBeVisible()
  expect(scenario.systems.document.instances).toHaveLength(1)
  await expect(page.locator('dialog[open]')).toHaveCount(0)
  await expect(page.locator('[data-system]').filter({has:page.getByRole('heading',{name:'Blade generator A',exact:true})})).toBeVisible()
  await page.getByRole('button',{name:'New System',exact:true}).click()
  await panel.getByRole('combobox',{name:'Definition',exact:true}).selectOption('installed')
  await panel.getByRole('combobox',{name:'System type',exact:true}).selectOption('example.blade')
  await panel.getByRole('textbox',{name:'Instance name',exact:true}).fill('Blade generator B')
  await panel.getByRole('button',{name:'Add to project',exact:true}).click()
  await expect(panel).not.toBeVisible();expect(scenario.systems.document.instances).toHaveLength(2)
  const boxes=await page.locator('[data-system]').evaluateAll(nodes=>nodes.map(n=>({id:n.dataset.system,...n.getBoundingClientRect().toJSON()})))
  for(const a of boxes)for(const b of boxes)if(a.id!==b.id)expect(a.right<=b.left || b.right<=a.left || a.bottom<=b.top || b.bottom<=a.top).toBe(true)
  const id=scenario.systems.document.instances[1].id
  const popup=page.waitForEvent('popup')
  await page.locator(`[data-system="${id}"] h2`).dblclick()
  const child=await popup;await child.waitForLoadState()
  const editor=child.getByTestId('custom-system-panel')
  await expect(editor.getByRole('heading',{name:'Blade generator B',exact:true})).toBeVisible()
  await editor.getByRole('spinbutton',{name:'Chord',exact:true}).fill('120')
  await editor.getByRole('checkbox',{name:'Use Chord as design variable',exact:true}).check()
  await editor.getByRole('button',{name:'Save System',exact:true}).click()
  await expect(editor.getByRole('status')).toContainText('Saved System')
  expect(scenario.systems.document.instances[1].values).toEqual({dimension_1:120})
  expect(scenario.systems.document.instances[0].values).toEqual({})
  await child.reload();await expect(editor.getByRole('spinbutton',{name:'Chord',exact:true})).toHaveValue('120')
  await child.close();await page.getByRole('button',{name:'New System',exact:true}).click()
  await page.getByRole('button',{name:'Refresh systems',exact:true}).click()
  await panel.getByRole('button',{name:'Close',exact:true}).click()
  await expect(page.locator(`[data-system="${id}"]`)).toBeVisible()
  expect(scenario.state.revision).toBe(initialRevision);expectCleanFixture(scenario)
})
const sceneEmptyVtp=`<VTKFile type="PolyData" version="0.1" byte_order="LittleEndian"><PolyData><Piece NumberOfPoints="0" NumberOfPolys="0"><Points><DataArray type="Float32" NumberOfComponents="3" format="ascii"></DataArray></Points><Polys><DataArray type="Int32" Name="connectivity" format="ascii"></DataArray><DataArray type="Int32" Name="offsets" format="ascii"></DataArray></Polys></Piece></PolyData></VTKFile>`
async function sceneRoot(page){
  const group=page.getByRole('button',{name:'Results',exact:true})
  if(await group.getAttribute('aria-expanded')==='false')await group.click()
  await page.getByTestId('scene-tree-header').locator('button').first().click()
  if(await page.getByTestId('scene-tree-header').locator('button').first().getAttribute('aria-expanded')==='false')await page.getByTestId('scene-tree-header').locator('button').first().click()
  return page.getByTestId('scene-properties')
}
async function resizeProperties(page, height, width = 380) {
  const split = page.getByTestId('properties-splitter')
  const stacked = await split.getAttribute('aria-orientation') === 'horizontal'
  const handle = stacked ? split : page.getByTestId('simulation-tree-splitter')
  const box = await handle.boundingBox()
  const x = box.x + box.width / 2, y = box.y + box.height / 2
  await page.mouse.move(x, y)
  await page.mouse.down()
  await page.mouse.move(stacked ? x : (await split.boundingBox()).x + 6 + width, stacked ? height : y, { steps:8 })
  await page.mouse.up()
}

test('workspace typography aligns navigation scene properties controls and tabs across languages and widths',async({page})=>{
  const scenario=fixture(),name='Mixer velocity at 0.3 s — transient continuation with a long scene name'
  scenario.postPlan={revision:'b'.repeat(64),document:{schema_version:1,locations:[],quantities:[],scenes:[{id:'typography',name,location_id:'',quantity_id:'',field:'',notes:'Inspect actual source geometry and preserve the complete note while editing.',view:null}]}}
  await install(page,scenario);await sceneRoot(page)
  await page.getByTestId('scene-tree-children').getByRole('button',{name,exact:true}).click()
  const pane=page.getByTestId('scene-properties'),metrics=[]
  for(const locale of ['en','zh-CN'])for(const width of [1600,760]){
    await page.setViewportSize({width,height:1000});await selectLanguage(page, locale)
    await resizeProperties(page, 400, 420)
    await pane.getByRole('tab',{name:locale==='en'?'Source':'来源',exact:true}).click()
    await expect(pane.getByRole('tab').first().locator('svg')).toBeVisible()
    await expect(pane.locator('.property-readonly').first().locator('..')).toHaveCSS('background-color','rgb(236, 239, 242)')
    const record=await page.evaluate(()=>{
      const sample=selector=>[...document.querySelectorAll(selector)].filter(el=>el.getClientRects().length).map(el=>{const s=getComputedStyle(el);return {text:el.textContent.trim().slice(0,90),size:s.fontSize,weight:s.fontWeight,line:s.lineHeight}})
      return {navigation:sample('.tree-nav .tree-section > div > button.text-xs'),scenes:sample('[data-testid="scene-tree-children"] button'),labels:sample('[data-testid="scene-properties"] .property-label'),values:sample('[data-testid="scene-properties"] .property-readonly'),inputs:sample('[data-testid="scene-properties"] input:not([type=checkbox])'),tabs:sample('[data-testid="scene-properties"] [role=tab]'),buttons:sample('[data-testid="scene-properties"] .scene-actions button')}
    });metrics.push({locale,width,...record})
    {
      for(const role of Object.values(record)){expect(role.length).toBeGreaterThan(0);expect([...new Set(role.map(row=>row.size))]).toEqual(['13px'])}
      expect(record.labels.every(row=>row.weight==='500')).toBe(true)
      for(const role of ['values','inputs','tabs','buttons','scenes'])expect(record[role].every(row=>row.weight==='400')).toBe(true)
      expect(await pane.evaluate(el=>el.scrollWidth<=el.clientWidth)).toBe(true)
      for(const button of await pane.locator('.scene-actions button').all())expect(await button.evaluate(el=>el.scrollHeight<=el.clientHeight)).toBe(true)
      const notes=pane.getByRole('textbox',{name:locale==='en'?'Notes':'备注',exact:true});await notes.fill('A long note remains editable · 长备注保留完整输入');await expect(notes).toHaveValue('A long note remains editable · 长备注保留完整输入')
    }
    await page.screenshot({path:path.join(evidence,`typography-${locale}-${width}.png`)})
  }
  writeFileSync(path.join(evidence,'typography-computed.json'),JSON.stringify(metrics,null,2))
  expect(scenario.calls.filter(c=>/execute|definitions/.test(c.pathname) && c.method!=='GET')).toEqual([]);expectCleanFixture(scenario)
})

test('named scene tree creates captures saves and restores views with duplicate and undo',async({page})=>{
  const scenario=fixture();await install(page,scenario)
  const pane=await sceneRoot(page)
  await page.getByRole('button',{name:'New scene',exact:true}).click()
  await page.getByRole('menuitem',{name:'Geometry',exact:true}).click()
  await pane.getByRole('textbox',{name:'Scene name'}).fill('Geometry overview')
  await expect(pane).toContainText('Saved view restored.')
  await pane.getByRole('button',{name:'Use current view',exact:true}).click()
  await pane.getByRole('button',{name:'Save scene',exact:true}).click()
  await expect(pane).toContainText('Scene saved.')
  expect(scenario.postPlan.document.scenes[0].view).toMatchObject({mode:'geometry',input_revision:initialRevision,settings:{visibility:expect.any(Object)}})
  expect(scenario.postPlan.document.scenes[0].view.camera?.position).toHaveLength(3)
  await pane.getByRole('button',{name:'Duplicate',exact:true}).click()
  await pane.getByRole('textbox',{name:'Scene name'}).fill('Alternative view')
  await pane.getByRole('button',{name:'Save scene',exact:true}).click()
  const sceneTree=page.getByTestId('scene-tree-children')
  const sceneRows=sceneTree.locator('[data-tree-menu]')
  await expect(sceneRows).toHaveCount(2)
  await expect(sceneTree.getByRole('button',{name:/Target actions/})).toHaveCount(2)
  await sceneTree.getByRole('button',{name:/Alternative view.*Target actions/}).click()
  await expect(page.getByRole('menuitem',{name:'Duplicate'})).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(sceneTree.getByRole('button',{name:'Alternative view',exact:true})).toBeFocused()
  await pane.getByRole('button',{name:'Delete',exact:true}).click()
  await expect(sceneRows).toHaveCount(1)
  await expect(sceneTree.getByRole('button',{name:/Target actions/})).toHaveCount(1)
  await pane.getByRole('button',{name:'Undo remove',exact:true}).click()
  await page.getByTestId('scene-tree-children').getByRole('button',{name:'Alternative view',exact:true}).click()
  await pane.getByRole('button',{name:'Save scene',exact:true}).click()
  await expect(pane).toContainText('Scene saved.')
  await visitWorkbench(page);await loadNamedCase(page);await sceneRoot(page)
  await page.getByTestId('scene-tree-children').getByRole('button',{name:'Geometry overview',exact:true}).click()
  await expect(pane).toContainText('Saved view restored.')
  expect(scenario.state.revision).toBe(initialRevision)
  expect(scenario.calls.filter(c=>c.method==='POST' && /execute|generate|convert|prepare|results\/vtk$/.test(c.pathname))).toEqual([])
  expectCleanFixture(scenario)
})
test('named scalar scenes restore exact field time range and camera without conversion or fallback',async({page})=>{
  const scenario=fixture()
  scenario.sceneInventory={case_path:casePath,region:'region0',available_regions:['region0'],boundary_patches:['wall','empty'],snapshots:[{name:'frame_1',time:1,static_url:'/results/static/scene/internal.vtu'},{name:'frame_2',time:2,static_url:'/results/static/scene/internal.vtu'}],fields_volume:['T','p'],fields_boundary:['T','p'],slices:[{monitor_name:'meshDiagnostics',time:-1,static_url:'/results/static/checkMesh/diagnostic.vtp'}],slice_monitors:['meshDiagnostics'],internal_surfaces:[]}
  const row=(id,name,field,snapshot)=>({id,name,location_id:'',quantity_id:'',field,notes:'',view:{mode:'results',camera:sceneCamera,input_revision:initialRevision,settings:{source:'active',field,snapshot,region:'region0',colormap:'Viridis',range:{auto:false,min:250,max:500},patches:{wall:true},internal:false}}})
  scenario.postPlan={revision:'b'.repeat(64),document:{schema_version:1,locations:[],quantities:[],scenes:[row('thermal','Temperature','T','frame_1'),row('pressure','Pressure','p','frame_2'),row('missing','Missing field','vendorT','frame_1')]}}
  await install(page,scenario);const pane=await sceneRoot(page)
  const tree=page.getByTestId('scene-tree-children'),view=page.getByTestId('result-viewport')
  await tree.getByRole('button',{name:'Temperature',exact:true}).click()
  await expect(pane).toContainText('Saved view restored.')
  await expect(view).toHaveAttribute('data-scene-field','T');await expect(view.locator('canvas').first()).toBeVisible()
  await expect(view).toHaveAttribute('data-scene-colormap','Viridis')
  await expect(view).toHaveAttribute('data-scene-range',JSON.stringify({auto:false,min:250,max:500}))
  await tree.getByRole('button',{name:'Pressure',exact:true}).click()
  await expect(pane).toContainText('Saved view restored.')
  await expect(view).toHaveAttribute('data-scene-field','p');await expect(view).toHaveAttribute('data-scene-snapshot','frame_2')
  await view.locator('select[title="Result field"]').selectOption('T')
  await expect(view).toHaveAttribute('data-scene-field','T')
  await tree.getByRole('button',{name:'Pressure',exact:true}).click()
  await expect(view).toHaveAttribute('data-scene-field','p')
  await expect(pane).toContainText('Saved view restored.')
  await pane.getByRole('button',{name:'Use current view',exact:true}).click()
  await pane.getByRole('button',{name:'Save scene',exact:true}).click()
  await expect(pane).toContainText('Scene saved.')
  expect(scenario.postPlan.document.scenes.find(r=>r.id==='pressure').view.camera).toEqual(sceneCamera)
  await tree.getByRole('button',{name:'Missing field',exact:true}).click()
  await expect(page.getByTestId('scene-display-error')).toContainText('Field vendorT is unavailable')
  await expect(tree.getByRole('button',{name:'Missing field',exact:true})).toBeVisible()
  expect(scenario.calls.filter(c=>c.method==='POST' && /results\/vtk$|convert|generate|execute/.test(c.pathname))).toEqual([])
  expect(scenario.calls.filter(c=>c.pathname.includes('/checkMesh/'))).toEqual([])
  expectCleanFixture(scenario)
})
async function verifyPreparedScalarSection(page,association){
  const scenario=fixture(),section='Review section'
  scenario.sceneVtp=association==='point'?sceneVtp:sceneVtp.replace(/<PointData>.*?<\/PointData>/,'<CellData><DataArray type="Float32" Name="T" format="ascii">350</DataArray></CellData>')
  scenario.sceneInventory={case_path:casePath,region:'region0',available_regions:['region0'],boundary_patches:[],snapshots:[{name:'frame_1',time:1,static_url:'/results/static/scene/internal.vtu'}],fields_volume:['T'],fields_boundary:['T'],slices:[{monitor_name:section,time:1,static_url:'/results/static/scene/boundary/wall.vtp'}],slice_monitors:[section],internal_surfaces:[]}
  scenario.postPlan={revision:'b'.repeat(64),document:{schema_version:1,locations:[],quantities:[],scenes:[{id:'section',name:section,location_id:'',quantity_id:'',field:'T',notes:'',view:{mode:'results',camera:{...sceneCamera,position:[0.5,0.5,3],focalPoint:[0.5,0.5,0],viewUp:[0,1,0]},input_revision:initialRevision,settings:{source:'active',field:'T',snapshot:'frame_1',region:'region0',colormap:'Viridis',range:{auto:false,min:250,max:500},patches:{},slices:{[section]:true},internal:false,wire:false}}}]}}
  await install(page,scenario);const pane=await sceneRoot(page)
  await page.getByTestId('scene-tree-children').getByRole('button',{name:section,exact:true}).click()
  await expect(pane).toContainText('Saved view restored.')
  const view=page.getByTestId('result-viewport'),canvas=view.locator('canvas').first()
  await expect(canvas).toBeVisible()
  const off=await canvas.screenshot()
  const coloured=await page.evaluate(async png=>{
    const image=new Image();image.src='data:image/png;base64,'+png;await image.decode()
    const copy=document.createElement('canvas');copy.width=image.width;copy.height=image.height
    const context=copy.getContext('2d');context.drawImage(image,0,0)
    const {data,width,height}=context.getImageData(Math.floor(copy.width/4),Math.floor(copy.height/4),Math.floor(copy.width/2),Math.floor(copy.height/2))
    let count=0,viridis=0
    for(let i=0;i<width*height*4;i+=4){const rgb=[data[i],data[i+1],data[i+2]];if(Math.max(...rgb)-Math.min(...rgb)>35 && Math.min(...rgb)<200){count++;if(rgb[1]>rgb[0]+15 && rgb[2]>50 && rgb[2]<200)viridis++}}
    return {count,viridis}
  },off.toString('base64'))
  expect(coloured.count).toBeGreaterThan(1000)
  expect(coloured.viridis).toBeGreaterThan(1000)
  await view.getByRole('button',{name:'show wire',exact:true}).click()
  const on=await canvas.screenshot();expect(on.equals(off)).toBe(false)
  await view.getByRole('button',{name:'hide wire',exact:true}).click()
  expect((await canvas.screenshot()).equals(off)).toBe(true)
  expect(scenario.calls.filter(c=>c.method==='POST' && /results\/vtk$|convert|generate|execute/.test(c.pathname))).toEqual([])
  expectCleanFixture(scenario)
}
test('prepared scalar section renders point data and follows Wire off/on/off',async({page})=>verifyPreparedScalarSection(page,'point'))
test('prepared scalar section renders cell data and follows Wire off/on/off',async({page})=>verifyPreparedScalarSection(page,'cell'))

test('named scene conflict retains drafts through reload and saves no unrelated definitions',async({page})=>{
  const scenario=fixture();await install(page,scenario);let pane=await sceneRoot(page)
  await pane.getByRole('button',{name:'Geometry',exact:true}).click()
  await pane.getByRole('textbox',{name:'Scene name'}).fill('Keep my scene')
  scenario.sceneConflict=true
  await pane.getByRole('button',{name:'Save scene',exact:true}).click()
  await expect(pane).toContainText('Your scene draft is retained')
  expect(scenario.postWrites || []).toEqual([])
  await visitWorkbench(page);await loadNamedCase(page);pane=await sceneRoot(page)
  await page.getByTestId('scene-tree-children').getByRole('button',{name:'Keep my scene',exact:true}).click()
  await expect(pane.getByRole('textbox',{name:'Scene name'})).toHaveValue('Keep my scene')
  scenario.sceneConflict=false
  await pane.getByRole('button',{name:'Save scene',exact:true}).click()
  await expect(pane).toContainText('Scene saved.')
  expect(scenario.postPlan.document.quantities).toEqual([]);expect(scenario.postPlan.document.locations).toEqual([])
  expectCleanFixture(scenario)
})

function nativeResultsFixture(){
  const scenario=fixture()
  scenario.postSources=[{id:'cht:thermal',label:'CHT run · thermal',relative:'.prepfoam/results/cht/thermal',current:false,status:'finished',application:'chtMultiRegionSimpleFoam',axis:'Iteration',times:['0','1000'],regions:['air','plate'],
    fields:[{name:'T',region:'air',time:'0',class:'volScalarField',dimensions:'[0 0 0 1 0 0 0]',path:'0/air/T',initial:true},{name:'T',region:'air',time:'1000',class:'volScalarField',dimensions:'[0 0 0 1 0 0 0]',path:'1000/air/T',initial:false}],
    patches:[{name:'air_to_plate',region:'air',source:'constant/air/polyMesh/boundary',mesh_basis:'mesh-a'}],objects:[{id:'object',name:'flux_air',type:'wallHeatFlux',source:'system/controlDict',enabled:true}],tables:[{id:'flux',name:'flux_air',native_object:'flux_air',file:'wallHeatFlux.dat',path:'postProcessing/air/flux_air/0/wallHeatFlux.dat'}],artifacts:[],logs:['log.chtMultiRegionSimpleFoam'],unresolved:[],truncated:false,mesh_bases:{air:'mesh-a'}}]
  return scenario
}
async function resultNode(page,label){
  const group=page.getByRole('button',{name:'Results',exact:true})
  if(await group.getAttribute('aria-expanded')==='false')await group.click()
  await page.locator('[data-tree-section="results"]').getByRole('button',{name:label,exact:true}).click()
  return page.getByTestId('results-properties')
}
test('Engineering quantities reuse an unsaved target and a reviewed criterion stays observational', async ({page}) => {
  const scenario=fixture()
  await installMeshAnnotationHost(page)
  await install(page,scenario)
  const pane=await resultNode(page,'Engineering Quantities')
  const button=(root,name)=>root.getByRole('button',{name,exact:true})
  const editor=pane.getByTestId('post-quantity-editor')
  const name=editor.getByRole('textbox',{name:'Quantity name',exact:true})
  for(const text of ['Inlet','Outlet','Difference']){
    await button(pane,'Add quantity').click()
    await name.fill(text)
    await editor.getByRole('textbox',{name:'Declared unit',exact:true}).fill('Pa')
  }
  const metric=editor.getByTestId('metric-editor')
  await button(metric,'Ask Codex').click()
  const card=page.getByTestId('mesh-annotation-reference')
  await expect(card.getByTestId('durable-reference-ready')).toBeVisible()
  await expect(button(card,'Copy request')).toBeVisible()
  const details=scenario.suggestions[0].target_context.details
  expect(details).toMatchObject({browser_draft:true, metric_kind:'quantity',target_id:details.item.id})
  expect(await page.evaluate(()=>window.__meshAnnotations.at(-1).activation)).toBe(true)
  await card.locator('header button').click()
  const [left,right]=details.quantities
  const expression={left:left.id,op:'-',right:right.id}
  scenario.metricReview={status:'pending',draft_id:details.draft_id,item:{...details.item,expression,name:'Pressure drop'}}
  await metric.getByText('Review Codex draft').click({timeout:12000})
  await expect(name).toHaveValue('Difference')
  await button(metric,'Use in draft').click()
  await expect(name).toHaveValue('Pressure drop')
  await expect(metric.getByLabel('Operator')).toHaveValue('-')
  await metric.getByLabel('Operator').selectOption('+')
  await metric.getByLabel('Operator').selectOption('-')
  expect(scenario.postWrites).toBeUndefined()
  const save=async()=>{
    await button(pane,'Preview definitions').click()
    await button(pane,'Save definitions').click()
    await expect(pane.getByRole('status').filter({hasText:/^Saved definitions/})).toBeVisible()
    await expect(button(pane,'Preview definitions')).toBeDisabled()
  }
  await save()
  const rows=scenario.postPlan.document.quantities
  expect(rows.map(q=>q.name)).toEqual(['Inlet','Outlet','Pressure drop'])
  expect(rows[2]).toMatchObject({id:details.item.id,expression})
  await resultNode(page,'Convergence')
  const rule=pane.getByTestId('criterion-editor')
  await button(rule,'Add convergence').click()
  await rule.getByRole('combobox',{name:'Series',exact:true}).selectOption(left.id,{timeout:5000})
  await rule.getByLabel(/Below/).fill('0.5')
  await save()
  expect(scenario.postPlan.document.criteria[0]).toMatchObject({quantity_id:left.id,threshold:0.5,window:20,unit:'Pa'})
  await page.reload()
  await resultNode(page,'Convergence')
  await expect(rule.getByLabel(/Below/)).toHaveValue('0.5')
  await rule.getByLabel(/Below/).fill('0.4')
  await save()
  expect(scenario.postPlan.document.criteria[0].threshold).toBe(0.4)
  await button(rule,'Remove criterion').click()
  await save()
  expect(scenario.postPlan.document.criteria).toEqual([])
  expect(scenario.state.revision).toBe(initialRevision)
})
test('native Results uses engineering navigation and distinguishes initial fields and owned historical output',async({page})=>{
  const scenario=nativeResultsFixture();await install(page,scenario)
  const pane=await resultNode(page,'Fields & Regions')
  await expect(pane).toContainText('Historical run')
  await expect(pane.getByRole('button',{name:/T air · volScalarField · Written/})).toBeVisible()
  await pane.getByLabel('Observed field time').selectOption('0')
  await expect(pane.getByLabel('Observed field time').locator('option:checked')).toContainText('Initial')
  await expect(pane.getByRole('button',{name:/T air · volScalarField · Initial/})).toHaveAttribute('title', /Initial · \[0 0 0 1 0 0 0\]/)
  await expect(pane.locator('.field-row')).toHaveText('T')
  await pane.getByRole('button',{name:/T air · volScalarField · Initial/}).click()
  await expect(page.getByTestId('workspace-settings').locator('.result-properties-dialog:visible pre')).toContainText('0/air/T')
  const tree=page.locator('[data-tree-section="results"]')
  await expect(tree).not.toContainText('.prepfoam');await expect(tree).not.toContainText('postProcessing')
  expect(scenario.calls.filter(c=>/execute|convert|prepare|results\/vtk$/.test(c.pathname))).toEqual([])
  expectCleanFixture(scenario)
})
test('compact fields keep same-name sources separate at narrow widths with keyboard inspection',async({page})=>{
  const scenario=nativeResultsFixture()
  const source=scenario.postSources[0], t=source.fields[1]
  source.fields=[t,{...t,region:'plate',path:'1000/plate/T'},
    {...t,name:'phi',class:'surfaceScalarField',path:'1000/air/phi'}]
  await install(page,scenario)
  const pane=await resultNode(page,'Fields & Regions')
  await expect(pane.getByLabel('Observed field time')).toHaveCount(0)
  await expect(pane.locator('.field-group h4')).toHaveText(['air','plate'])
  await expect(pane.locator('.field-row')).toHaveText(['T','phi Face field','T'])
  for(const width of [690,1130]){
    await page.setViewportSize({width,height:970})
    for(const region of ['air','plate']){
      const row=pane.getByRole('group',{name:region,exact:true}).getByRole('button',{name:/^T /})
      await row.focus()
      expect((await row.boundingBox()).height).toBeLessThanOrEqual(32)
      await row.press('Enter')
      await expect(page.getByTestId('workspace-settings').locator('.result-properties-dialog:visible pre')).toContainText('1000/'+region+'/T')
      expect(await page.getByTestId('workspace-settings').locator('.result-properties-dialog:visible pre').textContent()).toMatch(/^1000\/(air|plate)\/T\n/)
      await page.keyboard.press('Escape')
      await expect(row).toBeFocused()
    }
    await pane.screenshot({path:path.join(evidence,'compact-fields-'+width+'.png')})
  }
  await pane.getByRole('button',{name:/^phi air · surfaceScalarField/}).click()
  await expect(page.getByTestId('workspace-settings').locator('.result-properties-dialog:visible pre')).toContainText('1000/air/phi')
  expect(scenario.calls.filter(c=>/execute|convert|prepare|results\/vtk$/.test(c.pathname))).toEqual([])
  expectCleanFixture(scenario)
})

test('named native output preserves signed samples and saves reusable definitions without scientific writes',async({page})=>{
  const scenario=nativeResultsFixture();await install(page,scenario)
  const pane=await resultNode(page,'Engineering Quantities')
  await pane.getByRole('button',{name:'View output data',exact:true}).click()
  await pane.getByLabel('Observed output').selectOption('flux')
  await pane.getByLabel('Result curve series').selectOption('air_to_plate · integral')
  await expect(pane.getByRole('img',{name:'air_to_plate · integral against Iteration'})).toBeVisible()
  await expect(pane.locator('circle title').first()).toHaveText('0: 0')
  expect(await pane.locator('svg text').allTextContents()).toEqual(expect.arrayContaining([expect.stringMatching(/^-/)]))
  await pane.getByRole('button',{name:'Name and reuse this output'}).click()
  await pane.getByRole('textbox',{name:'Quantity name',exact:true}).fill('Interface heat rate')
  await pane.getByRole('textbox',{name:'Declared unit',exact:true}).fill('W')
  await pane.getByRole('button',{name:'Preview definitions',exact:true}).click()
  await expect(pane.getByRole('button',{name:'Save definitions',exact:true})).toBeEnabled()
  await pane.getByRole('button',{name:'Save definitions',exact:true}).click()
  await expect(pane).not.toContainText('Unsaved definitions retained')
  expect(scenario.postPlan.document.quantities[0]).toMatchObject({name:'Interface heat rate',table_id:'flux',unit:'W',series:'air_to_plate · integral'})
  await pane.getByRole('button',{name:/^Interface heat rate/}).click()
  await pane.getByRole('button',{name:'View linked curve'}).click()
  await expect(pane.getByRole('img',{name:'air_to_plate · integral against Iteration'})).toBeVisible()
  expect(scenario.state.revision).toBe(initialRevision)
  expect(scenario.calls.filter(c=>c.pathname.endsWith('/execute'))).toEqual([])
  expectCleanFixture(scenario)
})
test('post-processing conflict retains and exports the local draft through reload',async({page})=>{
  const scenario=nativeResultsFixture();await install(page,scenario)
  let pane=await resultNode(page,'Sampling Locations')
  await pane.getByTestId('guided-advanced').getByText('Advanced settings', { exact: true }).click()
  await pane.getByRole('button',{name:'Add section',exact:true}).click()
  await pane.getByRole('textbox',{name:'Object name',exact:true}).fill('Interface for reuse')
  await pane.getByRole('spinbutton',{name:'Position X',exact:true}).fill('0.5')
  scenario.postConflict=true
  await pane.getByRole('button',{name:'Preview definitions',exact:true}).click()
  await expect(pane).toContainText('Definitions changed elsewhere')
  await expect(pane.getByRole('button',{name:'Save definitions',exact:true})).toBeDisabled()
  const download=page.waitForEvent('download');await pane.getByRole('button',{name:'Export draft'}).click()
  expect((await download).suggestedFilename()).toBe('post-processing-draft.json')
  await visitWorkbench(page);await loadNamedCase(page)
  pane=await resultNode(page,'Sampling Locations')
  await pane.getByTestId('guided-advanced').getByText('Advanced settings', { exact: true }).click()
  await pane.getByRole('button',{name:'Interface for reuse'}).click()
  await expect(pane.getByRole('textbox',{name:'Object name',exact:true})).toHaveValue('Interface for reuse')
  expect(scenario.postPlan).toBeUndefined();expect(scenario.state.revision).toBe(initialRevision)
  expectCleanFixture(scenario)
})

test('manual channel section uses the owned run, follows rotation and reloads the exact saved definition', async ({page})=>{
  const scenario = flowFixture()
  const configuration = boxConfiguration({...starterBoxForm(), profile:flowPreset.key, length:.3, width:.04, height:.01, nx:24, ny:12, nz:2})
  scenario.state.configuration.configuration = configuration
  scenario.state.workflow.configurationDraft = configuration
  scenario.state.workflow.geometry = {...scenario.state.workflow.geometry,mesh_kind:'blockMesh',mesh_path:'',
    params:{source:'blockmesh',mesh_pending:true,domain_bounds:{min:[0,0,0],max:[.3,.04,.01]}}}
  const source = {id:'case',label:'Saved Case',times:['0'],region:'',fields:[],tables:[],objects:[],patches:[],regions:[''],mesh_bases:{'':''}}
  scenario.postSources = [source,{...source,id:'native:run',label:'Channel run',current:true,times:['0','0.04'],mesh_bases:{'':'native-mesh'}}]
  await install(page,scenario)
  let pane = await resultNode(page,'Sampling Locations')
  await pane.getByRole('button',{name:'Add section',exact:true}).click()
  const domain = page.getByTestId('block-domain')
  const overlay = domain.locator('[data-sampling-reference]')
  await expect(overlay).toHaveCount(0)
  await expect(pane.getByRole('button',{name:'Preview definitions',exact:true})).toBeDisabled()
  await pane.getByRole('textbox',{name:'Object name',exact:true}).fill('Channel mid X')
  await pane.getByRole('spinbutton',{name:'Position X',exact:true}).fill('0.15')
  await expect(overlay).toHaveAttribute('data-sampling-origin','[0.15,0,0]')
  await expect(overlay).toHaveAttribute('data-sampling-normal','[1,0,0]')
  const poly = overlay.locator('polygon')
  const before = await poly.getAttribute('points')
  const bounds = await domain.locator('.view > svg').boundingBox()
  await page.mouse.move(bounds.x+50,bounds.y+50)
  await page.mouse.down()
  await page.mouse.move(bounds.x+120,bounds.y+100,{steps:5})
  await page.mouse.up()
  await expect(poly).not.toHaveAttribute('points',before)
  await expect(pane.getByTestId('section-velocity')).toHaveCount(0)
  await pane.getByRole('button',{name:'Preview definitions',exact:true}).click()
  await pane.getByRole('button',{name:'Save definitions',exact:true}).click()
  await expect(pane.getByTestId('section-velocity')).toBeVisible()
  expect(scenario.postPlan.document.locations[0]).toMatchObject({name:'Channel mid X',origin:[.15,0,0],normal:[1,0,0],source_id:'native:run',mesh_basis:'native-mesh'})
  await visitWorkbench(page)
  pane = await resultNode(page,'Sampling Locations')
  await pane.getByTestId('guided-advanced').getByText('Advanced settings', {exact:true}).click()
  await pane.getByRole('button',{name:/^Channel mid X/}).click()
  await expect(overlay).toHaveAttribute('data-sampling-origin','[0.15,0,0]')
  const section = pane.getByTestId('section-velocity')
  await section.getByRole('button',{name:'Read section velocity'}).click()
  await expect(section).toContainText('0.480000 L/min')
  await expect(section).toContainText('0.020000 m/s')
  await section.locator('summary').click()
  await expect(section.locator('pre')).toContainText('point (0.15 0 0)')
  await page.screenshot({path:path.join(evidence,'channel-section-mock.png')})
  await pane.getByRole('spinbutton',{name:'Normal X',exact:true}).fill('0')
  await expect(overlay).toHaveCount(0)
  await expect(section).toHaveCount(0)
  await expect(pane).toContainText('Enter a nonzero plane normal.')
  await expect(pane.getByRole('button',{name:'Preview definitions',exact:true})).toBeDisabled()
  expect(scenario.calls.filter(c=>/execute|convert|prepare|generate|start/.test(c.pathname) && c.method!=='GET')).toEqual([])
  expectCleanFixture(scenario)
})

test('post-processing objects link multiple quantities and preview positions without scientific writes',async({page})=>{
  const scenario=fixture();scenario.resultsPreview=true
  scenario.state.workflow.geometry.domain=[1,1,1]
  scenario.state.workflow.geometry.params.modules=[{name:'Duct',role:'solid',well_formed:true,bbox_min:[0,0,0],bbox_max:[1,1,1],primitives:[{kind:'cube',size:[1,1,1],matrix:[1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]}]}]
  await install(page,scenario)
  await resizeProperties(page, 320, 420)
  const pane=await resultNode(page,'Sampling Locations')
  await expect(pane.getByRole('tab')).toHaveCount(0)
  const tree=page.locator('[data-tree-section="results"]')
  await expect(tree.getByRole('button',{name:'Engineering Quantities',exact:true})).toBeVisible()
  const guided=pane.getByTestId('guided-task-panel')
  const visibleActions=guided.getByRole('button')
  await expect(visibleActions).toHaveText(['Add section','','Add point','','Template','Current'])
  await expect(guided.getByTestId('guided-sampling_section')).toHaveAccessibleName('Ask Codex · Add section')
  await guided.getByTestId('guided-template').click()
  const guide=page.getByTestId('workspace-settings').getByTestId('guided-document')
  await expect(guide).toContainText('a non-zero normal')
  await guide.press('Escape')
  await guided.getByTestId('guided-advanced').getByText('Advanced settings', { exact: true }).click()
  await pane.getByRole('button',{name:'Add section',exact:true}).click()
  const editor=pane.getByTestId('post-object-editor')
  await editor.getByRole('textbox',{name:'Object name',exact:true}).fill('Outlet section')
  await editor.getByRole('spinbutton',{name:'Position X',exact:true}).fill('.5')
  await pane.getByRole('button',{name:'Locate in geometry',exact:true}).click()
  await expect(page.getByTestId('post-location-preview')).toContainText('Outlet section')
  await expect(page.locator('[data-sampling-reference]')).toHaveAttribute('data-sampling-origin','[0.5,0,0]')
  for(const [name,field,unit] of [['Mean temperature','T','K'],['Mean speed','mag(U)','m/s']]){
    await pane.getByRole('button',{name:'Add quantity',exact:true}).click()
    const quantity=pane.getByTestId('post-quantity-editor')
    await quantity.getByRole('textbox',{name:'Quantity name',exact:true}).fill(name)
    await quantity.getByRole('textbox',{name:'Field',exact:true}).fill(field)
    await quantity.getByRole('combobox',{name:'Operation',exact:true}).selectOption('areaAverage')
    await quantity.getByRole('textbox',{name:'Declared unit',exact:true}).fill(unit)
  }
  await pane.getByRole('button',{name:'Preview definitions',exact:true}).click()
  await pane.getByRole('button',{name:'Save definitions',exact:true}).click()
  const document=scenario.postPlan.document
  expect(document.quantities).toHaveLength(2)
  expect(document.quantities.every(q=>q.location_id===document.locations[0].id && q.operation==='areaAverage')).toBe(true)
  await editor.getByRole('spinbutton',{name:'Position X',exact:true}).fill('.75')
  await guided.getByTestId('guided-current').click()
  await expect(guide).toContainText('Position (0.5, 0, 0) m')
  await expect(guide).toContainText('no verified output linked')
  await guide.getByRole('button',{name:/Outlet section/}).click()
  await expect(guide).not.toBeVisible()
  await expect(page.locator('[data-sampling-reference]')).toHaveAttribute('data-sampling-origin','[0.5,0,0]')
  await expect(editor.getByRole('spinbutton',{name:'Position X',exact:true})).toHaveValue('0.75')
  await page.screenshot({path:path.join(evidence,'post-object-geometry.png')})
  await pane.getByRole('button',{name:'Locate in results',exact:true}).click()
  await expect(page.getByTestId('post-result-location-preview')).toContainText('Outlet section')
  await pane.getByRole('button',{name:'Hide location',exact:true}).click()
  await expect(page.getByTestId('post-result-location-preview')).toHaveCount(0)
  await pane.getByRole('button',{name:'Show location',exact:true}).click()
  await pane.getByRole('button',{name:'Locate in geometry',exact:true}).click()
  await selectLanguage(page, 'zh-CN')
  await expect(guided.getByTestId('guided-sampling_section')).toHaveAccessibleName(/Codex.*添加截面/)
  await page.screenshot({path:path.join(evidence,'post-object-zh.png')})
  expect(scenario.state.revision).toBe(initialRevision)
  expect(scenario.calls.filter(c=>/execute|convert|prepare|generate|start/.test(c.pathname) && c.method!=='GET')).toEqual([])
  expectCleanFixture(scenario)
})

test('Codex definition refresh preserves a local object draft and requires conflict review',async({page})=>{
  const scenario=fixture();await install(page,scenario)
  const pane=await resultNode(page,'Sampling Locations')
  await pane.getByTestId('guided-advanced').getByText('Advanced settings', { exact: true }).click()
  scenario.postPlan={revision:'d'.repeat(64),document:{schema_version:1,locations:[{id:'remote_section',name:'Codex section',kind:'plane',source_id:'case',region:'',patches:[],origin:[1,0,0],normal:[1,0,0],mesh_basis:''}],quantities:[],scenes:[]}}
  await expect(pane.getByRole('button',{name:/^Codex section/})).toBeVisible({timeout:12000})
  await pane.getByRole('textbox',{name:'Object name',exact:true}).fill('Keep my section')
  scenario.postPlan={...scenario.postPlan,revision:'e'.repeat(64),document:{...scenario.postPlan.document,locations:[{...scenario.postPlan.document.locations[0],origin:[2,0,0]}]}}
  await expect(pane).toContainText('Saved inputs or definitions changed',{timeout:12000})
  await expect(pane.getByRole('textbox',{name:'Object name',exact:true})).toHaveValue('Keep my section')
  await expect(pane.getByRole('button',{name:'Save definitions',exact:true})).toBeDisabled()
  expect(scenario.postWrites || []).toEqual([])
  expectCleanFixture(scenario)
})

test('Sampling Locations sends guided intent to Codex and previews a pending draft independently',async({page})=>{
  const scenario=fixture()
  scenario.state.workflow.geometry.domain=[1,1,1]
  scenario.state.workflow.geometry.params.modules=[{name:'Duct',role:'solid',well_formed:true,bbox_min:[0,0,0],bbox_max:[1,1,1],primitives:[{kind:'cube',size:[1,1,1],matrix:[1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]}]}]
  await installMeshAnnotationHost(page)
  await install(page,scenario)
  const pane=await resultNode(page,'Sampling Locations')
  const guided=pane.getByTestId('guided-task-panel')
  const originalUrl=page.url()
  assertNoSamplingWrite()
  await guided.getByTestId('guided-sampling_section').click()
  await expect.poll(()=>scenario.suggestions?.length || 0).toBe(1)
  const sectionRequest=scenario.suggestions[0]
  expect(sectionRequest).toMatchObject({
    reference_only:true, status:'reference', target:{kind:'results',id:'sampling_section'},
    target_context:{details:{location_kind:'plane'}},
  })
  const first=(await page.evaluate(()=>window.__meshAnnotations)).at(-1)
  expect(first).toMatchObject({activation:true,options:{omitScreenshot:true,metadata:{workspace_id:'isolated-workspace'}}})
  expect(first.options.initialComment).toContain('OpenFOAM Workbench · Add section.')
  expect(first.options.metadata.browser_origin).toBe(new URL(originalUrl).origin)

  await guided.getByTestId('guided-sampling_point').click()
  await expect.poll(()=>scenario.suggestions?.length || 0).toBe(2)
  const pointRequest=scenario.suggestions.find(row=>row.target.id==='sampling_point')
  expect(pointRequest?.instruction).toContain('OpenFOAM Workbench · Add point.')
  const handoff=page.getByTestId('mesh-annotation-reference')
  await expect(handoff).toContainText('send as is to choose a placement method in Codex')
  await handoff.getByRole('button',{name:'Copy request'}).click()
  expect((await page.evaluate(()=>window.__meshCopied)).at(-1)).toContain('OpenFOAM Workbench · Add point.')
  expect(page.url()).toBe(originalUrl)
  expect(page.context().pages()).toHaveLength(1)
  assertNoSamplingWrite()

  function assertNoSamplingWrite(){expect(scenario.postWrites || []).toHaveLength(0)}

  await guided.getByTestId('guided-advanced').getByText('Advanced settings', { exact: true }).click()
  const advanced=pane.getByTestId('sampling-location-editor')
  await pane.getByRole('button',{name:'Add point',exact:true}).click()
  const name=advanced.getByRole('textbox',{name:'Object name',exact:true})
  await name.fill('Unfinished point in this browser')

  const location={id:'proposed_point',name:'Point proposed by Codex',kind:'point',source_id:'case',region:'',patches:[],origin:[.5,.25,.05],normal:[1,0,0],mesh_basis:''}
  scenario.locationReview={
    revision:'d'.repeat(64),input_revision:initialRevision,document_revision:'0'.repeat(64),status:'pending',location,
  }
  const review=guided.getByTestId('sampling-codex-preview')
  await expect(review).toBeVisible({timeout:12000})
  await guided.getByTestId('guided-current').click()
  const current=page.getByTestId('workspace-settings').getByTestId('guided-document')
  await expect(current).not.toContainText(location.name)
  await expect(current).not.toContainText('Unfinished point in this browser')
  await current.press('Escape')
  await review.click()
  const overlay=page.getByTestId('post-location-preview')
  await expect(overlay).toContainText(location.name)
  await expect(overlay).toContainText('Unsaved location preview')
  await expect(page.locator('[data-sampling-reference]')).toHaveAttribute('data-sampling-origin','[0.5,0.25,0.05]')
  await expect(name).toHaveValue('Unfinished point in this browser')
  expect(scenario.postWrites || []).toEqual([])

  scenario.locationReview={...scenario.locationReview,status:'stale'}
  scenario.postPlan={revision:'e'.repeat(64),document:{schema_version:1,locations:[location],quantities:[],scenes:[]}}
  await expect(overlay).toHaveCount(0,{timeout:12000})
  await expect(review).toHaveCount(0)
  await expect(name).toHaveValue('Unfinished point in this browser')
  await expect(advanced.getByRole('button',{name:'Save definitions',exact:true})).toBeDisabled()
  await guided.getByTestId('guided-current').click()
  await expect(current).toContainText(location.name)
  await expect(current).not.toContainText('Unfinished point in this browser')
  expect(scenario.postWrites || []).toEqual([])
  assertMeshReferenceOnly(scenario)
})

async function mountInspectionViewer(page) {
  await page.evaluate(async path=>{
    const runtimeUrl=performance.getEntriesByType('resource').map(e=>e.name).find(url=>/\/vue\.js\?/.test(url))
    const {createApp,h,reactive}=await import(runtimeUrl)
    const {default:Viewer}=await import('/src/components/VtkResultViewer.vue')
    const state=reactive({workflow:{geometry:{case_path:path},caseStatus:{has_results:true}},preview:{casePath:path,location:{id:'plane',name:'Review section',source_id:'case',kind:'plane',region:'',origin:[.5,0,0],normal:[1,0,0]},status:'locationIntent',draft:false}})
    const host=document.createElement('div');host.id='post-vtk-fixture';host.style.cssText='position:fixed;inset:70px 0 0;background:white;z-index:9999';document.body.append(host)
    createApp({render:()=>h(Viewer,{workflow:state.workflow,postProcessingPreview:state.preview,inspectionOnly:true})}).mount(host)
    window.postVtkFixture=state
  },casePath)
  return page.locator('#post-vtk-fixture').getByTestId('result-viewport')
}

test('toolbar Results selects one prepared region at a time and exports only on demand', async ({page}) => {
  const scenario = fixture()
  scenario.resultsPreview = true
  // A VTK-only archive has no raw solver time folders.
  scenario.state.workflow.caseStatus = { has_results: false }
  scenario.sceneInventory = {
    case_path: casePath, region:'region0', available_regions:['air', 'plate'],
    boundary_patches:[], snapshots:[], fields_volume:[], fields_boundary:[],
  }
  await install(page, scenario)
  await page.getByRole('button', {name:'results', exact:true}).click()
  const view = page.getByTestId('result-viewport')
  const region = view.getByTitle('OpenFOAM result region')
  await expect(region).toHaveValue('')
  await expect(view.getByTestId('no-results-state')).toHaveText('Select a region')
  await expect(view.getByRole('button', {name:/export VTK/i})).toHaveCount(0)
  for (const name of ['air', 'plate']) {
    scenario.sceneInventory = {
      ...scenario.sceneInventory, region:name, fields_volume:['T'], fields_boundary:['T'],
      boundary_patches:['wall'], snapshots:[{name:name+'_1000',time:1000,static_url:'/results/static/scene/internal.vtu'}],
    }
    await region.selectOption(name)
    await expect(view).toHaveAttribute('data-scene-snapshot', name+'_1000')
    await expect(view.getByTitle('Result field')).toHaveValue('T')
    await expect(view.getByTitle('Result time')).toContainText('t=1000')
    await expect(view.locator('select[title="Result time"]')).toHaveCount(0)
    const refreshed = page.waitForRequest(r => new URL(r.url()).pathname === '/api/results/inventory' && r.method() === 'GET')
    await view.getByRole('button', {name:'Refresh', exact:true}).click()
    expect(new URL((await refreshed).url()).searchParams.get('region')).toBe(name)
  }
  const writes = () => scenario.calls.filter(c=>c.pathname==='/api/results/vtk')
  expect(writes()).toHaveLength(0)
  scenario.failExport = true
  await view.getByRole('button', {name:'Re-export VTK', exact:true}).click()
  await expect(view.getByRole('alert')).toContainText('Export failed')
  expect(writes().map(c=>c.body)).toEqual([{case_path:casePath,force:true,region:'plate'}])
  await expect(region).toHaveValue('plate')
  await expect(view).toHaveAttribute('data-scene-snapshot', 'plate_1000')
  await expect(view.locator('canvas').first()).toBeVisible()
  expectCleanFixture(scenario)
})

test('no display data offers explicit export and marks the initial frame', async ({page}) => {
  const scenario = fixture()
  scenario.resultsPreview = true
  scenario.state.workflow.caseStatus = {has_results:true}
  await install(page,scenario)
  await page.getByRole('button',{name:'results',exact:true}).click()
  const view = page.getByTestId('result-viewport')
  await expect(view.getByTestId('no-results-state')).toHaveText('No VTK preview available.')
  expect(scenario.calls.filter(c=>c.pathname==='/api/results/vtk')).toEqual([])
  scenario.exportInventory = {
    case_path:casePath,region:'region0',available_regions:['region0'],fields_volume:['T'],fields_boundary:['T'],
    boundary_patches:['wall'],snapshots:[0,1].map(time=>({name:'frame_'+time,time,static_url:'/results/static/scene/internal.vtu'})),
  }
  await view.getByRole('button',{name:'Export VTK',exact:true}).click()
  await expect(view.getByTitle('Result time').locator('option:checked')).toContainText('t=1')
  await expect(view.getByTitle('Result time').locator('option').first()).toContainText('t=0 · Initial')
  await expect(view.getByTitle('OpenFOAM result region')).toHaveCount(0)
  expect(scenario.calls.filter(c=>c.pathname==='/api/results/vtk')).toHaveLength(1)
  expectCleanFixture(scenario)
})

test('empty regional preview is scoped to the selected region', async ({ page }) => {
  const scenario = fixture()
  scenario.resultsPreview = true
  scenario.sceneInventory = {
    case_path: casePath, region: 'region0', available_regions: ['region0', 'air', 'plate'],
    boundary_patches: [], snapshots: [], fields_volume: [], fields_boundary: [],
    slices: [], slice_monitors: [], internal_surfaces: [],
  }
  await install(page, scenario)
  const view = await mountInspectionViewer(page)
  const region = view.getByTitle('OpenFOAM result region')
  const empty = view.getByTestId('no-results-state')
  await expect(region).toHaveValue('region0')
  await expect(empty).toHaveText('No preview for this region.')

  scenario.sceneInventory = {
    ...scenario.sceneInventory, region: 'air', fields_volume: ['T'], fields_boundary: ['T'],
    boundary_patches: ['wall'], snapshots: [{ name: 'frame_1', time: 1, static_url: '/results/static/scene/internal.vtu' }],
  }
  await region.selectOption('air')
  await expect(empty).toHaveCount(0)
  await expect(view.getByTitle('Result time')).toContainText('frame_1')
  await expect(region).toHaveValue('air')
  expect(scenario.calls.filter(c => /execute|convert|prepare|results\/vtk$/.test(c.pathname))).toEqual([])
  expectCleanFixture(scenario)
})

test('post-processing spatial references render in VTK and reject a different source',async({page})=>{
  const scenario=fixture();scenario.resultsPreview=true
  scenario.sceneInventory={case_path:casePath,region:'region0',available_regions:['region0'],boundary_patches:['wall'],snapshots:[{name:'frame_1',time:1,static_url:'/results/static/scene/internal.vtu'}],fields_volume:['T','p'],fields_boundary:['T','p'],slices:[],slice_monitors:[],internal_surfaces:[]}
  await install(page,scenario)
  const view = await mountInspectionViewer(page)
  await expect(view).toHaveAttribute('data-sampling-overlay','true')
  await expect(view.getByRole('button',{name:'re-export',exact:true})).toHaveCount(0)
  const refreshed = page.waitForResponse(r => new URL(r.url()).pathname === '/api/results/inventory' && r.request().method() === 'GET')
  await view.getByRole('button',{name:'Refresh',exact:true}).click()
  expect((await refreshed).ok()).toBe(true)
  await expect(view).toHaveAttribute('data-sampling-overlay','true')
  await page.screenshot({path:path.join(evidence,'post-object-vtk.png')})
  await page.evaluate(()=>{postVtkFixture.preview.location={...postVtkFixture.preview.location,kind:'point',origin:[.25,.25,0]}})
  await expect(view).toHaveAttribute('data-sampling-overlay','true')
  const shownReference=await view.locator('canvas').first().screenshot()
  await page.evaluate(()=>{postVtkFixture.preview.location.source_id='cht:historical'})
  await expect(view).toHaveAttribute('data-sampling-overlay','false')
  const hiddenReference=await view.locator('canvas').first().screenshot()
  expect(hiddenReference.equals(shownReference)).toBe(false)
  await expect(view.getByTestId('post-result-location-preview')).toContainText('another result source')
  expect(scenario.calls.filter(c=>/execute|convert|prepare|results\/vtk$/.test(c.pathname))).toEqual([])
  expectCleanFixture(scenario)
})

test('Simulation Plan opens from its upstream module without leaving Project or writing inputs',async({page})=>{
  const scenario=fixture(),requests=[]
  await install(page,scenario)
  await page.context().route('**/api/case/plan/interactive?**',route=>route.fulfill({ json:{
    case_path:casePath,case_revision:initialRevision,plan:{revision:initialRevision,document:emptyPlan()},
    observed:{solver:'fireFoam',patches:[],initial:{model:'fire',values:{},objects:[],sweep:null}},
    catalog:{models:{fire:{en:'Fire & ventilation',zh:'火灾与通风',fields:['ambient_c'],kinds:[]}},
      fields:{ambient_c:{en:'Ambient temperature',zh:'环境温度',unit:'°C'}},objects:{}},
    shared:{revision:initialRevision,design:null},review:{changes:[]},studies:{items:[],available:true}
  }}))
  await page.context().route('**/api/case/guide?**',route=>{
    requests.push(route.request())
    return route.fulfill({contentType:'text/html',body:'<!doctype html><h1>Saved Case setup guide</h1><p>Saved inputs only</p>'})
  })
  await page.getByRole('button',{name:'Project Schematic',exact:true}).click()
  const before=page.url(),link=page.getByRole('button',{name:'Simulation Plan Document',exact:true})
  await expect(page.locator('.schematic-meta').getByRole('link',{name:'Case guide',exact:true})).toHaveCount(0)
  await expect(page.locator('.connection-path[data-source="simulation-plan-out"]')).toHaveCount(1)
  const opening=page.waitForEvent('popup');await link.click();const guide=await opening
  await guide.waitForURL(u=>u.searchParams.get('flow_plan')===casePath)
  await guide.getByLabel('Ambient temperature').fill('25')
  const loaded = await guide.evaluate(() => performance.getEntriesByType('resource').map(entry => new URL(entry.name).pathname))
  expect(loaded).not.toContain('/src/App.vue')
  expect(loaded).not.toContain('/src/components/FlowPreview.vue')
  await guide.getByRole('button',{name:'Review plan'}).click()
  await expect(guide.getByTestId('plan-diff')).toContainText('25 °C')
  await expect(guide.frameLocator('iframe').getByRole('heading',{name:'Saved Case setup guide'})).toBeVisible()
  await expect(page.locator('.schematic-window')).toBeVisible()
  expect(page.url()).toBe(before);expect(requests).toHaveLength(1);expect(requests[0].method()).toBe('GET')
  expect(scenario.calls.filter(call=>call.pathname.endsWith('/execute'))).toEqual([])
  await guide.close();expectCleanFixture(scenario)
})

test('Simulation Plan saves its narrative independently and restores a local draft after reload',async({page})=>{
  const scenario=fixture(),physics=JSON.stringify(scenario.state)
  await install(page,scenario)
  await page.getByRole('button',{name:'Project Schematic',exact:true}).click()
  await page.getByRole('button',{name:'Edit Simulation Plan',exact:true}).click()
  const editor=page.getByRole('dialog',{name:'Edit Simulation Plan',exact:true})
  await expect(editor.getByLabel('Study title',{exact:true})).toBeEnabled()
  await editor.getByLabel('Study title',{exact:true}).fill('Cooling study')
  await editor.getByLabel('Project background',{exact:true}).fill('机柜热点研究')
  await editor.getByRole('button',{name:'Add reference',exact:true}).click()
  await editor.getByLabel('Reference 1 title',{exact:true}).fill('Related Case')
  await editor.getByLabel('Reference 1 relevance',{exact:true}).fill('Compare the inlet arrangement')
  await editor.getByRole('button',{name:'Save plan',exact:true}).click()
  await expect.poll(()=>scenario.planSaves).toBe(1)
  await expect(editor.getByRole('button',{name:'Save plan',exact:true})).toBeDisabled()
  expect(scenario.plans[casePath].document.background).toBe('机柜热点研究')
  expect(JSON.stringify(scenario.state)).toBe(physics)
  await editor.getByLabel('Project background',{exact:true}).fill('Retained local plan')
  await editor.getByRole('button',{name:'Close',exact:true}).click()
  await visitWorkbench(page);await loadNamedCase(page)
  await page.getByRole('button',{name:'Project Schematic',exact:true}).click()
  await page.getByRole('button',{name:'Edit Simulation Plan',exact:true}).click()
  await expect(editor.getByLabel('Project background',{exact:true})).toHaveValue('Retained local plan')
  expect(scenario.plans[casePath].document.background).toBe('机柜热点研究')
  expect(scenario.calls.filter(call=>call.pathname.endsWith('/execute'))).toEqual([])
  expectCleanFixture(scenario)
})

test('Simulation Plan conflict retains the draft and never applies it over the saved document',async({page})=>{
  const scenario=fixture();await install(page,scenario)
  await page.setViewportSize({width:820,height:900})
  await page.getByRole('button',{name:'Project Schematic',exact:true}).click()
  await page.getByRole('button',{name:'Edit Simulation Plan',exact:true}).click()
  const editor=page.getByRole('dialog',{name:'Edit Simulation Plan',exact:true})
  await expect(editor.getByLabel('Project background',{exact:true})).toBeEnabled()
  await editor.getByLabel('Project background',{exact:true}).fill('Retain writer A')
  scenario.plans[casePath]={revision:'f'.repeat(64),status:'authored',updated_at:'',document:{...emptyPlan(),background:'Saved writer B'}}
  await editor.getByRole('button',{name:'Save plan',exact:true}).click()
  await expect(editor.getByRole('alert')).toContainText('changed elsewhere')
  await expect(editor.getByLabel('Project background',{exact:true})).toHaveValue('Retain writer A')
  await expect(editor.getByRole('button',{name:'Save plan',exact:true})).toBeDisabled()
  expect(scenario.plans[casePath].document.background).toBe('Saved writer B')
  await editor.getByRole('button',{name:'Close',exact:true}).click()
  await visitWorkbench(page);await loadNamedCase(page)
  await page.getByRole('button',{name:'Project Schematic',exact:true}).click()
  await page.getByRole('button',{name:'Edit Simulation Plan',exact:true}).click()
  await expect(editor.getByRole('alert')).toContainText('local draft was retained')
  await expect(editor.getByLabel('Project background',{exact:true})).toHaveValue('Retain writer A')
  await editor.getByRole('button',{name:'Load saved version',exact:true}).click()
  await editor.getByRole('button',{name:'Keep draft',exact:true}).click()
  await expect(editor.getByLabel('Project background',{exact:true})).toHaveValue('Retain writer A')
  expect(scenario.calls.filter(call=>call.method==='PUT')).toHaveLength(1)
  expectCleanFixture(scenario)
})

test('Simulation Plan ignores an obsolete Case read and keeps each Case narrative separate',async({page})=>{
  const scenario=fixture(),otherPath=casePath+'_B'
  scenario.cases=[scenario.state,{...structuredClone(scenario.state),case_id:'case-b',case_path:otherPath,name:'Case_B',workflow:{...structuredClone(scenario.state.workflow),caseName:'Case_B',geometry:{...scenario.state.workflow.geometry,case_path:otherPath}}}]
  scenario.plans={[casePath]:{revision:'0'.repeat(64),status:'authored',document:{...emptyPlan(),background:'Plan A'}},[otherPath]:{revision:'1'.repeat(64),status:'authored',document:{...emptyPlan(),background:'Plan B'}}}
  let release,blocked=false
  scenario.planReadGate=async path=>{if(path===casePath&&!blocked){blocked=true;await new Promise(resolve=>release=resolve)}}
  await install(page,scenario)
  await page.getByRole('button',{name:'Project Schematic',exact:true}).click()
  await expect.poll(()=>blocked).toBe(true)
  await chooseCase(page,'Case_B')
  await expect(page.locator('.schematic-window')).toBeVisible()
  await page.getByRole('button',{name:'Edit Simulation Plan',exact:true}).click()
  const editor=page.getByRole('dialog',{name:'Edit Simulation Plan',exact:true})
  await expect(editor.getByLabel('Project background',{exact:true})).toHaveValue('Plan B')
  const oldRead=page.waitForResponse(response=>new URL(response.url()).pathname==='/api/case/plan'&&new URL(response.url()).searchParams.get('case_path')===casePath)
  release();await oldRead
  await expect(editor.getByLabel('Project background',{exact:true})).toHaveValue('Plan B')
  await editor.getByRole('button',{name:'Close',exact:true}).click()
  await chooseCase(page,caseName)
  await expect(page.locator('.schematic-window')).toBeVisible()
  await page.getByRole('button',{name:'Edit Simulation Plan',exact:true}).click()
  await expect(editor.getByLabel('Project background',{exact:true})).toHaveValue('Plan A')
  expect(scenario.calls.filter(call=>call.method==='PUT')).toHaveLength(0)
  expectCleanFixture(scenario)
})

test('Case initialization references reject an obsolete template response without creating a Case',async({page})=>{
  const scenario=stepFixture();scenario.freshCreation=true
  let release,requested=false
  await page.route('**/api/case/guide/references?**',async route=>{
    const preset=new URL(route.request().url()).searchParams.get('preset')
    if(preset==='car-aero-tutorial'){requested=true;await new Promise(resolve=>release=resolve)}
    await route.fulfill({json:{references:[{id:preset,title:preset==='car-aero-tutorial'?'Car reference':'Cooling reference',url:'https://www.openfoam.com/documentation/tutorial-guide',version:'Related release',reason:'Review model differences.'}]}})
  })
  await install(page,scenario)
  await page.getByRole('button',{name:'Templates',exact:true}).click()
  await page.getByTestId('project-template-car-aero-tutorial').click()
  await expect.poll(()=>requested).toBe(true)
  await page.getByTestId('example-case-copy-dialog').getByRole('button',{name:'Cancel',exact:true}).click()
  await page.getByTestId('project-template-datacenter-cooling-tutorial').click()
  const references=page.getByTestId('case-creation-references')
  await expect(references.getByRole('link',{name:/Cooling reference/})).toBeVisible()
  const oldResponse=page.waitForResponse(response=>new URL(response.url()).pathname.endsWith('/guide/references')&&new URL(response.url()).searchParams.get('preset')==='car-aero-tutorial')
  release();await oldResponse;await expect(references.getByRole('link',{name:/Car reference/})).toHaveCount(0)
  await expect(references).toContainText('self-contained HTML guide')
  expect(scenario.createAttempts).toBe(0);expectCleanFixture(scenario)
})

test('module status hover and keyboard details explain evidence without collapsing or starting work',async({page})=>{
  const scenario=fixture();await install(page,scenario)
  const nav=page.getByRole('navigation',{name:'Simulation tree'}),header=nav.getByTestId('workspace-solver')
  const control=nav.getByRole('button',{name:/^Solver status:/}),expanded=await header.getAttribute('aria-expanded')
  await control.hover();await expect(page.getByRole('tooltip')).toContainText('Solver')
  await nav.dispatchEvent('scroll')
  await expect(page.getByRole('tooltip')).toContainText('Solver')
  expect(scenario.calls.filter(row=>row.pathname==='/api/case/status-assessment')).toHaveLength(0)
  await control.focus();await control.press('Enter')
  const panel=page.getByRole('dialog',{name:'Solver status details',exact:true})
  await expect(panel).toBeVisible();await expect(panel).toContainText('Native validation remains separate')
  expect(await header.getAttribute('aria-expanded')).toBe(expanded)
  await page.keyboard.press('Escape');await expect(panel).toHaveCount(0);await expect(control).toBeFocused()
  expect(scenario.calls.filter(row=>row.pathname.endsWith('/execute'))).toHaveLength(0)
  expectCleanFixture(scenario)
})

test('disabled Generate exposes its own prerequisites and keeps module review independent',async({page})=>{
  const scenario=fixture();await install(page,scenario)
  const control=page.getByRole('button',{name:'Why Generate mesh is unavailable',exact:true}),generate=page.getByTestId('mesh-header-generate')
  await expect(generate).toBeDisabled();await control.hover()
  await expect(page.getByRole('tooltip')).toContainText('review generation options')
  await control.click()
  const panel=page.getByRole('dialog',{name:'Mesh status details',exact:true})
  await expect(panel).toContainText('Generate · unavailable');await expect(panel).toContainText('Action prerequisites')
  await panel.getByRole('button',{name:'Review settings',exact:true}).click()
  await expect(panel).toHaveCount(0);await expect(generate).toBeDisabled()
  expect(scenario.calls.filter(row=>row.pathname.endsWith('/execute'))).toHaveLength(0)
  expectCleanFixture(scenario)
})

test('status Ask Codex retains exact evidence and stale advice never clears execution guards',async({page})=>{
  await page.setViewportSize({width:1000,height:600})
  await installMeshAnnotationHost(page)
  const scenario=fixture();await install(page,scenario)
  const nav=page.getByRole('navigation',{name:'Simulation tree'})
  await nav.getByTestId('workspace-solver').hover()
  const status = nav.getByRole('button',{name:/^Solver status:/})
  const more = page.locator('.tree-row-more.floating')
  await expect(more).toBeVisible()
  const a = await more.boundingBox(), b = await status.boundingBox()
  expect(a.x + a.width <= b.x || b.x + b.width <= a.x).toBe(true)
  await status.click()
  const panel=page.getByRole('dialog',{name:'Solver status details',exact:true})
  await panel.getByRole('button',{name:'Ask Codex',exact:true}).click()
  await expect(page.getByTestId('mesh-annotation-reference')).toContainText('Reference ready')
  const request=scenario.suggestions[0]
  expect(request.target.id).toBe('status:solver')
  const captured=await page.evaluate(()=>window.__meshAnnotations)
  expect(captured[0].options.initialComment).toContain('Stage concise status assessment')
  expect(captured[0].options.initialComment.length).toBeLessThanOrEqual(240)
  scenario.statusAdvice={status:'current',base_revision:initialRevision,observation:request.target_context.details,at:1,
    assessment:{summary:'Review the selected version before choosing native files.',findings:[{summary:'Compatibility needs review.',next_step:'Inspect the saved profile.',sources:['system/controlDict']}],limitations:['Advice only.']}}
  await panel.getByRole('button',{name:'Refresh advice',exact:true}).click()
  await expect(panel).toContainText(scenario.statusAdvice.assessment.summary)
  await panel.getByText('Evidence and next steps',{exact:true}).click()
  const bounds=await panel.boundingBox()
  expect(bounds.y).toBeGreaterThanOrEqual(0)
  expect(bounds.y+bounds.height).toBeLessThanOrEqual(601)
  scenario.statusAdvice.status='stale'
  await panel.getByRole('button',{name:'Refresh advice',exact:true}).click()
  await expect(panel).toContainText('This advice is out of date')
  await expect(page.getByTestId('mesh-header-generate')).toBeDisabled()
  expect(scenario.calls.filter(row=>row.pathname.endsWith('/execute'))).toHaveLength(0)
  expectCleanFixture(scenario)
})

test('Mesh header Generate uses the reviewed CAD plan and retains a single background task across navigation and reload',async({page})=>{
  const scenario=fixture();scenario.geometryMesh={previews:[],starts:[],job:null}
  scenario.navigation={registryVersion:2,nodes:[{id:'mesh',children:[{id:'mesh_controls',label:'Mesh controls',semanticKey:'mesh-controls',refs:[]}]}]}
  scenario.state.workflow.geometry={...scenario.state.workflow.geometry,bounds:{min:[0,0,0],max:[1,.5,.5]},
    params:{source:'geometry-studio',studio_revision:'r000001',modules:[{name:'obstacle',body_id:'obstacle',source_kind:'cad',display_name:'Obstacle',stl_url:'/api/mesh-header-test/body.stl'}]}}
  await page.route('**/api/mesh-header-test/body.stl',route=>route.fulfill({contentType:'model/stl',body:'solid test\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid test\n'}))
  await install(page,scenario)
  const header=page.getByTestId('mesh-header-generate'),nav=page.getByRole('navigation',{name:'Simulation tree'})
  await expect(header).toHaveText('Generate');await expect(header).toBeDisabled()
  await expect(header).toHaveAttribute('aria-description',/Select at least one body|preview native inputs/)
  await nav.getByRole('button',{name:'Mesh controls',exact:true}).click()
  const panel=page.getByTestId('geometry-mesh-panel')
  await expect(panel.getByRole('checkbox',{name:'Mesh obstacle obstacle',exact:true})).toBeVisible()
  await panel.getByRole('checkbox',{name:'Mesh obstacle obstacle',exact:true}).check()
  await panel.getByRole('button',{name:'Preview native mesh inputs',exact:true}).click()
  await expect(header).toBeEnabled()
  const levels=panel.getByRole('group',{name:'Background mesh',exact:true})
  await levels.getByRole('button',{name:'Fine',exact:true}).click()
  await expect(header).toBeDisabled()
  await expect(panel.getByLabel('Background cells X',{exact:true})).toHaveValue('30')
  await levels.getByRole('button',{name:'Base',exact:true}).click()
  await expect(panel.getByLabel('Background cells X',{exact:true})).toHaveValue('24')
  await expect(header).toBeDisabled()
  await panel.getByLabel('Refinement',{exact:true}).fill('2')
  await expect(header).toBeDisabled()
  await panel.getByRole('button',{name:'Preview native mesh inputs',exact:true}).click()
  await expect(header).toBeEnabled()
  await nav.getByRole('button',{name:'Mesh',exact:true}).click()
  if(await page.getByTestId('run-execution-section').getAttribute('aria-expanded')!=='true')await page.getByTestId('run-execution-section').click()
  await page.getByTestId('run-execution-node').click()
  await expect(header).toBeEnabled()
  await header.click()
  await expect.poll(()=>scenario.geometryMesh.starts.length).toBe(1)
  expect(scenario.geometryMesh.starts[0]).toMatchObject({case_path:casePath,preview_id:'mesh-preview',expected_revision:initialRevision,confirm:true})
  await expect(nav.getByRole('button',{name:'Mesh',exact:true})).toHaveAttribute('aria-expanded','false')
  await expect(header).toBeDisabled();await expect(header).toHaveAttribute('aria-busy','true')
  await expect(page.getByTestId('properties-heading')).toContainText('Run')
  await visitWorkbench(page);await loadNamedCase(page)
  await expect(header).toHaveAttribute('aria-busy','true')
  for(const width of [380,180]){
    const splitter=await page.getByTestId('properties-splitter').boundingBox()
    await page.mouse.move(splitter.x+splitter.width/2,splitter.y+splitter.height/2);await page.mouse.down()
    await page.mouse.move(width,splitter.y+splitter.height/2,{steps:8});await page.mouse.up()
    await header.scrollIntoViewIfNeeded()
    expect(await header.locator('../..').evaluate(el=>el.scrollWidth<=el.clientWidth+1)).toBe(true)
    const title=await header.locator('../..').locator('.tree-section-title').boundingBox(),button=await header.boundingBox()
    expect(title.x+title.width).toBeLessThanOrEqual(button.x)
  }
  expect(scenario.geometryMesh.starts).toHaveLength(1)
  expect(scenario.calls.some(call=>/\/solver\/(run|prepare)$/.test(call.pathname))).toBe(false)
  expectCleanFixture(scenario)
})

test('Mesh header Generate shares managed preparation confirmation job guards and dirty state',async({page})=>{
  const scenario=meshFixture()
  await install(page,scenario)
  const header=page.getByTestId('mesh-header-generate')
  await expect(header).toBeDisabled();await expect(header).toHaveAttribute('aria-description',/native inputs first/)
  await prepareStep(page)
  await expect(header).toBeEnabled()
  page.once('dialog',dialog=>dialog.dismiss())
  await header.click();await expect(header).toBeEnabled()
  expect(meshWrites(scenario)).toHaveLength(0)
  page.once('dialog',dialog=>dialog.accept())
  await header.press('Enter');await expect.poll(()=>meshWrites(scenario).length).toBe(1)
  await expect(header).toBeDisabled();await expect(header).toHaveAttribute('aria-busy','true')
  finishMesh(scenario,'failed')
  await expect(header).toBeEnabled()
  await page.getByTestId('geometry-parameters-node').click()
  await page.getByLabel('Step height (m)',{exact:true}).fill('0.02')
  await expect(header).toBeDisabled();await expect(header).toHaveAttribute('aria-description',/drafts first/)
  expect(meshWrites(scenario)).toHaveLength(1);expectCleanFixture(scenario)
})

async function surfaceRoleFixture(page,regionModel=null){
  const scenario=fixture()
  if(regionModel)scenario.state.configuration.configuration.region_model=regionModel
  scenario.state.workflow.geometry.params={source:'geometry-studio',studio_revision:'r000001',modules:['car_body','wheel'].map(name=>({
    name,body_id:name,source_kind:'cad',name_origin:'user',display_name:name,faces:[0,1].map(index=>({face_id:`${name}:face:${index}`,
      entity_kind:'cad_face',name_origin:'user',display_name:`Face ${index}`,stl_url:'/api/surface-role-test/face.stl'}))}))}
  await page.route('**/api/surface-role-test/face.stl',route=>route.fulfill({contentType:'model/stl',body:'solid test\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid test\n'}))
  await install(page,scenario)
  return scenario
}
async function openSurfaceRoleDialog(page,body=''){
  const groups=page.getByTestId('surface-candidate-groups')
  let target=groups.getByRole('button',{name:'Other surfaces',exact:true})
  if(body){
    const expand=groups.getByRole('button',{name:'Expand surface group Other surfaces',exact:true})
    if(await expand.count())await expand.click()
    target=groups.getByTestId('surface-candidate-body').filter({hasText:body})
  }
  await target.click({button:'right'})
  await page.getByTestId('geometry-tree-boundary-menu').getByRole('menuitem',{name:'Set boundary roles…',exact:true}).click()
  return page.getByRole('dialog',{name:'Surface boundary roles',exact:true})
}
test('CAD body region assignment stages through common Save and retains the selected object',async({page})=>{
  const region={name:'solid',kind:'solid',material:'Steel',properties:{},physics:['heat_conduction'],body_ids:[],cell_zone:'',geometry_revision:''}
  const scenario=await surfaceRoleFixture(page,{schema_version:1,regions:[region],interfaces:[]})
  const groups=page.getByTestId('surface-candidate-groups')
  const expand=groups.getByRole('button',{name:'Expand surface group Other surfaces',exact:true})
  if(await expand.count())await expand.click()
  await groups.getByTestId('surface-candidate-body').filter({hasText:'car_body'}).click({button:'right'})
  await page.getByTestId('geometry-tree-boundary-menu').getByRole('menuitem',{name:'Assign to solid · solid',exact:true}).click()
  await page.getByTestId('guided-advanced').getByText('Advanced settings', { exact: true }).click()
  const panel=page.getByTestId('region-properties')
  await expect(panel).toBeVisible()
  await expect(panel.getByLabel('CAD body IDs',{exact:true})).toHaveValue('car_body')
  expect(scenario.state.configuration.configuration.region_model.regions[0].body_ids).toEqual([])
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  await page.getByRole('button',{name:'Save',exact:true}).click()
  await expect(page.locator('.save-status')).toHaveText('Saved')
  expect(scenario.state.configuration.configuration.region_model.regions[0].body_ids).toEqual(['car_body'])
  expect(scenario.state.configuration.configuration.region_model.regions[0].geometry_revision).toBe('r000001')
  expect(scenario.calls.filter(call=>/\/solver\/(run|prepare)$|\/mesh\/start$/.test(call.pathname))).toHaveLength(0)
  expectCleanFixture(scenario)
})

test('surface groups and bodies stage scoped roles preserve overrides and save through the canonical configuration',async({page})=>{
  const scenario=await surfaceRoleFixture(page)
  let dialog=await openSurfaceRoleDialog(page,'car_body')
  await expect(dialog.getByTestId('surface-boundary-counts')).toHaveText('2 faces will change · 0 kept')
  await dialog.getByTestId('stage-surface-boundaries').click()
  expect(scenario.calls.filter(call=>call.pathname==='/api/codex-bridge/execute')).toHaveLength(0)
  dialog=await openSurfaceRoleDialog(page)
  await expect(dialog.getByTestId('surface-boundary-counts')).toHaveText('2 faces will change · 2 kept')
  await dialog.getByLabel('Boundary role',{exact:true}).selectOption('outlet')
  await dialog.getByTestId('stage-surface-boundaries').click()
  await page.getByRole('button',{name:'Save',exact:true}).click()
  await expect.poll(()=>scenario.state.configuration.configuration.geometry_boundary_sets?.length).toBe(2)
  await expect(page.locator('.save-status')).toHaveText('Saved')
  const assigned=Object.fromEntries(scenario.state.configuration.configuration.geometry_boundary_sets.flatMap(set=>set.face_ids.map(id=>[id,set.role])))
  expect(assigned).toEqual({'car_body:face:0':'wall','car_body:face:1':'wall','wheel:face:0':'outlet','wheel:face:1':'outlet'})
  expect(scenario.state.configuration.configuration.notes).toEqual(['unchanged'])
  await visitWorkbench(page);await loadNamedCase(page)
  dialog=await openSurfaceRoleDialog(page,'car_body')
  expect(await dialog.getByRole('alert').allTextContents()).toEqual([])
  await expect(dialog.getByTestId('stage-surface-boundaries')).toBeDisabled()
  await dialog.getByLabel('Boundary role',{exact:true}).selectOption('movingWall')
  await dialog.getByLabel('Replace existing surface assignments',{exact:true}).check()
  await dialog.getByTestId('stage-surface-boundaries').click()
  await expect(dialog).not.toBeVisible()
  await page.getByRole('button',{name:'Save',exact:true}).click()
  await expect.poll(()=>scenario.state.configuration.configuration.geometry_boundary_sets.find(set=>set.role==='movingWall')?.face_ids.length).toBe(2)
  expect(scenario.state.configuration.configuration.geometry_boundary_sets.find(set=>set.role==='outlet').face_ids).toEqual(['wheel:face:0','wheel:face:1'])
  expect(scenario.calls.some(call=>/\/mesh\/(start|preview)$|\/solver\/(run|prepare)$|\/solver\/source\/properties$/.test(call.pathname))).toBe(false)
  expectCleanFixture(scenario)
})
test('surface assignment cancel is inert and a geometry revision change blocks the retained selection',async({page})=>{
  const scenario=await surfaceRoleFixture(page)
  let dialog=await openSurfaceRoleDialog(page)
  await dialog.getByRole('button',{name:'Cancel',exact:true}).click()
  await expect(page.locator('.save-status')).not.toBeVisible()
  dialog=await openSurfaceRoleDialog(page)
  const publisher=await page.context().newPage();await publisher.goto(url)
  scenario.geometryActive='r000002'
  await publisher.evaluate(()=>{const channel=new BroadcastChannel('ofw:geometry-revisions:v1');channel.postMessage({type:'geometry-adopted',case_path:'/tmp/ofw-isolated-save-test/Case_A',revision:'r000002'});channel.close()})
  await expect(dialog.getByTestId('stage-surface-boundaries')).toBeDisabled()
  await expect(dialog.getByRole('alert')).toContainText('Geometry changed')
  expect(scenario.calls.filter(call=>call.pathname==='/api/codex-bridge/execute')).toHaveLength(0)
  expect(scenario.state.configuration.configuration.geometry_boundary_sets).toBeUndefined()
  await publisher.close();expectCleanFixture(scenario)
})
test('surface assignment revision conflicts preserve the unsaved role draft',async({page})=>{
  const scenario=await surfaceRoleFixture(page);scenario.reject=true
  const dialog=await openSurfaceRoleDialog(page)
  await dialog.getByTestId('stage-surface-boundaries').click()
  await page.getByRole('button',{name:'Save',exact:true}).click()
  await expect(page.locator('.save-status')).toHaveAttribute('title',/Saved Case inputs changed/)
  const retained=await openSurfaceRoleDialog(page)
  await expect(retained.getByTestId('surface-boundary-counts')).toHaveText('0 faces will change · 4 kept')
  expect(scenario.state.configuration.configuration.geometry_boundary_sets).toBeUndefined()
  expectCleanFixture(scenario)
})

test('compact CAD mesh properties retain full coordinate precision and a single runtime heading across sidebar sizes',async({page})=>{
  const scenario=fixture();scenario.geometryMesh={previews:[]}
  scenario.state.workflow.geometry={...scenario.state.workflow.geometry,bounds:{min:[-.25,-.1,-.1734890634],max:[1.25,.9,.910345]},
    params:{source:'geometry-studio',studio_revision:'r00001',modules:[{name:'obstacle',source_kind:'cad',body_id:'obstacle',display_name:'Obstacle',stl_url:'/api/property-test/obstacle.stl'}]}}
  await page.route('**/api/**/obstacle.stl',route=>route.fulfill({contentType:'model/stl',body:'solid obstacle\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid obstacle\n'}))
  scenario.navigation={registryVersion:2,nodes:[{id:'mesh',children:[{id:'mesh_controls',label:'Mesh controls',semanticKey:'mesh-controls',refs:[]}]}]}
  await page.addInitScript(()=>localStorage.setItem('visioncfd:layout:v3',JSON.stringify({leftWidth:580,leftTopHeight:350})))
  await install(page,scenario)
  await page.getByRole('navigation',{name:'Simulation tree'}).getByRole('button',{name:'Mesh controls',exact:true}).click()
  const properties=page.getByRole('region',{name:'Properties',exact:true}),panel=page.getByTestId('geometry-mesh-panel')
  await expect(properties.getByText('stock OpenFOAM 2306',{exact:true})).toHaveCount(1)
  await expect(panel.getByText('stock OpenFOAM 2306',{exact:true})).toHaveCount(0)
  const heading=page.getByTestId('properties-heading'),runtime=page.getByTestId('properties-version')
  const titleBox = await heading.boundingBox(), versionBox = await runtime.boundingBox()
  expect(versionBox.x + versionBox.width).toBeLessThanOrEqual(titleBox.x + titleBox.width)
  expect(versionBox.x).toBeGreaterThanOrEqual(titleBox.x + titleBox.width / 2)
  const input=panel.getByLabel('Domain min Z',{exact:true})
  const exact=-.1734890634-2*(.910345-(-.1734890634))
  const display=input.locator('..').locator('.property-number-display')
  await expect(display).toHaveText(String(Number(exact.toPrecision(6))))
  expect(await display.evaluate(el=>({size:getComputedStyle(el).fontSize,weight:getComputedStyle(el).fontWeight}))).toEqual({size:'13px',weight:'400'})
  await expect(input).toHaveValue(String(exact))
  await input.focus();await expect(input).toHaveValue(String(exact))
  await panel.getByLabel('Refinement',{exact:true}).focus()
  await expect(panel.getByRole('checkbox',{name:'Mesh obstacle obstacle',exact:true})).toBeVisible()
  await panel.getByRole('checkbox',{name:'Mesh obstacle obstacle',exact:true}).check()
  await panel.getByRole('button',{name:'Preview native mesh inputs',exact:true}).click()
  await expect.poll(()=>scenario.geometryMesh.previews.length).toBe(1)
  expect(scenario.geometryMesh.previews[0].domain_min[2]).toBe(exact)
  await expect(panel.getByRole('button',{name:'Generate and check reviewed mesh',exact:true})).toBeVisible()
  await input.fill('');await expect(input).toHaveValue('');await input.pressSequentially('-2.50')
  expect(Number(await input.inputValue())).toBe(-2.5)
  await panel.getByLabel('Refinement',{exact:true}).focus()
  await expect(panel.getByRole('button',{name:'Generate and check reviewed mesh',exact:true})).toHaveCount(0)
  await page.screenshot({path:path.join(evidence,'properties-compact-mesh-wide.png')})
  for(const width of [380,180]){
    await resizeProperties(page, 400, width)
    expect(await properties.evaluate(el=>el.scrollWidth<=el.clientWidth+1)).toBe(true)
    expect((await input.boundingBox()).width).toBeGreaterThanOrEqual(70)
    if(width===380){
      const row=input.locator('xpath=ancestor::div[contains(@class,"property-row")]')
      const label=await row.locator('.property-label').boundingBox(),value=await row.locator('.property-value').boundingBox()
      expect(Math.abs(label.y+label.height/2-value.y-value.height/2)).toBeLessThanOrEqual(2)
    }
    expect(Number(await input.inputValue())).toBe(-2.5)
    await expect(display).toHaveText('-2.5')
  }
  expect(scenario.calls.filter(call=>call.pathname==='/api/geometry-studio/mesh/start'||call.pathname==='/api/codex-bridge/execute')).toEqual([])
  expectCleanFixture(scenario)
})

function genericThermalFixture() {
  const scenario=fixture()
  const configuration={schema_version:2,solver_profile:thermalPreset.key,parameters:{custom_load:{value:5000,unit:'W',status:'example'}},notes:['Custom CAD teaching inputs']}
  scenario.state.configuration.configuration=configuration
  scenario.state.workflow.configurationDraft=configuration
  scenario.state.workflow.solverConfig={profile:thermalPreset.key,...thermalPreset}
  return scenario
}
async function openRunControls(page) {
  if(await page.getByTestId('run-execution-section').getAttribute('aria-expanded')!=='true')await page.getByTestId('run-execution-section').click()
  await page.getByTestId('run-execution-node').click()
  return page.getByTestId('run-execution-panel')
}
test('Run time controls stay unset until declared and share one guarded save with resources and Numerics',async({page})=>{
  const scenario=genericThermalFixture();await install(page,scenario)
  const panel=await openRunControls(page)
  await expect(panel.getByRole('tab',{name:'Controls',exact:true})).toHaveAttribute('aria-selected','true')
  await expect(panel.getByLabel('endTime',{exact:true})).toHaveValue('')
  await expect(panel.getByLabel('deltaT',{exact:true})).toHaveAttribute('placeholder','Not set')
  await panel.getByLabel('endTime',{exact:true}).fill('0.2')
  await panel.getByLabel('deltaT',{exact:true}).fill('0.002')
  await panel.getByLabel('writeInterval',{exact:true}).fill('0.01')
  await openNumericsFile(page, 'controlDict')
  const numerics=page.getByTestId('run-control-fields')
  await expect(numerics.getByLabel('endTime',{exact:true})).toHaveValue('0.2')
  await numerics.getByLabel('endTime',{exact:true}).fill('0.25')
  await openRunControls(page)
  await expect(panel.getByLabel('endTime',{exact:true})).toHaveValue('0.25')
  await panel.getByRole('tab',{name:'Resources',exact:true}).click()
  await panel.getByLabel('CPU processes',{exact:true}).fill('2')
  await page.getByRole('button',{name:'Save',exact:true}).click()
  await expect(page.locator('.save-status')).toHaveText('Settings saved · files pending')
  const saved=scenario.state.configuration.configuration
  expect(saved.parameters.end_time.value).toBe(.25)
  expect(saved.parameters.delta_t.value).toBe(.002)
  expect(saved.parameters.write_interval.unit).toBe('s')
  expect(saved.parameters.custom_load.value).toBe(5000)
  expect(saved.run_execution.cpu_processes).toBe(2)
  expect(scenario.calls.filter(call=>call.pathname==='/api/codex-bridge/execute')).toHaveLength(2)
  expect(scenario.calls.some(call=>['/api/solver/run','/api/solver/prepare'].includes(call.pathname))).toBe(false)
  await visitWorkbench(page);await loadNamedCase(page);await openRunControls(page)
  await expect(panel.getByLabel('endTime',{exact:true})).toHaveValue('0.25')
  await expect(panel.getByLabel('deltaT',{exact:true})).toHaveValue('0.002')
  expectCleanFixture(scenario)
})
test('invalid Run time input sends no save and a revision conflict preserves the corrected draft',async({page})=>{
  const scenario=genericThermalFixture();scenario.reject=true;await install(page,scenario)
  const panel=await openRunControls(page)
  await panel.getByLabel('deltaT',{exact:true}).fill('-0.01')
  await page.getByRole('button',{name:'Save',exact:true}).click()
  await expect(page.locator('.save-status')).toHaveText('Save failed')
  await expect(panel.getByLabel('deltaT',{exact:true})).toHaveValue('-0.01')
  expect(scenario.calls.filter(call=>call.pathname==='/api/codex-bridge/execute')).toHaveLength(0)
  await panel.getByLabel('deltaT',{exact:true}).fill('0.003')
  await page.getByRole('button',{name:'Save',exact:true}).click()
  await expect(page.locator('.save-status')).toHaveAttribute('title',/Saved Case inputs changed/)
  await expect(panel.getByLabel('deltaT',{exact:true})).toHaveValue('0.003')
  expect(scenario.state.configuration.configuration.parameters.delta_t).toBeUndefined()
  expectCleanFixture(scenario)
})
test('newer Run control edits survive a combined resource save already in flight',async({page})=>{
  const scenario=genericThermalFixture();let release
  scenario.releaseApply=new Promise(resolve=>{release=resolve});await install(page,scenario)
  const panel=await openRunControls(page)
  await panel.getByLabel('endTime',{exact:true}).fill('0.2')
  await panel.getByRole('tab',{name:'Resources',exact:true}).click()
  await panel.getByLabel('CPU processes',{exact:true}).fill('2')
  await page.getByRole('button',{name:'Save',exact:true}).click()
  await expect.poll(()=>scenario.calls.filter(call=>call.pathname==='/api/codex-bridge/execute'&&!call.body.preview).length).toBe(1)
  await panel.getByRole('tab',{name:'Controls',exact:true}).click()
  await panel.getByLabel('endTime',{exact:true}).fill('0.3');release()
  await expect.poll(()=>scenario.state.configuration.configuration.parameters.end_time.value).toBe(.2)
  await panel.getByRole('button',{name:'Advanced settings',exact:true}).click()
  await page.getByRole('tab',{name:'Review & files',exact:true}).click()
  await page.getByText('Versioned configuration JSON',{exact:true}).click()
  const draft=JSON.parse(await page.getByLabel('Configuration JSON',{exact:true}).inputValue())
  expect(draft.parameters.end_time.value).toBe(.3)
  expect(scenario.state.configuration.configuration.run_execution.cpu_processes).toBe(2)
  expect(scenario.calls.filter(call=>call.pathname==='/api/codex-bridge/execute')).toHaveLength(2)
  expectCleanFixture(scenario)
})

test('steady Run controls share iteration limits with the canonical SST editor',async({page})=>{
  const scenario=stepFixture();await install(page,scenario)
  const panel=await openRunControls(page)
  await expect(panel.getByLabel('deltaT',{exact:true})).toHaveCount(0)
  await expect(panel).toContainText('iterations')
  await panel.getByLabel('Maximum iterations',{exact:true}).fill('30')
  await openNumericsFile(page, 'controlDict')
  await expect(page.getByLabel('Maximum SIMPLE iterations',{exact:true})).toHaveValue('30')
  await page.getByLabel('Maximum SIMPLE iterations',{exact:true}).fill('40')
  await openRunControls(page)
  await expect(panel.getByLabel('Maximum iterations',{exact:true})).toHaveValue('40')
  await page.getByRole('button',{name:'Save',exact:true}).click()
  await expect.poll(()=>scenario.state.configuration.configuration.parameters.max_iterations.value).toBe(40)
  expect(scenario.calls.filter(call=>call.body?.action?.kind==='prepare_case')).toEqual([])
  expectCleanFixture(scenario)
})

test('Run is the final execution entry and dictionary controls live only under Numerics', async ({ page }) => {
  const scenario = fixture()
  await page.addInitScript(()=>localStorage.setItem('visioncfd:layout:v3',JSON.stringify({leftWidth:380,leftTopHeight:470})))
  await install(page, scenario)
  const nav = page.getByRole('navigation', {name:'Simulation tree'})
  const solver = nav.locator('[data-tree-section="solver"]')
  await expect(solver.getByRole('button',{name:'Run',exact:true})).toHaveCount(0)
  await expect(solver.getByRole('button',{name:'controlDict',exact:true})).toHaveCount(0)
  const numerics = nav.getByRole('button', { name: 'Configure numerics', exact: true })
  await numerics.click()
  const guided = page.getByTestId('guided-task-panel')
  for (const label of ['Time & output', 'Discretization', 'Solver controls'])
    await expect(guided.getByRole('button', { name: label, exact: true })).toBeVisible()
  for (const label of ['controlDict', 'fvSchemes', 'fvSolution'])
    await expect(guided.getByRole('button', { name: label, exact: true })).toBeHidden()
  const advanced = await openNumerics(page)
  for (const label of ['controlDict', 'fvSchemes', 'fvSolution']) {
    await expect(nav.getByRole('button', { name: label, exact: true })).toHaveCount(0)
    await expect(advanced.getByRole('button', { name: label, exact: true })).toBeVisible()
  }
  const order = await nav.locator('.tree-section').evaluateAll(sections => sections.map(section => ({
    title:section.querySelector(':scope > .tree-group-header, :scope > div > .tree-group-header')?.getAttribute('aria-label'),
    y:section.getBoundingClientRect().top,
  })).filter(section=>section.title).sort((a,b)=>a.y-b.y))
  expect(order.at(-1).title).toBe('Run')
  if(await page.getByTestId('run-execution-section').getAttribute('aria-expanded')!=='true') await page.getByTestId('run-execution-section').click()
  await page.getByTestId('run-execution-node').click()
  await page.getByTestId('run-execution-panel').getByRole('tab',{name:'Resources',exact:true}).click()
  const panel = page.getByTestId('run-execution-panel')
  const bounds=await panel.boundingBox()
  for(const tab of await panel.getByRole('tab').all()) {
    const box=await tab.boundingBox()
    expect(box.x+box.width).toBeLessThanOrEqual(bounds.x+bounds.width+1)
  }
  await expect(panel.getByRole('button',{name:'Run solver',exact:true})).toHaveCount(1)
  await expect(panel.getByText('Forced airflow & porous losses',{exact:true})).not.toBeVisible()
  await panel.getByLabel('CPU processes',{exact:true}).fill('4')
  await panel.getByRole('tab',{name:'Advanced',exact:true}).click()
  await panel.getByLabel('Working directory',{exact:true}).fill('/scratch/teaching')
  await panel.getByRole('tab',{name:'Checks',exact:true}).click()
  await expect(panel.getByText('Not prepared for export',{exact:true})).toBeVisible()
  await panel.getByRole('tab',{name:'Resources',exact:true}).click()
  await expect(panel.getByLabel('CPU processes',{exact:true})).toHaveValue('4')
  await panel.getByLabel('Execution target',{exact:true}).selectOption('hpc')
  await expect(panel.getByRole('button',{name:'Run solver',exact:true})).toBeDisabled()
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute' || ['/api/solver/run','/api/solver/prepare'].includes(call.pathname))).toHaveLength(0)
  expectCleanFixture(scenario)
})

test('Guided setup distinguishes saved evidence and opens the exact native source', async ({ page }) => {
  const scenario = fixture()
  scenario.state.controls = { application: 'fireFoam', delta_t: 0.002 }
  scenario.state.has_mesh = false
  scenario.state.workflow.initial = { uniform_defaults: [{ field: 'T', value: '298' }], regions: [] }
  scenario.state.configuration.configuration.region_model = {
    schema_version: 1, regions: [{ name: 'air', kind: 'fluid', material: '', physics: [], body_ids: [], cell_zone: '', properties: {} }], interfaces: [],
  }
  scenario.navigation = { casePath, nodes: [{
    id: 'physics', children: [{
      id: 'physics:combustion', label: 'Combustion', context: 'solver_physics',
      refs: [{ path: 'constant/combustionProperties', status: 'present', editable: false }],
    }],
  }, {
    id: 'regions_interfaces', label: 'Regions & Interfaces', refs: [],
    sectionEvidence: { required: null, advisorAvailable: true, facts: { application: 'fireFoam' } },
    codexAdvice: { status: 'ready', decision: 'review_regions' },
  }, {
    id: 'numerics', refs: [{ path: 'system/controlDict', status: 'present', editable: true }],
  }] }
  await install(page, scenario)
  const guided = page.getByTestId('guided-task-panel')
  const document = page.getByTestId('guided-document')
  const current = async () => guided.getByRole('button', { name: 'Current', exact: true }).click()
  const close = async () => document.getByRole('button', { name: 'Close', exact: true }).click()

  await page.getByTestId('physics-section').click()
  await expect(guided.getByRole('button', { name: 'Combustion & radiation', exact: true })).toBeVisible()
  await current()
  await expect(document).toContainText('Combustion')
  await document.getByRole('button', { name: /constant\/combustionProperties/ }).click()
  await expect.poll(() => scenario.calls.some(call => call.pathname === '/api/solver/source/file/read'
    && call.body.relative_path === 'constant/combustionProperties')).toBe(true)
  const source = page.getByRole('button', { name: 'Close source editor', exact: true })
  if (await source.isVisible()) await source.click()

  await expect(page.getByTestId('case-section-regions_interfaces')).toHaveCount(0)
  await page.getByLabel('Add section', { exact: true }).click()
  await expect(page.getByText('Codex suggests reviewing whether the setup needs separate regions.')).toBeVisible()
  await page.getByRole('button', { name: 'Regions & Interfaces', exact: true }).click()
  await expect(page.getByTestId('case-section-regions_interfaces')).toBeVisible()
  await current()
  await expect(document).toContainText('No saved mesh.')
  await expect(document).toContainText('Saved region assignment')
  await close()

  await page.getByRole('button', { name: 'Configure numerics', exact: true }).click()
  await current()
  await expect(document).toContainText('Saved revision')
  await expect(document).toContainText('0.002')
  await close()
  const control = (await openNumerics(page)).getByRole('button', { name: 'controlDict', exact: true })
  await control.click({ button: 'right' })
  await expect(page.getByTestId('settings-target-menu').getByRole('button', { name: 'AI suggestion' })).toBeVisible()
  await page.keyboard.press('Escape')

  await page.getByRole('button', { name: 'Configure initial conditions', exact: true }).click()
  await expect(guided.getByRole('button', { name: 'Initialize from an existing solution' })).toBeVisible()
  await current()
  await expect(document).toContainText('Saved intent · 298')
  expect(scenario.calls.filter(call => ['/api/codex-bridge/execute', '/api/solver/run', '/api/solver/prepare'].includes(call.pathname))).toHaveLength(0)
  expectCleanFixture(scenario)
})

test('Project Save uses the shared guarded Case save and reports busy and saved state', async ({ page }) => {
  const scenario = fixture()
  let release
  scenario.releaseApply = new Promise(resolve => { release = resolve })
  await install(page, scenario)
  await selectBundle(page)
  await page.getByRole('button', { name: 'Project Schematic', exact: true }).click()
  const project = page.locator('.schematic-window')
  await expect(project.locator('.save-status')).toHaveText('Unsaved changes')
  await project.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(project.getByRole('button', { name: 'Save', exact: true })).toBeDisabled()
  await expect.poll(() => scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute' && !call.body.preview).length).toBe(1)
  release()
  await expect(project.locator('.save-status')).toHaveText('Saved')
  await expect(project.getByRole('button', { name: 'Save', exact: true })).toBeEnabled()
  expect(scenario.state.configuration.configuration.solver_selection.capability_bundle).toBe('fm-charring-rack')
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute')).toHaveLength(2)
  expect(scenario.calls.some(call => call.pathname === '/api/case/export')).toBe(false)
  expectCleanFixture(scenario)
})

test('Project Save keeps conflicts visible and lets users review the original dirty inputs', async ({ page }) => {
  const scenario = fixture(); scenario.reject = true
  await install(page, scenario)
  await selectBundle(page)
  await page.getByRole('button', { name: 'Project Schematic', exact: true }).click()
  const project = page.locator('.schematic-window')
  await project.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(project.locator('.save-status')).toHaveText('Save failed')
  await expect(project.locator('.save-status')).toHaveAttribute('title', /Saved Case inputs changed/)
  await project.getByRole('button', { name: 'Review unsaved changes', exact: true }).click()
  await expect(page.getByRole('dialog', { name: 'Unsaved changes details' })).toBeVisible()
  await page.getByRole('dialog', { name: 'Unsaved changes details' }).getByRole('button', { name: 'Close', exact: true }).click()
  await expect(page.getByLabel('Atomic physics package')).toHaveValue('fm-charring-rack')
  expect(scenario.state.configuration.configuration.solver_selection).toBeUndefined()
  expectCleanFixture(scenario)
})

async function installCartons(page, scenario) {
  scenario.state.workflow.geometry.params = {source:'geometry-studio',studio_revision:'r000001',modules:
    ['carton_lower_left','carton_lower_right'].map((name,index) => ({name,entity_id:name,body_id:name,display_name:name,
      source_id:'cartons',source_provider:'build123d',role:'Solid',bbox_min:[index*2,0,0],bbox_max:[index*2+1,1,1],
      faces:[{face_id:name+':surface',entity_kind:'cad_face',display_name:'Outer face '+index,name_origin:'user',stl_url:'/api/tree-test/'+index+'.stl'}]}))}
  for(const index of [0,1]) await page.route('**/api/tree-test/'+index+'.stl', route => route.fulfill({contentType:'model/stl',body:
    `solid test\nfacet normal 0 0 1\nouter loop\nvertex ${index*2} 0 0\nvertex ${index*2+1} 0 0\nvertex ${index*2} 1 0\nendloop\nendfacet\nendsolid test\n`}))
  await install(page, scenario)
}

async function selectSprinklerBeforeBinding(page, scenario) {
  scenario.state.workflow.solverConfig = { ...preset, profile: preset.key }
  await installCartons(page, scenario)
  let release
  const waiting = []
  const gate = new Promise(resolve => { release = resolve })
  await page.route('**/api/codex-bridge/binding?*', async route => {
    if (new URL(route.request().url()).searchParams.get('case_path') !== casePath) return route.fallback()
    waiting.push(route.request())
    await gate
    return scenario.denyBinding ? route.fulfill({ status: 403, json: { detail: 'Denied' } }) : route.fulfill({ json: scenario.state })
  })
  // Keep the first identity poll pending while the tree is already interactive.
  await visitWorkbench(page)
  await expect.poll(() => waiting.length).toBe(1)
  await page.getByTestId('geometry-add-capability').click()
  await page.getByRole('menuitem', { name: 'Add draft sprinkler…' }).click()
  await expect.poll(() => waiting.length).toBe(2)
  expect(scenario.calls.some(call => call.pathname.endsWith('/configuration'))).toBe(false)
  return async () => {
    release()
    await Promise.all(waiting.map(async request => (await request.response()).finished()))
  }
}

test('A first-click sprinkler waits for the current Case identity before opening the editor', async ({ page }) => {
  const scenario = fixture()
  const release = await selectSprinklerBeforeBinding(page, scenario)
  await release()
  const editor = page.getByRole('dialog', { name: 'Engineering configuration' })
  await expect(editor.getByRole('spinbutton', { name: 'Sprinkler_1 X (m)' })).toBeFocused()
  expect(scenario.calls.filter(call => call.pathname.endsWith('/configuration')).map(call => call.pathname))
    .toEqual(['/api/codex-bridge/cases/case-a/configuration'])
  expect(scenario.calls.some(call => call.pathname === '/api/codex-bridge/execute')).toBe(false)
  expectCleanFixture(scenario)
})

test('A denied sprinkler binding keeps the editor closed and offers connection guidance', async ({ page }) => {
  const scenario = fixture()
  const release = await selectSprinklerBeforeBinding(page, scenario)
  scenario.denyBinding = true
  await release()
  await expect(page.locator('.case-feedback')).toContainText('Workbench could not verify the Case identity.')
  await expect(page.getByRole('dialog', { name: 'Engineering configuration' })).not.toBeVisible()
  expect(scenario.calls.some(call => call.pathname.endsWith('/configuration') || call.pathname === '/api/codex-bridge/execute')).toBe(false)
  expectCleanFixture(scenario)
})

test('A late sprinkler binding cannot open an editor after switching Cases', async ({ page }) => {
  const scenario = fixture(), other = structuredClone(scenario.state)
  other.case_id = 'case-b'; other.case_path = casePath + '_B'; other.name = 'Case B'
  other.workflow.caseName = other.name; other.workflow.geometry.case_path = other.case_path
  scenario.cases = [scenario.state, other]
  const release = await selectSprinklerBeforeBinding(page, scenario)
  await loadNamedCase(page, other.name)
  await release()
  await expect(page).toHaveTitle(/Case B/)
  await expect(page.getByRole('button', { name: 'Check', exact: true })).toBeEnabled()
  await expect(page.getByRole('dialog', { name: 'Engineering configuration' })).not.toBeVisible()
  expect(scenario.calls.some(call => call.pathname.endsWith('/configuration') || call.pathname === '/api/codex-bridge/execute')).toBe(false)
  expectCleanFixture(scenario)
})

test('FM cartons keep sprinkler position and deletion in the reviewed draft', async ({ page }) => {
  const scenario = fixture()
  const removedRevision = 'c'.repeat(64)
  scenario.configurationRevisions = [nextRevision, removedRevision]
  scenario.state.workflow.solverConfig = { profile: preset.key, application: preset.application, openfoam_version: preset.openfoam_version }
  await installCartons(page, scenario)
  const writes = () => scenario.calls.filter(row => row.pathname === '/api/codex-bridge/execute').map(row => row.body)
  await page.route('**/api/solver/suppression/capabilities?*', route => {
    const request = route.request()
    expect(request.method()).toBe('GET')
    expect(new URL(request.url()).searchParams.get('case_path')).toBe(casePath)
    return route.fulfill({ json: { case_path: casePath, gas_cloud_coupling: true, rti_prediction: true,
      rti_runtime_model: true, closed_loop_activation: true, surface_film: { ready: false } } })
  })
  await page.getByTestId('geometry-add-capability').click()
  await page.getByRole('menuitem', {name:'Add draft sprinkler…'}).click()
  const dialog = page.getByRole('dialog', { name: 'Engineering configuration' })
  const axis = name => dialog.getByRole('spinbutton', { name: 'Sprinkler_1 ' + name + ' (m)' })
  const preview = dialog.getByRole('button', { name: 'Preview changes' })
  const save = dialog.getByRole('button', { name: 'Save configuration', exact: true })
  await expect(axis('X')).toBeFocused()
  await expect(axis('Y')).toHaveValue('')
  await axis('X').fill('0.4')
  await expect(preview).toBeDisabled()
  await axis('Y').fill('0')
  await axis('Z').fill('1.5')
  expect(writes()).toHaveLength(0)
  await preview.click()
  await expect(save).toBeEnabled()
  const head = writes()[0].action.configuration.sprinklers[0]
  expect(head.parameters.position).toMatchObject({ value: [0.4, 0, 1.5], unit: 'm', status: 'user' })
  expect(head.parameters.mass_flow).toMatchObject({ value: null, status: 'unknown' })
  await save.click()
  await expect.poll(() => scenario.state.workflow.configurationDraft.sprinklers).toEqual([head])
  expect(scenario.state.revision).toBe(nextRevision)
  await expect(save).toBeDisabled()
  await dialog.getByRole('button', { name: 'Close engineering draft' }).click()
  await visitWorkbench(page)
  await loadNamedCase(page)
  await page.getByTestId('geometry-sprinklers-node').click()
  const row = page.getByTestId('draft-sprinkler-row')
  await expect(row).toHaveAttribute('title', /Draft marker/)
  await row.click()
  const panel = page.getByTestId('managed-device-drafts')
  await panel.getByRole('button', { name: 'Locate' }).click()
  await expect(page.getByTestId('geometry-three-canvas')).toHaveAttribute('data-selected-engineering-id', head.object_id)
  await panel.getByRole('button', { name: 'Edit position' }).click()
  await expect(axis('X')).toBeFocused()
  await expect(axis('X')).toHaveValue('0.4')
  await dialog.getByRole('button', { name: 'Remove Sprinkler_1' }).click()
  await expect(axis('X')).toHaveCount(0)
  expect(writes()).toHaveLength(2)
  await preview.click()
  await expect(save).toBeEnabled()
  expect(writes()[2].action.configuration.sprinklers).toEqual([])
  expect(scenario.state.workflow.configurationDraft.sprinklers).toHaveLength(1)
  await save.click()
  await expect.poll(() => scenario.state.workflow.configurationDraft.sprinklers).toEqual([])
  expect(scenario.state.revision).toBe(removedRevision)
  await expect(row).toHaveCount(0)
  expect(writes().map(row => row.expected_revision)).toEqual([initialRevision, initialRevision, nextRevision, nextRevision])
  expect(writes().map(row => row.preview)).toEqual([true, false, true, false])
  expect(writes().every(row => row.action.kind === 'save_case_configuration')).toBe(true)
  expectCleanFixture(scenario)
})

test('Geometry tree source body and face clicks highlight without opening the engineering editor', async ({ page }) => {
  const scenario = fixture()
  await installCartons(page, scenario)
  const source = page.getByTestId('geometry-source-node').first()
  const expand = source.getByRole('button', {name:/^Expand source /})
  if(await expand.count()) await expand.click()
  await expect(page.getByTestId('geometry-body-node')).toHaveCount(2)
  await page.getByRole('button',{name:'mesh',exact:true}).click()
  const writes = scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute').length
  for(const name of ['carton_lower_left','carton_lower_right']) {
    await page.getByTestId('geometry-body-node').getByRole('button',{name,exact:true}).click()
    await expect(page.getByTestId('geometry-three-canvas')).toBeVisible()
    await expect(page.getByTestId('geometry-three-canvas')).toHaveAttribute('data-selected-body-id',name)
    await expect(page.getByRole('dialog',{name:'Engineering configuration'})).not.toBeVisible()
  }
  const right=page.getByTestId('geometry-body-node').filter({has:page.getByRole('button',{name:'carton_lower_right',exact:true})})
  await right.getByRole('button',{name:'Expand body carton_lower_right'}).click()
  await right.getByRole('button',{name:'Outer face 1',exact:true}).click()
  await expect(page.getByTestId('geometry-three-canvas')).toHaveAttribute('data-highlight-patch-ids','carton_lower_right:surface')
  await source.locator('> div').first().locator('button').nth(1).click()
  await expect(page.getByTestId('geometry-three-canvas')).toHaveAttribute('data-highlight-patch-ids',/carton_lower_left:surface.*carton_lower_right:surface/)
  await expect(page.getByRole('dialog',{name:'Engineering configuration'})).not.toBeVisible()
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute')).toHaveLength(writes)
  await page.getByTestId('geometry-parameters-node').click()
  await expect(page.getByRole('dialog',{name:'Engineering configuration'})).toBeVisible()
  expectCleanFixture(scenario)
})

test('Engineering property pages preserve one draft and expose only top-level status symbols', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 })
  const scenario = inletFixture()
  await install(page, scenario)
  await page.locator('.edit-menu summary').click()
  await page.locator('.edit-menu').getByRole('button', { name: 'Advanced settings', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Engineering configuration', exact: true })
  const writes = () => scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute')
  const before = writes().length
  await dialog.getByRole('spinbutton', { name: /^Cells X/ }).fill('48')
  await dialog.getByRole('tab', { name: 'Boundaries', exact: true }).click()
  await dialog.getByRole('spinbutton', { name: /^Initial velocity Y/ }).fill('0.01')
  await dialog.getByRole('tab', { name: 'Numerics', exact: true }).click()
  await dialog.getByRole('spinbutton', { name: /^End time/ }).fill('0.08')
  await dialog.getByRole('tab', { name: 'Model & mesh', exact: true }).click()
  await expect(dialog.getByRole('spinbutton', { name: /^Cells X/ })).toHaveValue('48')
  await dialog.getByRole('tab', { name: 'Review & files', exact: true }).click()
  await dialog.getByText('Versioned configuration JSON', { exact: true }).click()
  const draft = JSON.parse(await dialog.getByRole('textbox', { name: 'Configuration JSON' }).inputValue())
  expect(draft.parameters.mesh_cells.value[0]).toBe(48)
  expect(draft.parameters.initial_velocity.value[1]).toBe(0.01)
  expect(draft.parameters.end_time.value).toBe(0.08)
  expect(writes()).toHaveLength(before)
  await expect(dialog.getByRole('button', { name: 'Preview changes', exact: true })).toBeInViewport()
  const focused = dialog.getByRole('tab', { name: 'Review & files', exact: true })
  await focused.focus(); await page.keyboard.press('Home')
  await expect(dialog.getByRole('tab', { name: 'Model & mesh', exact: true })).toHaveAttribute('aria-selected', 'true')
  await page.getByRole('button', { name: 'Close engineering draft' }).click()
  const nav = page.getByRole('navigation', { name: 'Simulation tree' })
  await expect(nav.locator('.tree-group-header [data-tree-status]').first()).toBeVisible()
  await expect(nav.locator('[data-tree-section] [data-tree-status]')).toHaveCount(0)
  await expect(nav.locator('.tree-attention-dot')).toHaveCount(0)
})

test('Case project description restores tutorial layout while preserving local layout edits', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const scenario = fixture()
  scenario.state.workflow.solverConfig = { profile: 'simpleFoam-v2206', application: 'simpleFoam' }
  scenario.state.workflow.geometry.params.geometry_parameters = [{ name: 'source.body_length', value: 4.5, unit: 'm', declared: true }]
  scenario.state.workflow.projectDescription = { status: 'available', schema_version: 1, tutorial_id: 'car-aero-tutorial', title: 'Car aerodynamics study',
    summary: 'Manual design variants; no computed drag.', assumptions: ['No solver run.'], sources: [],
    steps: [{ title: 'Inspect car shape', node: 'geometry_parameters', description: 'Review declared dimensions.' }],
    layout: { positions: { geometry: [12, 8], parameters: [12, 45], simplefoam: [47, 8], report: [82, 8] }, collapsed: {}, visibleSystems: ['geometry', 'parameters', 'simplefoam', 'report'],
      connections: [{ source: 'geometry-out', target: 'simplefoam-geometry-in' }, { source: 'parameters-out', target: 'simplefoam-parameters-in' }, { source: 'simplefoam-results-out', target: 'report-results-in' }] } }
  await install(page, scenario)
  await page.getByRole('button', { name: 'Project Schematic', exact: true }).click()
  await expect(page.locator('.system-card')).toHaveCount(5)
  await expect(page.locator('.connection-path')).toHaveCount(4)
  await expect(page.locator('[data-system="geometry"]')).toHaveAttribute('style', /left: 12%/)
  await expect(page.getByTestId('project-tutorial-guide')).toContainText('Manual design variants')
  await page.locator('.connection-path').first().dispatchEvent('click')
  await page.getByRole('button', { name: 'Delete connection', exact: true }).click()
  await expect(page.locator('.connection-path')).toHaveCount(3)
  await visitWorkbench(page); await loadNamedCase(page)
  await page.getByRole('button', { name: 'Project Schematic', exact: true }).click()
  await expect(page.locator('.connection-path')).toHaveCount(3)
  await expect(page.locator('[data-system="geometry"]')).toHaveAttribute('style', /left: 12%/)
  expectCleanFixture(scenario)
})

test.beforeAll(async () => {
  server = await createServer({ configFile: path.join(root, 'vite.config.js'), root, envFile: false,
    plugins: [{ name: 'isolated-case-api', configResolved(config) { config.server.proxy = undefined } }],
    cacheDir: viteCache, server: { host: '127.0.0.1', port: 0, proxy: null, watch: null } })
  await server.listen()
  url = `http://127.0.0.1:${server.httpServer.address().port}/`
})
test.afterAll(async () => { await server?.close(); rmSync(viteCache, { recursive: true, force: true }) })

function fixture() {
  const configuration = { schema_version: 2, solver_profile: preset.key, notes: ['unchanged'] }
  const state = { case_id: 'case-a', case_path: casePath, name: caseName, revision: initialRevision,
    host: 'isolated-linux', workspace_id: 'isolated-workspace', controls: {}, case_status: {},
    workflow: { caseName, geometry: { case_path: casePath, case_name: caseName, success: true,
      mesh_kind: 'snappyHexMesh', domain: [10, 7, 3], params: { source: 'openscad', modules: [] } },
      configurationDraft: configuration, solverConfig: null },
    configuration: { schema_version: 1, configuration, stage: 'configuration_draft' } }
  return { state, calls: [], reject: false, releaseApply: null, pageErrors: [], unmocked: [], createAttempts: 0 }
}

async function visitWorkbench(page, href) {
  if (href) await page.goto(href)
  else await page.reload()
  // Document load can precede the asynchronous workspace bundle on a cold Vite server.
  await page.locator('#app > div').first().waitFor({ state: 'attached', timeout: 30_000 })
}

async function install(page, scenario) {
  const observe = target => {
    target.on('console', msg => { if (msg.type() === 'error') {
      console.error('Isolated console:', msg.text())
      if (/^(Vue error|createApp failed|Unhandled promise rejection)/.test(msg.text())) scenario.pageErrors.push(msg.text())
    } })
    target.on('response', response => { if (response.status() >= 400 && !response.url().includes('/api/')) console.error('Isolated resource:', response.status(), response.url()) })
    target.on('pageerror', error => { scenario.pageErrors.push(error.message); console.error('Isolated page error:', error.message) })
  }
  observe(page)
  page.context().on('page', observe)
  await page.context().route('**/api/**', async route => {
    const request = route.request(), pathname = new URL(request.url()).pathname
    scenario.calls.push({ method: request.method(), pathname, body: request.headers()['content-type']?.includes('multipart/')?null:request.postDataJSON?.(), rawBody: request.postData() })
    if (scenario.reportTree && pathname.startsWith('/api/results/')) {
      ;(scenario.reportResultReads ||= []).push({ pageUrl: request.frame().url(), pathname })
    }
    const json = (body, status = 200) => route.fulfill({ status, json: body })
    if(pathname==='/api/systems/external-tools' && request.method()==='GET')return json({revision:initialRevision,host:'fixture',detected:[],profiles:[]})
    if(pathname==='/api/systems/templates' && request.method()==='GET')return json({templates:[]})
    if(pathname==='/api/systems/project'){
      scenario.systems ||= {document:{schema_version:1,plugins:[],instances:[],links:[],positions:{},artifacts:[]},revision:'0'.repeat(64),input_revision:scenario.state.revision,artifact_states:{}}
      if(request.method()==='GET')return json({project:scenario.systems})
      if(scenario.systemSaveGate)await scenario.systemSaveGate
      if(scenario.systemConflict)return json({detail:'Systems changed elsewhere. Draft retained.'},409)
      scenario.systems={...scenario.systems,document:request.postDataJSON().document,revision:String((scenario.systemSaves || 0)+1).padStart(64,'0')};scenario.systemSaves=(scenario.systemSaves || 0)+1
      return json(scenario.systems)
    }
    if(pathname==='/api/case/status-assessment')return json(scenario.statusAdvice || {status:'absent',assessment:null})
    if(pathname==='/api/results/catalog'){
      const empty={id:'case',label:'Saved Case',current:true,relative:'',application:'fireFoam',axis:'Native time / step',times:[],fields:[],regions:[],patches:[],objects:[],tables:[],artifacts:[],logs:[],unresolved:[],truncated:false,mesh_bases:{'':''}}
      return json({schema_version:1,input_revision:scenario.state.revision,location_review:scenario.locationReview || null,plan:scenario.postPlan || {revision:'0'.repeat(64),document:{schema_version:1,locations:[],quantities:[],scenes:[]}},sources:scenario.postSources || [empty]})
    }
    if(pathname==='/api/results/table')return json({source_id:'cht:thermal',axis:'Iteration',table:{id:'flux',path:'postProcessing/air/flux_air/0/wallHeatFlux.dat'},series:[{name:'air_to_plate · min',samples:3,points:[[0,-1],[500,-2],[1000,-3]]},{name:'air_to_plate · integral',samples:3,points:[[0,0],[500,-.12],[1000,.12]]}],unit:'Unspecified in native table; review dimensions',tail_only:false,omitted_or_invalid_rows:0})
    if(pathname==='/api/results/section' && scenario.postPlan) {
      const params = new URL(request.url()).searchParams
      const location = scenario.postPlan.document.locations.find(l=>l.id===params.get('location_id'))
      expect(request.method()).toBe('GET')
      expect(params.get('document_revision')).toBe(scenario.postPlan.revision)
      expect(params.get('input_revision')).toBe(initialRevision)
      return json({location,document_revision:scenario.postPlan.revision,input_revision:initialRevision,
        dictionary:'point (0.15 0 0);',sample:{field:'0.04/U',cells:24,area_m2:.0004,normal_u_m_s:.02,flow_l_min:.48}})
    }
    if(pathname==='/api/results/evidence')return json({source_id:'cht:thermal',path:new URL(request.url()).searchParams.get('path'),text:'FoamFile { class volScalarField; object T; } dimensions [0 0 0 1 0 0 0];',read_only:true})
    if(pathname==='/api/results/definitions'){
      if(request.method()==='GET')return json({...scenario.postPlan || {revision:'0'.repeat(64),document:{schema_version:1,locations:[],quantities:[],scenes:[]}},input_revision:scenario.state.revision,location_review:scenario.locationReview || null,metric_review:scenario.metricReview || null})
      const body=request.postDataJSON()
      ;(scenario.postWrites ||= []).push(body)
      if(scenario.postConflict)return json({detail:'Definitions changed elsewhere. Local edits are retained.'},409)
      if(body.preview)return json({status:'validated',document:body.document,native_files_changed:false})
      for(const row of body.document.quantities)body.document.quantities[body.document.quantities.indexOf(row)]=Object.fromEntries(Object.entries(row).reverse())
      scenario.postPlan={revision:'c'.repeat(64),document:body.document,input_revision:scenario.state.revision}
      return json({...scenario.postPlan,native_files_changed:false})
    }
    if(pathname==='/api/results/scenes'){
      const body=request.postDataJSON();(scenario.sceneWrites ||= []).push(body)
      if(scenario.sceneConflict)return json({detail:'Saved definitions changed. Your scene draft is retained.'},409)
      const document=structuredClone(scenario.postPlan?.document || {schema_version:1,locations:[],quantities:[],scenes:[]})
      document.scenes=document.scenes.filter(row=>row.id!==(body.scene?.id || body.remove_id))
      if(body.scene)document.scenes.push(body.scene)
      scenario.postPlan={document,revision:String(scenario.sceneWrites.length).padStart(64,'0'),input_revision:scenario.state.revision}
      return json({...scenario.postPlan,native_files_changed:false})
    }
    if(pathname==='/api/results/inventory')return scenario.sceneInventory?json(scenario.sceneInventory):json({detail:'No prepared VTK output. Use Export explicitly.'},409)
    if(pathname==='/api/results/static/scene/boundary/wall.vtp')return route.fulfill({contentType:'application/xml',body:scenario.sceneVtp || sceneVtp})
    if(pathname==='/api/results/static/scene/boundary/empty.vtp')return route.fulfill({contentType:'application/xml',body:sceneEmptyVtp})
    if (pathname === '/api/case/diagrams') {
      const body=request.method()==='POST'?request.postDataJSON():null
      const path=body?.case_path || new URL(request.url()).searchParams.get('case_path')
      const records=scenario.diagrams ||= {}
      const value=records[path] ||= {document_revision:'0'.repeat(64),registered:true,bundle:null,review:null,
        views:[{id:'engineering_plan',title:'Engineering plan',purpose:'Setup review',status:'not_generated'},
          {id:'spatial_overview',title:'Spatial overview',purpose:'Project explanation',status:'not_generated'}]}
      if(!body)return json(value)
      if(scenario.diagramConflict || body.command.document_revision!==value.document_revision)return json({detail:'Diagram delivery changed; reload its current revision.'},409)
      ;(scenario.diagramWrites ||= []).push(body)
      value.document_revision=String(scenario.diagramWrites.length).padStart(64,'0')
      value.bundle='a'.repeat(32)
      if(body.command.mode==='review')value.review={reviewer:body.command.reviewer}
      for(const view of value.views)view.status=body.command.mode==='review'?'reviewed':'needs_review'
      return json({status:'diagram_'+body.command.mode,case_inputs_changed:false,documentation:value})
    }
    if (pathname === '/api/solver/runtime-catalog' && request.method() === 'GET') {
      const path = new URL(request.url()).searchParams.get('case_path')
      const state = (scenario.cases || [scenario.state]).find(row => row.case_path === path)
      expect(state).toBeTruthy()
      return json({case_path:path,requested_case_path:path,environment_revision:'environment-0',application:state.workflow?.solverConfig?.application || 'fireFoam',runtime:null,solvers:[],status:'unbound',execution_verified:false,reason:'Save a stock Project environment binding first.'})
    }
    if (pathname === '/api/case/environment' && request.method()==='GET') return json({...scenario.projectRuntime,revision:'environment-0',case_revision:scenario.state.revision,status:'unbound',record:null,application:scenario.workflow?.solverConfig?.application || 'fireFoam',inventory:{runtimes:[]},catalog:{versions:['v2206','v2306','v2406','v2506','v2606'],capabilities:[],knowledge:[]}})
    if (pathname === '/api/case/plan/cases') return json({cases:[{name:caseName,case_id:scenario.state.case_id}]})
    if (pathname === '/api/case/plan') {
      const body = request.method() === 'PUT' ? request.postDataJSON() : null
      const path = body?.case_path || new URL(request.url()).searchParams.get('case_path')
      const plans = scenario.plans ||= {}
      const current = plans[path] ||= { revision: '0'.repeat(64), status: 'empty', updated_at: '', document: emptyPlan() }
      if (!body) {
        if (scenario.planReadGate) await scenario.planReadGate(path)
        return json(current)
      }
      if (scenario.planSaveGate) await scenario.planSaveGate(path)
      if (scenario.planConflict || current.revision !== body.expected_revision) return json({ detail: 'Simulation Plan changed elsewhere. Keep this draft and review the saved version.' }, 409)
      plans[path] = { revision: String((scenario.planSaves ||= 0) + 1).padStart(64, '0'), status: 'authored', updated_at: '2026-10-29T00:00:00+00:00', document: body.document }
      scenario.planSaves++
      if(scenario.diagrams?.[path]?.bundle)scenario.diagrams[path].views[0].status='stale'
      return json(plans[path])
    }
    if (pathname === '/api/health') return json({ status: 'ok' })
    if (pathname === '/api/geometry-studio/current') return json({ revision: scenario.geometryActive ?? scenario.state.workflow.geometry?.params?.studio_revision ?? null })
    if (pathname === '/api/solver/navigation') {
      const casePath = new URL(request.url()).searchParams.get('case_path')
      return json({ casePath, registryVersion: 2, nodes: [], ...scenario.navigation })
    }
    if (pathname === '/api/solver/validation-status') return json({export_ready:false,reason:'No native preparation recorded.'})
    if (pathname === '/api/solver/physical-model-status') return json({materials:[],pyrolysis:{zones:[]},runtime:{validated:false}})
    if (pathname === '/api/codex-bridge/suggestions') {
      if (request.method() === 'GET') return json({ requests: (scenario.suggestions || []).filter(row => !row.reference_only && row.case_id === new URL(request.url()).searchParams.get('case_id')).filter(row => new URL(request.url()).searchParams.get('include_closed') === 'true' || !['cancelled', 'archived'].includes(row.status)) })
      const payload = request.postDataJSON()
      if (scenario.suggestionCreateGate) await scenario.suggestionCreateGate
      if (scenario.suggestionCreateFailure) return json({ detail: { message: 'Temporary request storage unavailable' } }, 503)
      const prior = scenario.suggestions?.find(row => row.suggestion_request_id === payload.suggestion_request_id)
      if (prior) return JSON.stringify(payload) === scenario.suggestionCreationBodies[payload.suggestion_request_id] ? json(prior) : json({ detail: { message: 'Request identity content differs' } }, 409)
      const configuration = scenario.state.configuration.configuration || {}
      const mesh = payload.target.kind === 'mesh'
      const supportedProfile = !payload.reference_only && ['pimpleFoam-v2206', 'buoyantPimpleFoam-v2206'].includes(configuration.solver_profile)
      const settings = !supportedProfile ? [] : mesh ? ['xyz'].flatMap(axes => [...axes].map((axis, i) => ({ key: `mesh.cells_${axis}`, value: configuration.parameters.mesh_cells.value[i], unit: 'cells' })))
        : payload.target.kind === 'solver' ? ['delta_t', 'end_time', 'write_interval'].map(key => ({ key: `solver.${key}`, value: configuration.parameters[key].value, unit: 's' })) : []
      const row = { ...payload, settings, case_name: scenario.state.name, case_path: scenario.state.case_path,
        status: payload.reference_only ? 'reference' : 'pending', created_at: Date.now(), stale: false, apply_supported: Boolean(settings.length) && !payload.draft_dirty && !payload.source_dirty,
        native_impact: 'Header Save persists settings and reviews native files. Mesh and solver require separate actions.', proposal: null, proposal_digest: null }
      if (!payload.reference_only && payload.target.id === 'solver_physics') {
        row.apply_supported = false
        row.reference = 'WB-'+Buffer.from(payload.suggestion_request_id.replaceAll('-',''),'hex').toString('base64url')
        row.solver_review = { decision: payload.target_context.details.decision, decision_hash: 'd'.repeat(64), review: null, review_digest: null, acceptance: null }
      }
      scenario.suggestions = [row, ...(scenario.suggestions || [])]
      scenario.suggestionCreationBodies ||= {}
      scenario.suggestionCreationBodies[payload.suggestion_request_id] = JSON.stringify(payload)
      if (scenario.suggestionLoseResponse) { scenario.suggestionLoseResponse = false; return route.abort('failed') }
      return json(row)
    }
    if (/\/api\/codex-bridge\/suggestions\/[^/]+/.test(pathname)) {
      const id = pathname.split('/')[4], row = scenario.suggestions?.find(row => row.suggestion_request_id === id)
      if (!row) return json({ detail: { message: 'request missing' } }, 404)
      if (pathname.endsWith('/generate')) {
        stageMockProposal(scenario, row)
        return json(row)
      }
      if (pathname.endsWith('/cancel') || pathname.endsWith('/lifecycle')) { row.status = request.postDataJSON().action === 'archive' ? 'archived' : 'cancelled'; return json({ status: row.status, case_inputs_changed: false }) }
      row.stale = row.base_revision !== scenario.state.revision
      return json(row)
    }
    if (pathname === '/api/codex-bridge/operations') {
      const operations = structuredClone((scenario.meshOperations || []).map(row => ({ ...row,
        status: scenario.meshJobs[row.job_id].status === 'done' ? 'completed' : scenario.meshJobs[row.job_id].status })))
      if (scenario.meshOperationsGate) await scenario.meshOperationsGate()
      if (scenario.meshStatusFailure) return json({ detail: { message: 'Persistent status storage unavailable' } }, 503)
      return json({ operations })
    }
    if (pathname === '/api/codex-bridge/jobs/native-job/cancel') {
      scenario.nativeTask = { ...scenario.nativeTask, status: 'failed', blocking: false, error: 'Cancelled by user' }
      return json({ status: 'cancellation_requested' })
    }
    if (pathname.startsWith('/api/codex-bridge/jobs/') && pathname.endsWith('/cancel') && scenario.meshJobs) {
      const id=pathname.split('/').at(-2), job=scenario.meshJobs[id]
      if (!job) return json({ detail: { message: 'Unknown owned fixture task' } }, 404)
      scenario.meshCancels ||= []; scenario.meshCancels.push(id)
      Object.assign(job, { status: 'terminating', blocking: true, cancel_requested: true })
      return json({ job_id: id, status: 'cancellation_requested' })
    }
    if (pathname.startsWith('/api/codex-bridge/jobs/')) {
      const data = structuredClone(scenario.meshJobs[pathname.split('/').at(-1)])
      if (scenario.meshJobGate) await scenario.meshJobGate()
      return json(data)
    }
    if (pathname.startsWith('/api/codex-bridge/requests/') && scenario.meshRequests) {
      const record = scenario.meshRequests[pathname.split('/').at(-1)]
      return record ? json(record) : json({ detail: { message: 'Request missing' } }, 404)
    }
    if (pathname === '/api/codex-bridge/info') return json({ version: 'isolated' })
    if (pathname === '/api/case/deployment' && request.method() === 'GET')
      return json({ revision: 'deployment-0', document: defaultProjectDeployment(),
        observed: { case_directory: new URL(request.url()).searchParams.get('case_path') } })
    if (pathname === '/api/codex-bridge/editor' && request.method() === 'GET')
      return json({ status: 'not_configured', case_path: new URL(request.url()).searchParams.get('case_path') })
    if (pathname === '/api/codex-bridge/connections') return json({ identities: [], pending: [], operations: [], workspace_id: 'isolated-workspace' })
    if (pathname === '/api/case/list') return json({ cases: (scenario.freshCreation && !scenario.created ? [] : scenario.cases || [scenario.state]).map(state => ({ name: state.name, path: state.case_path, has_results: false, n_time_dirs: 0, bytes_on_disk: 0 })) })
    if (pathname === '/api/case/physics-presets' && scenario.physics) return json({...scenario.physics,revision:scenario.state.revision})
    if (pathname === '/api/case/regions') return json(scenario.regionEvidence || { model: scenario.state.configuration.configuration.region_model || null, regions: [], interfaces: [], issues: [], revision: scenario.state.revision })
    if (pathname === '/api/case/study/surface-selections' && request.method() === 'GET')
      return json({ revision: scenario.state.revision, document_revision: initialRevision, groups: [] })
    if (pathname === '/api/case/study/document') {
      const method = request.method()
      scenario.study ||= { report: { title: '', summary: '', method: '', findings: '', limitations: '', conclusion: '' }, knowledge: { entries: [] }, revisions: {}, reports: [] }
      const kind = method === 'PUT' ? request.postDataJSON().kind : new URL(request.url()).searchParams.get('kind')
      if (method === 'PUT') {
        const body = request.postDataJSON()
        if (body.expected_revision !== (scenario.study.revisions[kind] || initialRevision)) return json({ detail: 'Document changed' }, 409)
        scenario.study[kind] = body.document; scenario.study.revisions[kind] = 'd'.repeat(64)
      }
      return json({ revision: scenario.study.revisions[kind] || initialRevision, document: scenario.study[kind], input_revision: scenario.state.revision, status: 'authored' })
    }
    if (pathname === '/api/case/study/reports') {
      const method = request.method()
      scenario.study ||= { reports: [] }
      if (method === 'POST') {
        const record = { id: 'f'.repeat(32), document: scenario.study.report, case_name: scenario.state.name, created_at: '2026-10-30T10:00:00Z', evidence: { input_revision: scenario.state.revision } }
        scenario.study.reports.unshift({ id: record.id, title: record.document.title, created_at: record.created_at, input_revision: record.evidence.input_revision })
        return json(record)
      }
      return json({ reports: scenario.study.reports })
    }
    if(pathname==='/api/geometry-studio/mesh/status')return json({status:'not_prepared',job:scenario.geometryMesh?.job || null})
    if(scenario.geometryMesh && pathname==='/api/geometry-studio/mesh/preview'){
      scenario.geometryMesh.previews.push(request.postDataJSON().plan)
      return json({preview_id:'mesh-preview',case_revision:initialRevision,files:{},effects:'Isolated mesh preview'})
    }
    if(scenario.geometryMesh && pathname==='/api/geometry-studio/mesh/start'){
      scenario.geometryMesh.starts.push(request.postDataJSON())
      scenario.geometryMesh.job={job_id:'cad-mesh-job',status:'running',stage:'snappyHexMesh'}
      return json({job_id:'cad-mesh-job'})
    }
    if (pathname === '/api/case/tree' && scenario.reportTree) return json({ case_name: scenario.state.name, tree: { name: scenario.state.name, children: [{ name: 'postProcessing', relative_path: 'postProcessing', type: 'directory', children: [] }] }, entries_returned: 1 })
    if (pathname === '/api/results/state' && (scenario.reportTree || scenario.resultsPreview)) return json({ solver_time_count: 0, vtk_snapshot_count: 0, solver_latest_time: null, vtk_latest_time: null })
    if (pathname === '/api/case/checkpoint' && request.method() === 'POST' && scenario.workflowCheckpoints) {
      const body = request.postDataJSON()
      expect(body).toMatchObject({ case_path: scenario.state.case_path, expected_revision: scenario.state.revision, label: 'case loaded' })
      scenario.workflowCheckpoints.push(body)
      return json({ case_path: scenario.state.case_path, saved_revision: scenario.state.revision })
    }
    if (pathname === '/api/case/load') {
      if (scenario.loadFailure) return json({ detail: 'Storage temporarily unavailable' }, 500)
      if (scenario.caseLoadGate) await scenario.caseLoadGate
      const state = (scenario.cases || [scenario.state]).find(item => item.case_path === request.postDataJSON().case_path)
      return json({ case_name: state.name, case_path: state.case_path, workflow_patch: state.workflow, has_mesh: Boolean(state.workflow.caseStatus?.has_mesh), has_results: false, n_time_dirs: 0, bytes_on_disk: 0, schema_version: '1' })
    }
    if (pathname === '/api/codex-bridge/binding' || /^\/api\/codex-bridge\/cases\/case-[ab]$/.test(pathname)) {
      const target = new URL(request.url()).searchParams.get('case_path')
      if (scenario.denyBinding && pathname === '/api/codex-bridge/binding') {
        return json({ detail: { code: 'local_confirmation_required' } }, 403)
      }
      if (scenario.nativeTask) scenario.state.case_status.native_startup_task = scenario.nativeTask
      return json((scenario.cases || [scenario.state]).find(item => target ? item.case_path === target : pathname.endsWith('/' + item.case_id)) || scenario.state)
    }
    if (pathname === '/api/codex-bridge/cases/case-a/configuration') return json({ ...scenario.state.configuration, case_id: 'case-a', revision: scenario.state.revision })
    if (['/api/codex-bridge/cases/case-a/check', '/api/codex-bridge/cases/case-a/inspection'].includes(pathname)) {
      let report = { case_id: 'case-a', input_revision: scenario.state.revision,
      checked_at: '2026-10-04T00:00:00Z', overall: { status: 'blocked', errors: 1, warnings: 0, qualified_to_run: false },
      mesh: { exists: false, synchronization: 'absent' }, preparation_stage: 'configuration_draft', recorded_validation: {},
      findings: [{ id: 'configuration-draft-not-prepared', severity: 'error', location: { file: '0/U', entity: 'boundary_xmin' },
        basis: 'Saved fixture inputs require reviewed preparation', observed: 'No native mesh' }] }
      if (pathname.endsWith('/check')) {
        if (scenario.checkReadback) report = await scenario.checkReadback(report)
        if (scenario.persistInspection) {
          scenario.inspectionReport = report
          scenario.state.case_status = { ...scenario.state.case_status, checked_at: report.checked_at,
            inspection_status: 'current', inspection_result: report.overall }
        }
        return json(report)
      }
      return json({ report: scenario.inspectionReport || report, status: 'current' })
    }
    if (request.method()==='GET' && [scenario.state,...(scenario.cases||[])].some(c=>pathname===`/api/codex-bridge/cases/${c.case_id}/preparation`))
      return json(scenario.preparationAssessment || { can_generate: true })
    if (pathname === '/api/solver/list') return json({ solvers: [preset, flowPreset, stepPreset, thermalPreset], default_fire_profile: preset.key })
    if (pathname === '/api/copilot/references') return json({ references: [], errors: [] })
    if (pathname === '/api/geometry/mesh-data') return json({ patches: [], domain_bounds: [0, 0, 0, 10, 7, 3] })
    if (pathname === '/api/solver/source/catalog') return json({ files: [{ relative_path: '0/U', label: 'Velocity', group: 'Fields', editable: false }] })
    if (pathname === '/api/solver/source/fields') return json({ fields: [{ field: 'U', relative_path: '0/U', field_class: 'volVectorField', patch_type: 'timeVaryingMappedFixedValue', status: 'present', editable: false }] })
    if (pathname === '/api/solver/source/file/read') return json({ relative_path: '0/U', path: `${casePath}/0/U`, content: 'boundaryField\n{\n    boundary_xmin { type timeVaryingMappedFixedValue; }\n}', editable: false, revision: initialRevision })
    if (pathname === '/api/codex-bridge/ui/register') return json({ registered: true })
    if (pathname === '/api/codex-bridge/ui/poll') return json(scenario.linked ? { binding: scenario.binding, saved: scenario.state,
      event: { type: 'case_changed', sequence: scenario.state.revision === initialRevision ? 1 : 2, revision: scenario.state.revision, case_id: scenario.state.case_id } } : { binding: null, saved: null, event: null })
    if (pathname === '/api/codex-bridge/ui/ack') { scenario.uiAcks?.push(request.postDataJSON()); return json({ accepted: true }) }
    if (pathname === '/api/codex-bridge/cases' && request.method() === 'POST') {
      scenario.createAttempts++
      if (scenario.freshCreation) {
        const payload = request.postDataJSON(); expect(payload.preset).toBe('backward-step-teaching')
        scenario.created = true; scenario.state.name = payload.name; scenario.state.workflow.caseName = payload.name
        scenario.state.workflow.geometry.case_name = payload.name
        return json({ status: 'applied', path: scenario.state.case_path, name: payload.name, case_id: scenario.state.case_id, revision: scenario.state.revision })
      }
      if (scenario.createAttempts === 1) return route.abort('failed')
      return json({ status: 'unknown' })
    }
    if (pathname.startsWith('/api/codex-bridge/requests/') && scenario.createAttempts)
      return json({ detail: { message: 'Status temporarily unavailable' } }, 503)
    if (/^\/api\/codex-bridge\/views\//.test(pathname) && request.method() === 'DELETE') return json({ removed: true })
    if (pathname === '/api/case/gallery') return json({ cases: [] })
    if (pathname === '/api/case/guide/references') return json({references:[]})
    if (pathname === '/api/case/practice') return json({ cases: [], source_available: false, issue: '', suggested_case_name: '' })
    if (pathname === '/api/geometry/templates' && scenario.catalogFailure) return json({ detail: 'Template catalog temporarily unavailable' }, 503)
    if (pathname === '/api/geometry/templates') return json({ templates: scenario.templates || [], hidden_builtin: [], gallery_filters: { foams: [], solvers: [] } })
    if (pathname === '/api/case/tutorial/sources') return json({ tutorials: [], cases_root: '', default_source: '' })
    if (pathname === '/api/copilot/providers') return json({ providers: [], selected_default: null })
    if (pathname === '/api/materials/library') return json({ schema_version: 1, materials: [] })
    if (pathname === '/api/case/copilot_history' && request.method() === 'GET') return json({ messages: [] })
    if (pathname === '/api/case/copilot_history' && request.method() === 'PUT') return json({ saved: true })
    if (pathname === '/api/agent/status') return json({ mode: 'ephemeral', shared_session: false, workspace_trusted: false, session: null, turn: null })
    if (pathname === '/api/agent/activity') return json({ case_path: casePath, events: [] })
    if (pathname === '/api/solver/queue' && request.method() === 'GET') {
      const query = new URL(request.url()).searchParams
      expect((scenario.cases || [scenario.state]).map(state => state.case_path)).toContain(query.get('case_path'))
      expect(Number(query.get('requested_ranks'))).toBeGreaterThanOrEqual(1)
      expect(Number(query.get('requested_ranks'))).toBeLessThanOrEqual(128)
      return json({ state: 'unsupported', reason: 'Isolated fixture has no native scheduler',
        entry_queue_management: 'unmanaged', queue_visibility: 'not_recorded', requests: [] })
    }
    if (pathname === '/api/solver/residuals_by_case') {
      const target = new URL(request.url()).searchParams.get('case_path')
      const data = scenario.solverReadback ? await scenario.solverReadback(target) : scenario.solverTask
      return json(data || { job_id: null, n_steps: 0, timesteps: [] })
    }
    if (pathname === '/api/openscad/harnesses') return json({ harnesses: [], diagnostics: [] })
    if (pathname === '/api/systems/solver-review') return json({ review:null })
    if (pathname === '/api/systems/solver-state') return json({ requested_case_path:new URL(request.url()).searchParams.get('case_path'), systems:{} })
    if (pathname === '/api/case/benchmark-seeds') return json({ schema_version: 1, seeds: [] })
    if (pathname === '/api/openscad/device-presets') return json({ presets: [] })
    if (pathname === '/api/results/runs') return json({ runs: [] })
    if (pathname === '/api/results/mesh_preview_cache') return json({ patches: [] })
    if (pathname === '/api/results/vtk' && scenario.failExport) return json({detail:'Export failed'}, 500)
    if (pathname === '/api/results/vtk') return json(scenario.exportInventory || { case_path: casePath, region: null, boundary_patches: [], snapshots: [], fields_volume: [], fields_boundary: [], slice_monitors: [] })
    if (pathname === '/api/codex-bridge/execute') {
      const body = request.postDataJSON()
      if (body.action.kind === 'channel_verification') {
        if (body.action.command.mode === 'status') return json({ status: 'read', task: scenario.channelTask })
        if (body.preview) return json({ plan: { preview_hash: 'c'.repeat(64), runtime: 'v2206',
          commands: [['blockMesh'], ['checkMesh', '-allGeometry', '-allTopology'], ['pimpleFoam']],
          limits: { cells: 576, steps: 8, end_s: .04, wall_seconds: 120 },
          admission: { can_queue: !scenario.hostDenied, reason: scenario.hostDenied ? 'reviewed_channel_host_required' : null } } })
        scenario.channelStarts.push(body)
        scenario.channelTask = { job_id: 'channel-test', status: 'running', stage: 'checkMesh', current: true, blocking: true }
        return route.abort('failed')
      }
      if (body.action.kind === 'native_startup') {
        if (body.action.command.mode === 'status') return json({ status: 'read', task: scenario.nativeTask })
        if (body.preview) {
          const allowed = body.action.command.memory_mb <= 2560
          return json({ status: 'validated', plan: { ...scenario.nativePlan, admission: { ...scenario.nativeAdmission,
            state: allowed ? 'available' : 'resource_unavailable', can_queue: allowed,
            reason: allowed ? 'reviewed_managed_native_runtime' : 'Requested memory exceeds the reviewed host allocation profile' } } })
        }
        scenario.nativeStarts.push(body)
        scenario.nativeTask = { job_id: 'native-job', status: scenario.nativePhase || 'running', blocking: true, stage: scenario.nativePhase === 'queued' ? 'queued' : 'solver', current: true,
          elapsed_seconds: 1, result: { axis: scenario.nativePlan.preflight.axis }, log_tail: 'Synthetic Time = 1', limits: body.action.command }
        if (scenario.nativeLoseResponse) { scenario.nativeLoseResponse = false; return route.abort('failed') }
        return json({ job_id: 'native-job', status: 'started' })
      }
      if (body.action.kind === 'generate_blockmesh') {
        if (scenario.meshPreviewGate) await scenario.meshPreviewGate()
        if (scenario.meshPreflightFailure) return json({ detail: { message: 'Native preparation no longer current' } }, 409)
        if (body.preview) return json({ status: 'not_executed', action: body.action, revision: body.expected_revision, validation: 'parameters-and-preconditions', plan: { admission: scenario.meshAdmission || { state: 'available', can_queue: true, profile: { ranks: 1, memory_max_mib: 2560 } } } })
        expect(body.confirm).toBe(true)
        expect(body.expected_revision).toBe(scenario.state.revision)
        expect(scenario.state.configuration.preparation.status).toBe('native_generated')
        expect(Object.values(scenario.meshJobs).filter(row => row.blocking || row.status === 'running')).toHaveLength(0)
        const job_id = `mesh-job-${Object.keys(scenario.meshJobs).length + 1}`
        const operation = { case_id: body.case_id, operation_id: `op-${job_id}`, job_id, status: scenario.meshPhase || 'running', request: body }
        scenario.meshRequests[body.request_id] = operation
        scenario.meshOperations.unshift(operation)
        scenario.meshJobs[job_id] = { job_id, input_revision: body.expected_revision, status: scenario.meshPhase || 'running', stage: 'blockMesh', log_tail: 'Synthetic owned blockMesh started', error: null,
          ...(scenario.managedMesh ? { blocking: true, execution: { queue_management: 'managed', state: scenario.meshPhase || 'running',
            requested_limits: { ranks: 1, memory_mb: 2560, wall_seconds: 120, address_space_bytes: 3221225472 },
            rank_reservation: { state: scenario.meshPhase === 'queued' ? 'waiting' : 'held', slots: scenario.meshPhase === 'queued' ? 0 : 1 },
            resources: null, terminal_receipt: null } } : {}) }
        if (scenario.meshLoseResponse) { scenario.meshLoseResponse = false; return route.abort('failed') }
        return json(operation)
      }
      if (body.action.kind === 'prepare_case') {
        if (scenario.nativeConflict) return json({ detail: { code: 'native_input_conflict', message: '0/U was edited externally.', files: [{ name: '0/U', current_sha256: 'external-hash' }] } }, 409)
        if (body.preview) return json(scenario.preparePreviewResponse ? await scenario.preparePreviewResponse() : { status: 'not_executed', preview_id: 'native-preview', changes: [{ name: '0/U' }] })
        scenario.state.configuration.preparation = { status: 'native_generated' }
        if (scenario.meshRequests) scenario.state.revision = String(++scenario.meshRevision).padStart(64, '0')
        return json({ status: 'applied', revision: scenario.state.revision })
      }
      if (body.preview) return json({ status: 'not_executed', preview_id: 'preview-1', changes: [
        { name: '.prepfoam_configuration.json' }, { name: '.viscfd_metadata.json' }] })
      if (scenario.releaseApply) await scenario.releaseApply
      if (scenario.reject) return json({ detail: { code: 'revision_conflict', message: 'Saved Case inputs changed.' } }, 409)
      if (scenario.meshSave && JSON.stringify(scenario.state.configuration.configuration.backward_step) !== JSON.stringify(body.action.configuration.backward_step)) scenario.state.workflow.geometry.params.mesh_pending = true
      scenario.state.revision = scenario.meshRequests ? String(++scenario.meshRevision).padStart(64, '0')
        : scenario.configurationRevisions?.shift() ?? nextRevision
      if (scenario.meshRequests) scenario.state.configuration.preparation = { status: 'stale' }
      scenario.state.configuration.configuration = body.action.configuration
      scenario.state.workflow.configurationDraft = body.action.configuration
      const selected = [preset, flowPreset, stepPreset, thermalPreset].find(row => row.key === body.action.configuration.solver_profile)
      scenario.state.workflow.runExecution = body.action.configuration.run_execution || scenario.state.workflow.runExecution
      scenario.state.workflow.snapshots = body.action.configuration.field_output
        ? { enabled: body.action.configuration.field_output.enabled, interval: body.action.configuration.field_output.interval_steps }
        : { enabled: false, interval: 100 }
      scenario.state.workflow.solverConfig = { profile: selected.key, application: selected.application,
        openfoam_version: selected.openfoam_version, transient: selected.transient, description: selected.description,
        ...body.action.configuration.solver_selection }
      return json({ status: 'applied', revision: scenario.state.revision })
    }
    scenario.unmocked.push(`${request.method()} ${pathname}`)
    return json({ detail: { message: `Unmocked ${pathname}` } }, 404)
  })
  const entry = new URL(url)
  if (!scenario.freshCreation) {
    entry.searchParams.set('workspace', scenario.initialWorkspace || 'foam-generic')
    entry.searchParams.set('case_path', scenario.state.case_path)
    entry.hash = 'cell=Geometry'
  }
  await visitWorkbench(page, entry.href)
  if (scenario.freshCreation) return
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toBeEnabled()
  await expect(page.getByRole('button', { name: 'Check', exact: true })).toBeEnabled()
}

test('blank Case creation retains request ID after a lost response and page reload', async ({ page }) => {
  const scenario = fixture()
  await install(page, scenario)
  try { await page.getByRole('button', { name: 'Load Case', exact: true }).click({ timeout: 15000 }) }
  catch (error) { throw new Error(error.message + '\nIsolated page: ' + await page.locator('body').innerText()) }
  await page.getByRole('button', { name: 'New case' }).click()
  await page.getByLabel('New Case name').fill('isolated_new_case')
  await page.getByRole('button', { name: 'Create', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Check creation result' })).toBeVisible()
  await expect.poll(() => scenario.createAttempts).toBe(1)
  const first = scenario.calls.find(call => call.pathname === '/api/codex-bridge/cases')
  const requestId = first.body.request_id
  expect(requestId).toMatch(/^[a-f0-9]{32}$/)
  await visitWorkbench(page)
  try { await page.getByRole('button', { name: 'Load Case', exact: true }).click({ timeout: 15000 }) }
  catch (error) { throw new Error(error.message + '\nIsolated page: ' + await page.locator('body').innerText()) }
  // A pending creation reopens with the form already expanded so the unknown result
  // is never hidden behind a collapsed footer.
  await expect(page.getByLabel('New Case name')).toBeVisible()
  await expect(page.getByLabel('New Case name')).toHaveValue('isolated_new_case')
  await page.getByRole('button', { name: 'Create', exact: true }).click()
  await expect.poll(() => scenario.createAttempts).toBe(2)
  const requests = scenario.calls.filter(call => call.pathname === '/api/codex-bridge/cases')
  expect(requests.map(call => call.body.request_id)).toEqual([requestId, requestId])
  expect(scenario.unmocked).toEqual([])
})

function expectCleanFixture(scenario) {
  expect(scenario.pageErrors).toEqual([])
  expect(scenario.unmocked).toEqual([])
}

async function openProjectTab(page, button) {
  const opened = page.waitForEvent('popup')
  await page.getByRole('button', { name: button, exact: true }).click()
  const child = await opened
  if (button === 'Report Reports' || button === 'Report Knowledge') {
    await expect(child.getByRole('region', { name: 'Study reports and knowledge' })).toBeVisible()
  } else if (button === 'Report History') {
    await expect(child.getByRole('dialog', { name: 'Case files', exact: true })).toBeVisible()
  } else {
    await expect(child.getByRole('button', { name: 'Save', exact: true })).toBeEnabled()
    await expect(child.getByRole('button', { name: 'Check', exact: true })).toBeEnabled()
  }
  await expect(page.locator('.schematic-window')).toBeVisible()
  return child
}

async function nativeFocusPage() {
  // The normal Playwright connection forces every page to appear focused.
  // Use a separate disposable browser without that override for this check.
  const profile = mkdtempSync(path.join(tmpdir(), 'ofw-native-focus-'))
  const browserProcess = spawn(process.env.CHROME_PATH || chromium.executablePath(), [
    '--headless=new', '--no-sandbox', '--disable-dev-shm-usage',
    '--remote-debugging-address=127.0.0.1', '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank',
  ], { stdio: ['ignore', 'ignore', 'pipe'] })
  let browser
  async function dispose() {
    if (browserProcess.pid && browserProcess.exitCode === null && browserProcess.signalCode === null) {
      const exited = new Promise(resolve => browserProcess.once('exit', resolve))
      if (browser?.isConnected()) {
        const session = await browser.newBrowserCDPSession()
        await session.send('Browser.close')
      } else browserProcess.kill()
      await exited
    }
    await browser?.close()
    rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 })
  }
  try {
    const endpoint = await new Promise((resolve, reject) => {
      let output = ''
      const timer = setTimeout(() => reject(new Error('Native focus test browser did not start')), 12000)
      browserProcess.once('error', error => { clearTimeout(timer); reject(error) })
      browserProcess.stderr.on('data', chunk => {
        output += String(chunk)
        const match = output.match(/DevTools listening on (ws:\/\/[^\s]+)/)
        if (match) { clearTimeout(timer); resolve(match[1]) }
      })
    })
    browser = await chromium.connectOverCDP(endpoint, { noDefaults: true })
    const page = browser.contexts()[0].pages()[0]
    await page.setViewportSize({ width: 1600, height: 1000 })
    page.setDefaultTimeout(15000)
    return { page, dispose }
  } catch (error) { await dispose(); throw error }
}

test('Project keeps its Case while independent Geometry and solver tabs reload their own targets', async ({ page }) => {
  const scenario = fixture()
  scenario.state.workflow.solverConfig = { ...preset, profile: preset.key }
  const other = structuredClone(scenario.state)
  other.case_id = 'case-b'; other.case_path = '/tmp/ofw-isolated-save-test/Case_B'; other.name = 'Case B'
  other.workflow.caseName = other.name; other.workflow.geometry.case_path = other.case_path
  scenario.cases = [scenario.state, other]
  await install(page, scenario)
  await page.getByRole('button', { name: 'Project Schematic', exact: true }).click()
  await page.evaluate(() => sessionStorage.setItem('test-parent-only', 'unshared'))
  const geometry = await openProjectTab(page, 'Geometry Source')
  const solver = await openProjectTab(page, 'FireFOAM Setup')
  await expect(geometry).toHaveTitle(`Geometry · ${caseName} · OpenFOAM Workbench`)
  await expect(solver).toHaveTitle(`fireFoam · ${caseName} · OpenFOAM Workbench`)
  expect(new URLSearchParams(new URL(solver.url()).hash.slice(1)).get('cell')).toBe('Setup')
  expect(await geometry.evaluate(() => window.opener !== null)).toBe(true)
  expect(await geometry.evaluate(() => sessionStorage.getItem('test-parent-only'))).toBe(null)
  await geometry.evaluate(() => sessionStorage.setItem('test-child-only', 'retained'))
  await geometry.reload()
  await expect(geometry.getByRole('button', { name: 'Check', exact: true })).toBeEnabled()
  await expect(geometry).toHaveTitle(`Geometry · ${caseName} · OpenFOAM Workbench`)
  expect(await geometry.evaluate(() => sessionStorage.getItem('test-child-only'))).toBe('retained')
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  await page.getByRole('button', { name: 'Open Case B', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toBeEnabled()
  await expect(page.locator('.schematic-window')).toBeVisible()
  await expect(page.locator('.project-pill')).toHaveText('Case B')
  await expect(geometry).toHaveTitle(`Geometry · ${caseName} · OpenFOAM Workbench`)
  await expect(solver).toHaveTitle(`fireFoam · ${caseName} · OpenFOAM Workbench`)
  await geometry.close(); await solver.close()
  await expect(page.locator('.schematic-window')).toBeVisible()
  expect(scenario.calls.filter(call => call.pathname.endsWith('/execute'))).toEqual([])
  expectCleanFixture(scenario)
})

test('a failed workspace tab retains its target and retries only when requested', async ({ page }) => {
  const scenario = fixture()
  scenario.state.workflow.solverConfig = { ...preset, profile: preset.key }
  await install(page, scenario)
  await page.getByRole('button', { name: 'Project Schematic', exact: true }).click()
  scenario.loadFailure = true
  const opened = page.waitForEvent('popup')
  await page.getByRole('button', { name: 'FireFOAM Mesh', exact: true }).click()
  const child = await opened
  await expect(child.getByRole('alert')).toContainText('Storage temporarily unavailable')
  await expect(page.locator('.schematic-window')).toBeVisible()
  const attempts = scenario.calls.filter(call => call.pathname === '/api/case/load').length
  const polls = scenario.calls.filter(call => call.pathname === '/api/codex-bridge/connections').length
  await expect.poll(() => scenario.calls.filter(call => call.pathname === '/api/codex-bridge/connections').length).toBeGreaterThan(polls)
  expect(scenario.calls.filter(call => call.pathname === '/api/case/load')).toHaveLength(attempts)
  scenario.loadFailure = false
  await child.getByRole('button', { name: 'Retry opening workspace', exact: true }).click()
  await expect(child.getByRole('button', { name: 'Check', exact: true })).toBeEnabled()
  await expect(child.getByRole('button', { name: 'mesh', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await expect(child.getByRole('alert')).toHaveCount(0)
  expect(scenario.calls.filter(call => call.pathname === '/api/case/load').length).toBeGreaterThan(attempts)
  await child.close()
  expectCleanFixture(scenario)
})

test('Project reuses the solver tab for Mesh and preserves its unsaved configuration', async ({ page }) => {
  const scenario = fixture()
  scenario.state.workflow.solverConfig = { ...preset, profile: preset.key }
  await install(page, scenario)
  await page.getByRole('button', { name: 'Project Schematic', exact: true }).click()
  const child = await openProjectTab(page, 'FireFOAM Geometry')
  await child.locator('.edit-menu summary').click()
  await child.locator('.edit-menu').getByRole('button', { name: 'Advanced settings', exact: true }).click()
  if (!await child.getByRole('textbox', { name: 'Configuration JSON' }).isVisible()) {
    await child.getByRole('tab', { name: 'Review & files', exact: true }).click()
    await child.getByText('Versioned configuration JSON', { exact: true }).click()
  }
  const draft = JSON.stringify({ ...scenario.state.configuration.configuration, notes: ['keep this tab draft'] })
  await child.getByRole('textbox', { name: 'Configuration JSON' }).fill(draft)
  await child.getByRole('button', { name: 'Close engineering draft' }).click()
  const loads = scenario.calls.filter(call => call.pathname === '/api/case/load').length
  await page.getByRole('button', { name: 'FireFOAM Mesh', exact: true }).click()
  await expect(child).toHaveURL(/#cell=Mesh(?:&|$)/)
  await expect(child.getByRole('button', { name: 'mesh', exact: true })).toHaveAttribute('aria-pressed', 'true')
  expect(page.context().pages()).toHaveLength(2)
  await expect(child.getByLabel('Configuration JSON', { exact: true })).toHaveValue(draft)
  expect(scenario.calls.filter(call => call.pathname === '/api/case/load')).toHaveLength(loads)
  await child.getByTestId('workspace-solver').click()
  await expect(child.getByTestId('properties-heading').getByText('Solver', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'FireFOAM Mesh', exact: true }).click()
  await expect(child.getByText('Mesh › Overview', { exact: true })).toBeVisible()
  expect(page.context().pages()).toHaveLength(2)
  await page.getByRole('button', { name: 'FireFOAM Setup', exact: true }).click()
  await expect(child).toHaveURL(/#cell=Setup(?:&|$)/)
  expect(page.context().pages()).toHaveLength(2)
  await expect(child.getByLabel('Configuration JSON', { exact: true })).toHaveValue(draft)
  await child.close()
  const replacement = await openProjectTab(page, 'FireFOAM Mesh')
  expect(replacement).not.toBe(child)
  await replacement.close()
  expect(scenario.calls.filter(call => call.pathname.endsWith('/execute'))).toEqual([])
  expectCleanFixture(scenario)
})

test('workspace opening transfers native browser focus without focus emulation', async () => {
  const { page, dispose } = await nativeFocusPage()
  try {
    await page.context().route('**/native-focus-fixture.html*', route => route.fulfill({ contentType: 'text/html', body: `
      <!doctype html><title>Focus fixture</title><h1>Project</h1><button>Geometry</button><button>Mesh</button>
      <textarea aria-label="Draft"></textarea><script type="module">
      import { initializeWorkspacePage, openWorkspaceTab } from '/src/lib/workspaceNavigation.js';
      initializeWorkspacePage(window);
      const render = () => document.querySelector('h1').textContent = new URLSearchParams(location.hash.slice(1)).get('cell') || 'Project';
      render(); addEventListener('hashchange', render);
      for (const button of document.querySelectorAll('button')) button.onclick = () => openWorkspaceTab(window, '/cases/focus-test', { id:'simplefoam', bound:true, cell:button.textContent });
      document.body.dataset.ready = 'true';
      </script>` }))
    await page.goto(new URL('native-focus-fixture.html', url).href)
    await expect(page.locator('body')).toHaveAttribute('data-ready', 'true')
    await page.evaluate(() => sessionStorage.setItem('parent-draft', 'isolated'))
    const opened = page.waitForEvent('popup')
    await page.getByRole('button', { name: 'Geometry', exact: true }).click()
    const child = await opened
    await expect(child.getByRole('heading')).toHaveText('Geometry')
    expect(await child.evaluate(() => sessionStorage.getItem('parent-draft'))).toBe(null)
    await child.getByLabel('Draft', { exact: true }).fill('retain this unsaved text')
    await page.bringToFront()
    await expect.poll(() => page.evaluate(() => document.hasFocus())).toBe(true)
    await expect.poll(() => child.evaluate(() => document.hasFocus())).toBe(false)
    await page.getByRole('button', { name: 'Mesh', exact: true }).click()
    await expect.poll(() => child.evaluate(() => document.hasFocus())).toBe(true)
    await expect.poll(() => page.evaluate(() => document.hasFocus())).toBe(false)
    await expect(child.getByRole('heading')).toHaveText('Mesh')
    await expect(child.getByLabel('Draft', { exact: true })).toHaveValue('retain this unsaved text')
    expect(page.context().pages()).toHaveLength(2)
  } finally { await dispose() }
})

test('Project Case picker keeps its destination through a delayed load', async ({ page }) => {
  const scenario = fixture()
  scenario.freshCreation = true; scenario.created = true
  let release
  scenario.caseLoadGate = new Promise(resolve => { release = resolve })
  await install(page, scenario)
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  await page.getByRole('button', { name: `Open ${caseName}`, exact: true }).click()
  await expect.poll(() => scenario.calls.some(call => call.pathname === '/api/case/load')).toBe(true)
  await expect(page.locator('.schematic-window')).toBeVisible()
  release()
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toBeEnabled()
  await expect(page.locator('.project-pill')).toHaveText(caseName)
  await expect(page.getByRole('button', { name: 'Simulation Plan Document', exact: true })).toBeVisible()
  await expect(page.getByRole('navigation', { name: 'Simulation tree', exact: true })).not.toBeVisible()
  expectCleanFixture(scenario)
})

test('Project Schematic loads a real Case and does not bind unrelated analysis templates', async ({ page }) => {
  const scenario = fixture()
  scenario.freshCreation = true
  scenario.created = true
  scenario.state.workflow.solverConfig = { ...preset, profile: preset.key }
  await install(page, scenario)
  await expect(page.locator('.schematic-window')).toBeVisible()
  await expect(page.getByTestId('project-empty-state')).toBeVisible()
  await expect(page.locator('.system-card')).toHaveCount(0)
  await expect(page.locator('.connection-path')).toHaveCount(0)
  await expect(page.locator('[data-system="materials"]')).toHaveCount(0)
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  await page.getByRole('button', { name: `Open ${caseName}`, exact: true }).click()
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toBeEnabled()
  await expect(page.locator('.schematic-window')).toBeVisible()
  await expect(page.locator('[data-system="firefoam"]')).toHaveAttribute('data-bound', 'true')
  await expect(page.locator('[data-system="simplefoam"]')).toHaveCount(0)
  await expect(page.locator('[data-system="parameters"]')).toHaveCount(0)
  await expect(page.locator('.project-pill')).toHaveText(caseName)
  const palette = page.getByTestId('runtime-solver-palette')
  // All four fixture solvers fit the desktop palette without an overflow row.
  await expect(palette.locator('.solver-shortcut:not(.catalog-more)')).toHaveText(['fireFoam', 'simpleFoam', 'pimpleFoam', 'buoyantPimpleFoam'])
  await expect(palette.getByRole('button', { name: 'Browse all solvers', exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: 'Templates', exact: true }).click()
  await expect(page.getByRole('dialog', { name: 'Templates', exact: true })).toBeVisible()
  expect(scenario.state.workflow.solverConfig.application).toBe('fireFoam')
  expectCleanFixture(scenario)
})

test('Project auto layout aligns top edges and row ports remain exact through drag collapse and resize', async ({ page }) => {
  const scenario = stepFixture()
  await install(page, scenario)
  await page.getByRole('button', { name: 'Project Schematic', exact: true }).click()
  await page.getByRole('button', { name: 'Auto layout', exact: true }).click()
  await expect.poll(async () => {
    const boxes = await Promise.all(['simulation-plan', 'simplefoam', 'report'].map(id => page.locator(`[data-system="${id}"]`).boundingBox()))
    return Math.max(...boxes.map(box => box.y)) - Math.min(...boxes.map(box => box.y))
  }).toBeLessThan(1)
  await expect(page.locator('[data-system="materials"]')).toHaveCount(0)
  await expect(page.locator('[data-system="simplefoam"] [data-stage="Mesh"] svg')).toHaveCount(2)
  async function endpointError() {
    return page.locator('.connection-path').evaluateAll(paths => Math.max(0, ...paths.flatMap(path => {
      const transform = path.getScreenCTM(), length = path.getTotalLength()
      return ['source', 'target'].map((side, i) => {
        const port = document.querySelector(`[data-port-id="${path.dataset[side]}"]`)
        if (!port || !length) return 1000
        const rect = port.getBoundingClientRect(), point = path.getPointAtLength(i ? length : 0).matrixTransform(transform)
        return Math.hypot(point.x - rect.x - rect.width / 2, point.y - rect.y - rect.height / 2)
      })
    })))
  }
  await expect.poll(endpointError).toBeLessThan(1.5)
  await page.evaluate(() => {
    window.schematicZoomErrors = []
    window.schematicZoomObserver = new MutationObserver(() => {
      const errors = [...document.querySelectorAll('.connection-path')].flatMap(path => {
        const transform = path.getScreenCTM(), length = path.getTotalLength()
        return ['source', 'target'].map((side, i) => {
          const port = document.querySelector(`[data-port-id="${path.dataset[side]}"]`)
          if (!port || !length) return 1000
          const rect = port.getBoundingClientRect(), point = path.getPointAtLength(i ? length : 0).matrixTransform(transform)
          return Math.hypot(point.x - rect.x - rect.width / 2, point.y - rect.y - rect.height / 2)
        })
      })
      window.schematicZoomErrors.push(Math.max(0, ...errors))
    })
    window.schematicZoomObserver.observe(document.querySelector('.canvas-world'), { attributes: true, subtree: true, attributeFilter: ['style', 'd'] })
  })
  for (let step = 0; step < 4; step++) await page.getByRole('button', { name: 'Zoom in', exact: true }).click()
  for (let step = 0; step < 4; step++) await page.getByRole('button', { name: 'Zoom out', exact: true }).click()
  await page.locator('.schematic-canvas').hover()
  await page.mouse.wheel(0, -80)
  await page.mouse.wheel(0, 80)
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
  const zoomErrors = await page.evaluate(() => {
    window.schematicZoomObserver.disconnect()
    return window.schematicZoomErrors
  })
  await test.info().attach('zoom-endpoint-errors', { body: JSON.stringify(zoomErrors), contentType: 'application/json' })
  expect(zoomErrors.length).toBeGreaterThanOrEqual(8)
  expect(Math.max(...zoomErrors)).toBeLessThan(1.5)
  const header = await page.locator('[data-system="geometry"] h2').boundingBox()
  await page.mouse.move(header.x + 20, header.y + 5); await page.mouse.down()
  await page.mouse.move(header.x + 65, header.y + 55, { steps: 5 }); await page.mouse.up()
  await expect.poll(endpointError).toBeLessThan(1.5)
  await page.getByRole('button', { name: 'Collapse SimpleFOAM', exact: true }).click()
  await expect.poll(endpointError).toBeLessThan(1.5)
  await page.getByRole('button', { name: 'Expand SimpleFOAM', exact: true }).click()
  await page.setViewportSize({ width: 1000, height: 900 })
  await page.getByRole('button', { name: 'Auto layout', exact: true }).click()
  await expect.poll(endpointError).toBeLessThan(1.5)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  const rowErrors = await page.locator('.cell [data-port-id]').evaluateAll(ports => ports.map(port => {
    const rect = port.getBoundingClientRect(), row = port.closest('.cell').getBoundingClientRect()
    return Math.abs(rect.y + rect.height / 2 - row.y - row.height / 2)
  }))
  expect(Math.max(...rowErrors)).toBeLessThan(1)
  expect(scenario.calls.filter(call => call.pathname.endsWith('/execute'))).toEqual([])
  expectCleanFixture(scenario)
})

test('Project highlights changed dependencies and retains conflict indicators when collapsed', async ({ page }) => {
  const scenario = fixture()
  scenario.state.workflow.solverConfig = { ...preset, profile: preset.key }
  scenario.state.workflow.geometry = { ...scenario.state.workflow.geometry, cells: 24, params: { source: 'openscad', mesh_pending: true } }
  scenario.state.configuration.preparation = { status: 'stale', changed_inputs: ['configuration', '0/U'] }
  scenario.state.has_results = true
  await install(page, scenario)
  await page.getByRole('button', { name: 'Project Schematic', exact: true }).click()
  const analysis = page.locator('[data-system="firefoam"]')
  const mesh = analysis.locator('[data-stage="Mesh"]'), setup = analysis.locator('[data-stage="Setup"]')
  await expect(mesh).toHaveAttribute('data-state', 'stale')
  await expect(setup).toHaveAttribute('data-state', 'conflict')
  await expect(analysis.locator('[data-stage="Results"]')).toHaveAttribute('data-state', 'stale')
  await expect(analysis).toHaveAttribute('data-attention', 'conflict')
  const backgrounds = await Promise.all([mesh, setup, page.locator('[data-system="geometry"] [data-stage="Source"]')].map(row => row.evaluate(el => getComputedStyle(el).backgroundColor)))
  expect(new Set(backgrounds).size).toBe(1)
  const badges = await Promise.all([mesh, setup, page.locator('[data-system="geometry"] [data-stage="Source"]')].map(row => row.locator('.cell-state').evaluate(el => getComputedStyle(el).backgroundColor)))
  expect(new Set(badges).size).toBe(3)
  await expect(setup.getByRole('img', { name: /Input conflict detected/ })).toBeVisible()
  await page.getByRole('button', { name: 'Collapse FireFOAM', exact: true }).click()
  await expect(analysis.locator('.system-attention')).toBeVisible()
  await expect(analysis).toHaveAttribute('data-attention', 'conflict')
  await page.getByRole('button', { name: 'Expand FireFOAM', exact: true }).click()
  await expect(setup).toHaveAttribute('data-state', 'conflict')
  await page.screenshot({ path: path.join(evidence, 'project-state-colors.png') })
  expect(scenario.calls.filter(call => call.pathname.endsWith('/execute'))).toEqual([])
  expect(scenario.state.revision).toBe(initialRevision)
  expectCleanFixture(scenario)
})

test('Project Report opens saved files plots and history without creating a report or solver task', async ({ page }) => {
  const scenario = fixture(); scenario.reportTree = true
  scenario.state.workflow.solverConfig = { ...preset, profile: preset.key }
  await install(page, scenario)
  await page.getByRole('button', { name: 'Project Schematic', exact: true }).click()
  const beforeReport = (scenario.reportResultReads || []).length
  const reports = await openProjectTab(page, 'Report Reports')
  await expect(reports.getByLabel('Report title', { exact: true })).toBeVisible()
  await expect(reports.getByRole('button', { name: 'Freeze saved evidence' })).toBeVisible()
  await expect(page.locator('.schematic-window')).toBeVisible()
  await reports.close()
  const history = await openProjectTab(page, 'Report History')
  await expect(history.getByRole('dialog', { name: 'Case files', exact: true }).getByText('postProcessing', { exact: true })).toBeVisible()
  await history.close()
  expect((scenario.reportResultReads || []).slice(beforeReport).filter(call => new URL(call.pageUrl).searchParams.get('workspace') === 'report')).toEqual([])
  const plots = await openProjectTab(page, 'Report Plots')
  const quantities = plots.getByTestId('results-properties')
  await expect(plots.getByTestId('properties-heading')).toHaveText('Results › Engineering Quantities')
  await expect(quantities.getByRole('button',{name:'Add quantity',exact:true})).toBeVisible()
  await expect(quantities.getByRole('button',{name:'Add section',exact:true})).toHaveCount(0)
  await plots.close()
  expect(scenario.calls.filter(call => call.pathname.endsWith('/execute'))).toEqual([])
  expect(scenario.state.revision).toBe(initialRevision)
  expectCleanFixture(scenario)
})

test('Build update notice opens an updated Project without reloading a local Plan draft', async ({ page }) => {
  await page.addInitScript(() => {
    const query = document.querySelector.bind(document)
    document.querySelector = selector => selector === 'script[type="module"][src]' ? { getAttribute: () => '/assets/index-retained.js' } : query(selector)
    const request = window.fetch.bind(window)
    window.fetch = (resource, options) => options?.cache === 'no-store' && new URL(String(resource), location.href).pathname === '/'
      ? Promise.resolve(new Response('<script type="module" src="/assets/index-updated.js"></script>', { status: 200 })) : request(resource, options)
  })
  const scenario = fixture()
  await install(page, scenario)
  await page.getByRole('button', { name: 'Project Schematic', exact: true }).click()
  await page.getByRole('button', { name: 'Edit Simulation Plan', exact: true }).click()
  const plan = page.getByRole('dialog', { name: 'Edit Simulation Plan' })
  await plan.getByLabel('Project background', { exact: true }).fill('Keep the local narrative')
  await plan.getByRole('button', { name: 'Close', exact: true }).click()
  const link = page.getByRole('link', { name: 'Open updated tab', exact: true })
  await expect(link).toBeVisible()
  await expect(link).toHaveAttribute('target', '_blank')
  await expect(link).toHaveAttribute('href', /project_case=/)
  await page.getByRole('button', { name: 'Edit Simulation Plan', exact: true }).click()
  await expect(plan.getByLabel('Project background', { exact: true })).toHaveValue('Keep the local narrative')
  expect(scenario.state.revision).toBe(initialRevision)
  expectCleanFixture(scenario)
})

test('Study Report freezes saved evidence and preserves Knowledge recovery', async ({ page }) => {
  const scenario = fixture(); scenario.reportTree = true
  scenario.state.workflow.solverConfig = { ...preset, profile: preset.key }
  await install(page, scenario)
  await page.getByRole('button', { name: 'Project Schematic', exact: true }).click()
  const reports = await openProjectTab(page, 'Report Reports')
  await reports.getByLabel('Report title', { exact: true }).fill('Thermal verification report')
  await reports.getByLabel('Limitations', { exact: true }).fill('Teaching reference only')
  await reports.getByRole('button', { name: 'Save document', exact: true }).click()
  await expect(reports.getByRole('button', { name: 'Freeze saved evidence' })).toBeEnabled()
  await reports.getByRole('button', { name: 'Freeze saved evidence' }).click()
  await expect(reports.getByRole('link', { name: 'Open HTML', exact: true })).toHaveAttribute('href', /report_id=f{32}/)
  await reports.getByRole('tab', { name: 'Knowledge', exact: true }).click()
  await expect(reports.getByRole('tab', { name: 'Knowledge', exact: true })).toHaveAttribute('aria-selected', 'true')
  await expect(reports.getByRole('region', { name: 'Study reports and knowledge' })).toContainText('Add knowledge entry')
  await reports.getByRole('button', { name: 'Add knowledge entry' }).click()
  await reports.getByLabel('Entry 1 title', { exact: true }).fill('Retained insight')
  await reports.getByLabel('Applicability', { exact: true }).fill('This two-layer model only')
  await reports.reload()
  await reports.getByRole('tab', { name: 'Knowledge', exact: true }).click()
  await expect(reports.getByLabel('Entry 1 title', { exact: true })).toHaveValue('Retained insight')
  await expect(reports.getByLabel('Applicability', { exact: true })).toHaveValue('This two-layer model only')
  await reports.getByRole('button', { name: 'Save document', exact: true }).click()
  await expect(reports.getByRole('button', { name: 'Save document', exact: true })).toBeDisabled()
  expect(scenario.study.knowledge.entries[0].title).toBe('Retained insight')
  expect(scenario.calls.filter(call => call.pathname.endsWith('/execute'))).toEqual([])
  expect(scenario.state.revision).toBe(initialRevision)
  await reports.close(); expectCleanFixture(scenario)
})

test('Project Templates creates a settings Case and opens Setup only on explicit navigation', async ({ page }) => {
  const scenario = stepFixture(); scenario.freshCreation = true
  await install(page, scenario)
  await expect(page.locator('.schematic-window')).toBeVisible()
  expect(scenario.calls.some(call => call.pathname === '/api/geometry/templates')).toBe(false)
  await page.getByRole('button', { name: 'Templates', exact: true }).click()
  await page.getByTestId('project-template-backward-step-teaching').click()
  await page.getByTestId('example-case-copy-name').fill('project_step_example')
  await page.getByTestId('example-case-copy-submit').click()
  await expect(page.getByRole('dialog', { name: 'Templates', exact: true })).not.toBeVisible()
  await expect(page.locator('.schematic-window')).toBeVisible()
  await expect(page.locator('.project-pill')).toHaveText('project_step_example')
  expect(new URL(page.url()).searchParams.get('project_case')).toBe(scenario.state.case_path)
  await visitWorkbench(page)
  await expect(page.locator('.project-pill')).toHaveText('project_step_example')
  await expect(page.locator('[data-system="simplefoam"]')).toHaveAttribute('data-bound', 'true')
  expect(scenario.createAttempts).toBe(1)
  expect(scenario.calls.filter(call => call.pathname.endsWith('/execute'))).toEqual([])
  const child = await openProjectTab(page, 'SimpleFOAM Setup')
  await child.close()
  expectCleanFixture(scenario)
})

test('Templates shows bilingual tutorials and downloads a standalone guide without creating a Case', async ({ page }) => {
  const scenario = stepFixture()
  scenario.freshCreation = true
  await install(page, scenario)
  await page.getByRole('button', { name: 'Templates', exact: true }).click()
  const gallery = page.getByRole('dialog', { name: 'Templates', exact: true })
  const tutorialButton = gallery.getByTestId('project-tutorial-channel-teaching')
  await expect(tutorialButton).toBeVisible()
  await gallery.getByRole('button', { name: 'Tutorials', exact: true }).click()
  await expect(gallery.getByRole('button', { name: /^Read tutorial:/ })).toHaveCount(11)
  await expect(gallery).toContainText('Historical source · inspect inputs')
  const before = scenario.calls.length
  await tutorialButton.click()
  const guide = page.getByRole('dialog', { name: /channel/i })
  await expect(guide).toContainText('0.48 L/min')
  await expect(guide.getByRole('heading', { name: 'Ask Codex' })).toBeVisible()
  await guide.getByLabel('Tutorial language').selectOption('zh-CN')
  const chineseGuide = page.getByRole('dialog', { name: '槽道流动', exact: true })
  await expect(chineseGuide).toHaveAttribute('lang', 'zh-CN')
  await expect(page.locator('html')).toHaveAttribute('lang', 'en')
  await page.setViewportSize({ width: 420, height: 640 })
  expect(await chineseGuide.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true)
  const downloadPromise = page.waitForEvent('download')
  await chineseGuide.getByRole('button', { name: '下载 HTML', exact: true }).click()
  const download = await downloadPromise
  expect(download.suggestedFilename()).toBe('workbench-tutorial-channel-teaching-zh-CN.html')
  expect(readFileSync(await download.path(), 'utf8')).toContain('<h2>问 Codex</h2>')
  await page.keyboard.press('Escape')
  await expect(chineseGuide).not.toBeVisible()
  await expect(gallery).toBeVisible()
  await expect(tutorialButton).toBeFocused()
  expect(scenario.calls.slice(before).filter(call => call.method !== 'GET' && call.pathname !== '/api/codex-bridge/ui/poll')).toEqual([])
  expect(scenario.createAttempts).toBe(0)
  expectCleanFixture(scenario)
})

test('Francis-99 starter opens the native Tutorial initializer', async ({ page }) => {
  const scenario = stepFixture()
  scenario.freshCreation = true
  await install(page, scenario)
  await page.getByRole('button', { name: 'Templates', exact: true }).click()
  await page.getByTestId('project-template-francis99').click()
  const dialog = page.getByTestId('tutorial-initializer-dialog')
  await expect(dialog.getByRole('heading', { name: 'Francis-99 turbine' })).toBeVisible()
  await expect(dialog.getByRole('link', { name: 'Francis-99 benchmark data' })).toHaveAttribute('href', /WLBL7M/)
  await expect(dialog.getByTestId('tutorial-case-name')).toHaveValue('francis99_case')
  await expect(dialog.getByRole('textbox', { name: 'Server Tutorial Case path' })).toBeEditable()
  await expect(dialog.getByTestId('initialize-tutorial-submit')).toBeDisabled()
  expect(scenario.calls.some(call => call.pathname.endsWith('/initialize'))).toBe(false)
})

test('Template catalog failure remains visible while built-in settings templates still import', async ({ page }) => {
  const scenario = stepFixture(); scenario.freshCreation = true; scenario.catalogFailure = true
  await install(page, scenario)
  await page.getByRole('button', { name: 'Templates', exact: true }).click()
  await expect(page.getByRole('dialog', { name: 'Templates', exact: true })).toContainText('Template catalog temporarily unavailable')
  scenario.catalogFailure = false
  await page.getByRole('button', { name: 'Retry catalog', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Retry catalog', exact: true })).toHaveCount(0)
  await page.getByTestId('project-template-backward-step-teaching').click()
  await page.getByTestId('example-case-copy-name').fill('catalog_retry_case')
  await page.getByTestId('example-case-copy-submit').click()
  await expect(page.locator('.project-pill')).toHaveText('catalog_retry_case')
  expect(scenario.createAttempts).toBe(1)
  expectCleanFixture(scenario)
})

test('canceling Template import retains an unsaved editor and sends no creation request', async ({ page }) => {
  const scenario = fixture(); scenario.state.workflow.solverConfig = { ...preset, profile: preset.key }
  await install(page, scenario)
  await page.locator('.edit-menu summary').click()
  await page.locator('.edit-menu').getByRole('button', { name: 'Advanced settings', exact: true }).click()
  if (!await page.getByRole('textbox', { name: 'Configuration JSON' }).isVisible()) {
    await page.getByRole('tab', { name: 'Review & files', exact: true }).click()
    await page.getByText('Versioned configuration JSON', { exact: true }).click()
  }
  const draft = JSON.stringify({ ...scenario.state.configuration.configuration, notes: ['retain through template browsing'] })
  await page.getByRole('textbox', { name: 'Configuration JSON' }).fill(draft)
  await page.getByRole('button', { name: 'Close engineering draft' }).click()
  await page.getByRole('button', { name: 'Project Schematic', exact: true }).click()
  await page.getByRole('button', { name: 'Templates', exact: true }).click()
  await page.getByTestId('project-template-backward-step-teaching').click()
  page.once('dialog', dialog => dialog.dismiss())
  await page.getByTestId('example-case-copy-submit').click()
  expect(scenario.createAttempts).toBe(0)
  await page.getByTestId('example-case-copy-dialog').getByRole('button', { name: 'Cancel', exact: true }).click()
  await page.getByRole('button', { name: 'Close Templates', exact: true }).click()
  const child = await openProjectTab(page, 'FireFOAM Setup')
  await child.close()
  await expect(page.getByLabel('Configuration JSON', { exact: true })).toHaveValue(draft)
  expect(scenario.state.revision).toBe(initialRevision)
  expectCleanFixture(scenario)
})

test('Project navigation preserves an unsaved configuration editor without submitting it', async ({ page }) => {
  const scenario = fixture()
  scenario.state.workflow.solverConfig = { ...preset, profile: preset.key }
  await install(page, scenario)
  async function openEditor(target = page) {
    await target.locator('.edit-menu summary').click()
    await target.locator('.edit-menu').getByRole('button', { name: 'Advanced settings', exact: true }).click()
    await expect(target.getByRole('dialog', { name: 'Engineering configuration', exact: true })).toBeVisible()
    if (!await target.getByRole('textbox', { name: 'Configuration JSON' }).isVisible()) {
      await target.getByRole('tab', { name: 'Review & files', exact: true }).click()
      await target.getByText('Versioned configuration JSON', { exact: true }).click()
    }
  }
  await openEditor()
  const draft = JSON.stringify({ ...scenario.state.configuration.configuration, notes: ['keep this local text'] })
  await page.getByRole('textbox', { name: 'Configuration JSON' }).fill(draft)
  await page.getByRole('button', { name: 'Close engineering draft' }).click()
  const before = scenario.calls.filter(call => call.pathname.endsWith('/execute')).length
  await page.getByRole('button', { name: 'Project Schematic', exact: true }).click()
  const child = await openProjectTab(page, 'FireFOAM Setup')
  await openEditor(child)
  await expect(child.getByRole('textbox', { name: 'Configuration JSON' })).not.toHaveValue(draft)
  await child.getByRole('textbox', { name: 'Configuration JSON' }).fill(JSON.stringify({ ...scenario.state.configuration.configuration, notes: ['independent child draft'] }))
  const closing = child.waitForEvent('dialog')
  await child.close({ runBeforeUnload: true })
  const dialog = await closing
  expect(dialog.type()).toBe('beforeunload')
  await dialog.dismiss()
  expect(child.isClosed()).toBe(false)
  await expect(page.getByLabel('Configuration JSON', { exact: true })).toHaveValue(draft)
  await child.close()
  expect(scenario.calls.filter(call => call.pathname.endsWith('/execute')).length).toBe(before)
  expect(scenario.state.revision).toBe(initialRevision)
  expectCleanFixture(scenario)
})

test('Project layout and link deletion survive reload in the same Case', async ({ page }) => {
  const scenario = fixture()
  await install(page, scenario)
  await page.getByRole('button', { name: 'Project Schematic', exact: true }).click()
  const geometry = page.locator('[data-system="geometry"]')
  const before = await geometry.getAttribute('style')
  const title = await geometry.locator('h2').boundingBox()
  await page.mouse.move(title.x + title.width / 2, title.y + title.height / 2)
  await page.mouse.down()
  await page.mouse.move(title.x + 95, title.y + 45, { steps: 8 })
  await page.mouse.up()
  const after = await geometry.getAttribute('style')
  expect(after).not.toBe(before)
  await expect(page.locator('.connection-path')).toHaveCount(3)
  // Select the actual SVG path without relying on a particular curve midpoint.
  await page.locator('.connection-path').first().dispatchEvent('click')
  await page.getByRole('button', { name: 'Delete connection', exact: true }).click()
  await expect(page.locator('.connection-path')).toHaveCount(2)
  await visitWorkbench(page)
  await loadNamedCase(page)
  await page.getByRole('button', { name: 'Project Schematic', exact: true }).click()
  await expect(geometry).toHaveAttribute('style', after)
  await expect(page.locator('.connection-path')).toHaveCount(2)
  expectCleanFixture(scenario)
})

async function selectBundle(page) {
  await page.getByTestId('workspace-solver').click()
  await page.getByLabel('Atomic physics package').selectOption('fm-charring-rack')
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
}

test('Save Case persists versioned selection, reloads actual state and Export remains separate', async ({ page }) => {
  const scenario = fixture()
  await install(page, scenario)
  await selectBundle(page)
  await expect(page.getByText('Not saved: use Engineering draft to edit this versioned configuration.')).toHaveCount(0)
  await expect(page.getByText('Page disconnected')).toHaveCount(0)
  for (const width of [1440, 980]) {
    await page.setViewportSize({ width, height: 800 })
    const save = await page.getByRole('button', { name: 'Save', exact: true }).boundingBox()
    const check = await page.getByRole('button', { name: 'Check', exact: true }).boundingBox()
    expect(Math.abs(save.y - check.y)).toBeLessThanOrEqual(1)
    expect(Math.abs(save.height - check.height)).toBeLessThanOrEqual(1)
    expect(await page.locator('.workbench-header').evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
    await page.screenshot({ path: path.join(evidence, `header-${width}.png`) })
  }
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.locator('.save-status')).toHaveText('Saved')
  await expect(page.locator('.save-status')).toHaveAttribute('title', /Saved on server at/)
  await expect(page.getByText(/Case saved on server · revision/)).toHaveCount(0)
  expect(scenario.state.configuration.configuration.solver_selection).toEqual({ capability_bundle: 'fm-charring-rack', fire_phase: 'free_burn' })
  expect(scenario.state.revision).toBe(nextRevision)
  expect(scenario.calls.some(call => call.pathname === '/api/case/save_server' || call.pathname === '/api/case/export')).toBe(false)
  await page.locator('.file-menu summary').click()
  await page.getByRole('button', { name: 'Export Case archive' }).click()
  await expect(page.getByRole('dialog', { name: 'Export Case archive' })).toContainText('Saved server files and workflow only')
  await page.screenshot({ path: path.join(evidence, 'export-menu.png') })
  await page.getByRole('button', { name: 'Close', exact: true }).last().click()
  await visitWorkbench(page)
  try { await page.getByRole('button', { name: 'Load Case', exact: true }).click({ timeout: 15000 }) }
  catch (error) { throw new Error(error.message + '\nIsolated page: ' + await page.locator('body').innerText()) }
  await page.getByRole('row').filter({ has: page.getByText(caseName, { exact: true }) })
    .getByRole('button', { name: `Open ${caseName}`, exact: true }).click()
  await page.getByTestId('workspace-solver').click()
  await expect(page.getByLabel('Atomic physics package')).toHaveValue('fm-charring-rack')
  await expect(page.getByLabel('Fire validation stage')).toHaveValue('free_burn')
  expectCleanFixture(scenario)
})

test('revision conflict leaves the browser selection dirty', async ({ page }) => {
  const scenario = fixture(); scenario.reject = true
  await install(page, scenario)
  await selectBundle(page)
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.locator('.save-status')).toHaveText('Save failed')
  await expect(page.locator('.save-status')).toHaveAttribute('title', /Saved Case inputs changed/)
  await expect(page.getByLabel('Atomic physics package')).toHaveValue('fm-charring-rack')
  expect(scenario.state.configuration.configuration.solver_selection).toBeUndefined()
  expectCleanFixture(scenario)
})

test('changing selection during save cannot clear the newer unsaved value', async ({ page }) => {
  const scenario = fixture()
  let release
  scenario.releaseApply = new Promise(resolve => { release = resolve })
  await install(page, scenario)
  await selectBundle(page)
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.locator('.save-status')).toHaveText('Saving…')
  await expect.poll(() => scenario.calls.some(call => call.pathname === '/api/codex-bridge/execute' && !call.body.preview)).toBe(true)
  await page.getByLabel('Fire validation stage').selectOption('startup')
  release()
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  await expect(page.getByLabel('Fire validation stage')).toHaveValue('startup')
  expect(scenario.state.configuration.configuration.solver_selection.fire_phase).toBe('free_burn')
  expectCleanFixture(scenario)
})

test('recovered browser edits stay dirty without a persistent banner and remain keyboard-reviewable', async ({ page }) => {
  const scenario = fixture()
  const key = `ofw:unsaved-review:v1:${encodeURIComponent(casePath)}`
  await page.addInitScript(key => sessionStorage.setItem(key, '1'), key)
  await install(page, scenario)
  const notice = 'Browser edits existed before this page was rebuilt. Review local drafts and saved revision before continuing.'
  await expect(page.locator('.case-feedback').filter({ hasText: notice })).toHaveCount(0)
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  await expect(page.locator('.save-status')).toHaveAttribute('title', new RegExp(notice.replaceAll('.', '\\.')))
  const review = page.locator('.save-status').getByRole('button', { name: 'Review unsaved changes' })
  await review.focus()
  await page.keyboard.press('Enter')
  const dialog = page.getByRole('dialog', { name: 'Unsaved changes details' })
  await expect(dialog).toBeVisible()
  await expect(dialog).toContainText(notice)
  await expect(dialog).toContainText('may not be recoverable')
  await dialog.getByRole('button', { name: 'Close', exact: true }).click()
  expect(await page.evaluate(key => sessionStorage.getItem(key), key)).toBe('1')
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  await page.screenshot({ path: path.join(evidence, 'recovery-status.png') })
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.locator('.save-status')).toHaveText('Save failed')
  await expect(page.locator('.save-status')).toHaveAttribute('title', /Earlier browser edits need review/)
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute')).toEqual([])
  expect(await page.evaluate(key => sessionStorage.getItem(key), key)).toBe('1')
  expectCleanFixture(scenario)
})

test.afterAll(() => { console.log(`Isolated Save Case screenshots: ${evidence}`) })


test('external saved revision is reviewed beside Save without clearing local edits', async ({ page }) => {
  await page.setViewportSize({ width: 1016, height: 800 })
  const scenario = fixture()
  await install(page, scenario)
  await page.getByRole('button', { name: 'Connections', exact: true }).click()
  await expect(page.locator('.connection-dialog .workspace')).toContainText(caseName)
  await page.getByRole('button', { name: 'Close connections' }).click()
  await selectBundle(page)
  scenario.state.revision = nextRevision
  await expect(page.locator('.save-status')).toHaveAttribute('title', /Saved Case changed/, { timeout: 10000 })
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  await expect(page.locator('.header-actions > .conflict')).toHaveCount(0)
  await expect(page.getByRole('region', { name: 'Properties', exact: true })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Viewport', exact: true })).toBeVisible()
  expect(await page.locator('.workbench-header').evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
  await page.screenshot({ path: path.join(evidence, 'external-review-1016.png') })
  await page.locator('.save-status').getByRole('button').click()
  const dialog = page.getByRole('dialog', { name: 'Unsaved changes details' })
  await expect(dialog.getByTestId('saved-revision-review')).toContainText('Saved Case changed; review')
  await dialog.getByRole('button', { name: 'Review saved Case and local draft' }).click()
  await expect(page.getByRole('button', { name: 'Reload saved Case', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Close connections' }).click()
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute')).toEqual([])
  expectCleanFixture(scenario)
})

async function loadNamedCase(page, name = caseName) {
  try { await page.getByRole('button', { name: 'Load Case', exact: true }).click({ timeout: 15000 }) }
  catch (error) { throw new Error(error.message + '\nIsolated page: ' + await page.locator('body').innerText()) }
  await page.getByRole('row').filter({ has: page.getByText(name, { exact: true }) })
    .getByRole('button', { name: `Open ${name}`, exact: true }).click()
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toBeEnabled()
}

test('adopted geometry refreshes a clean Workbench tab and protects an unsaved engineering editor', async ({ page }) => {
  const scenario = fixture()
  await page.route('**/api/results/static/Case_A/bracket.stl', route => route.fulfill({ contentType: 'model/stl', body:
    'solid bracket\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid bracket\n' }))
  scenario.state.workflow.solverConfig = { ...preset, profile: preset.key }
  scenario.state.workflow.geometry.params = { source: 'geometry-studio', studio_revision: 'r000001', modules: [] }
  await install(page, scenario)
  const publisher = await page.context().newPage()
  await publisher.goto(url)
  const notify = async () => publisher.evaluate(() => {
    const channel = new BroadcastChannel('ofw:geometry-revisions:v1')
    channel.postMessage({ type: 'geometry-adopted', case_path: '/tmp/ofw-isolated-save-test/Case_A', revision: 'r000002' }); channel.close()
  })
  const loads = () => scenario.calls.filter(call => call.pathname === '/api/case/load').length
  const initialLoads = loads()
  scenario.geometryActive = 'r000002'
  scenario.state.workflow.geometry.params.studio_revision = 'r000002'
  scenario.state.workflow.geometry.params.modules = [{ name: 'bracket', source_label: 'Adopted bracket', faces: [], bbox_min: [0, 0, 0], bbox_max: [1, 1, 1] }]
  await notify()
  await expect.poll(loads).toBeGreaterThan(initialLoads)
  const geometryHeader = page.locator('nav.tree-nav').getByRole('button', { name: /^[▾▸]?\s*Geometry$/, exact: true })
  if (await geometryHeader.getAttribute('aria-expanded') === 'false') await geometryHeader.click()
  const expandSource = page.getByRole('button', { name: /^Expand source / })
  if (await expandSource.count()) await expandSource.first().click()
  await expect(page.locator('nav.tree-nav').getByText('Adopted bracket', { exact: true })).toHaveCount(1)
  await expect(page.getByTestId('geometry-revision-review')).toHaveCount(0)
  await page.locator('.edit-menu summary').click()
  await page.locator('.edit-menu').getByRole('button', { name: 'Advanced settings', exact: true }).click()
  if (!await page.getByRole('textbox', { name: 'Configuration JSON' }).isVisible()) { await page.getByRole('tab', { name: 'Review & files', exact: true }).click(); await page.getByText('Versioned configuration JSON', { exact: true }).click() }
  const draft = JSON.stringify({ ...scenario.state.configuration.configuration, notes: ['keep this exact local draft'] })
  await page.getByRole('textbox', { name: 'Configuration JSON' }).fill(draft)
  const cleanLoads = loads()
  scenario.geometryActive = 'r000003'; scenario.state.workflow.geometry.params.studio_revision = 'r000003'
  await notify()
  await expect(page.getByTestId('geometry-revision-review')).toBeVisible()
  await expect(page.getByLabel('Configuration JSON', { exact: true })).toHaveValue(draft)
  expect(loads()).toBe(cleanLoads)
  await page.getByRole('button', { name: 'Close engineering draft' }).click()
  page.once('dialog', dialog => dialog.dismiss())
  await page.getByRole('button', { name: 'Reload saved Case…', exact: true }).click()
  await page.locator('.edit-menu summary').click()
  await page.locator('.edit-menu').getByRole('button', { name: 'Advanced settings', exact: true }).click()
  await expect(page.getByLabel('Configuration JSON', { exact: true })).toHaveValue(draft)
  expect(loads()).toBe(cleanLoads)
  await publisher.close()
  expect(scenario.calls.filter(call => /execute|blockmesh\/generate|solver\/run/.test(call.pathname))).toEqual([])
  expectCleanFixture(scenario)
})
async function storedWorkflow(page) {
  return page.evaluate(() => Object.keys(sessionStorage).filter(key => key.startsWith('ofw:workflow-draft:v1:'))
    .map(key => ({ key, text: sessionStorage.getItem(key) })))
}
async function recoveryDialog(page) {
  await page.locator('.save-status').getByRole('button').click()
  return page.getByRole('dialog', { name: 'Unsaved changes details' })
}

test('FM workflow draft refresh requires explicit local restore and sends no save', async ({ page }) => {
  const scenario = fixture()
  await install(page, scenario); await selectBundle(page)
  await expect.poll(async () => (await storedWorkflow(page)).length).toBe(1)
  const savedDraft = JSON.parse((await storedWorkflow(page))[0].text)
  expect(savedDraft.baseRevision).toBe(initialRevision)
  expect(savedDraft.identity.workspace_id).toBe('isolated-workspace')
  await visitWorkbench(page); await loadNamedCase(page)
  await page.getByTestId('workspace-solver').click()
  await expect(page.getByLabel('Atomic physics package')).toHaveValue('')
  const dialog = await recoveryDialog(page)
  const recovery = dialog.getByRole('region', { name: 'Workflow draft recovery' })
  await expect(recovery.getByRole('table', { name: 'Draft changes' })).toContainText('Physics package')
  await expect(recovery.getByRole('table')).toContainText('FM charring rack')
  expect(await recovery.innerText()).not.toContain(initialRevision)
  expect(await recovery.innerText()).not.toContain('baseRevision')
  await recovery.getByText('Technical details', { exact: true }).click()
  await expect(recovery).toContainText(initialRevision)
  await recovery.getByText('Technical details', { exact: true }).click()
  await page.screenshot({ path: path.join(evidence, 'workflow-recovery.png') })
  await dialog.getByRole('button', { name: 'Restore draft', exact: true }).click()
  await dialog.getByRole('button', { name: 'Close', exact: true }).click()
  await expect(page.getByLabel('Atomic physics package')).toHaveValue('fm-charring-rack')
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  expect(scenario.calls.filter(call => ['/api/codex-bridge/execute', '/api/case/checkpoint'].includes(call.pathname))).toEqual([])
  expectCleanFixture(scenario)
})

test('stale workflow recovery shows base values and blocks restore until explicit discard', async ({ page }) => {
  const scenario = fixture()
  await install(page, scenario); await selectBundle(page)
  await expect.poll(async () => (await storedWorkflow(page)).length).toBe(1)
  scenario.state.revision = nextRevision
  await visitWorkbench(page); await loadNamedCase(page)
  const dialog = await recoveryDialog(page)
  await expect(dialog).toContainText('Saved revision changed')
  await expect(dialog).toContainText(initialRevision.slice(0, 8))
  await expect(dialog).toContainText(nextRevision.slice(0, 8))
  await expect(dialog.getByRole('button', { name: 'Restore draft', exact: true })).toBeDisabled()
  await dialog.getByRole('button', { name: 'Discard stored workflow draft' }).click()
  expect(await storedWorkflow(page)).toEqual([])
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute')).toEqual([])
  expectCleanFixture(scenario)
})

test('Case A stored draft never appears in B and is offered again on A reselect', async ({ page }) => {
  const scenario = fixture()
  const b = JSON.parse(JSON.stringify(scenario.state))
  b.case_id = 'case-b'; b.case_path = '/tmp/ofw-isolated-save-test/Case_B'; b.name = 'Case_B'
  b.workflow.caseName = b.name; b.workflow.geometry.case_path = b.case_path; b.workflow.geometry.case_name = b.name
  scenario.cases = [scenario.state, b]
  await install(page, scenario); await selectBundle(page)
  await expect.poll(async () => (await storedWorkflow(page)).length).toBe(1)
  await loadNamedCase(page, b.name)
  await page.getByTestId('workspace-solver').click()
  await expect(page.getByLabel('Atomic physics package')).toHaveValue('')
  await expect(page.locator('.save-status')).not.toBeVisible()
  await loadNamedCase(page)
  const dialog = await recoveryDialog(page)
  await expect(dialog.getByRole('button', { name: 'Restore draft', exact: true })).toBeEnabled()
  expect((await storedWorkflow(page)).length).toBe(1)
  expectCleanFixture(scenario)
})

test('newer selection survives save acknowledgement and reload with the acknowledged base revision', async ({ page }) => {
  const scenario = fixture(); let release
  scenario.releaseApply = new Promise(resolve => { release = resolve })
  await install(page, scenario); await selectBundle(page)
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.poll(() => scenario.calls.some(call => call.pathname === '/api/codex-bridge/execute' && !call.body.preview)).toBe(true)
  await page.getByLabel('Fire validation stage').selectOption('startup'); release()
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  await expect.poll(async () => JSON.parse((await storedWorkflow(page))[0].text).baseRevision).toBe(nextRevision)
  await visitWorkbench(page); await loadNamedCase(page)
  const dialog = await recoveryDialog(page)
  await expect(dialog.getByRole('button', { name: 'Restore draft', exact: true })).toBeEnabled()
  await dialog.getByRole('button', { name: 'Restore draft', exact: true }).click()
  await dialog.getByRole('button', { name: 'Close', exact: true }).click()
  await page.getByTestId('workspace-solver').click()
  await expect(page.getByLabel('Fire validation stage')).toHaveValue('startup')
  expectCleanFixture(scenario)
})

test('corrupt workflow storage stays reviewable without claiming recoverable values', async ({ page }) => {
  const scenario = fixture()
  await install(page, scenario); await selectBundle(page)
  await expect.poll(async () => (await storedWorkflow(page)).length).toBe(1)
  const [{ key }] = await storedWorkflow(page)
  await page.evaluate(key => sessionStorage.setItem(key, '{broken'), key)
  await visitWorkbench(page); await loadNamedCase(page)
  const dialog = await recoveryDialog(page)
  await expect(dialog).toContainText('unavailable or corrupt')
  await expect(dialog.getByRole('button', { name: 'Restore draft', exact: true })).toHaveCount(0)
  expect(await page.evaluate(key => sessionStorage.getItem(key), key)).toBe('{broken')
  await dialog.getByRole('button', { name: 'Discard stored workflow draft' }).click()
  expect(await storedWorkflow(page)).toEqual([])
  expectCleanFixture(scenario)
})

test('full storage keeps local edits and reports that workflow recovery is not guaranteed', async ({ page }) => {
  await page.addInitScript(() => {
    const set = Storage.prototype.setItem
    Storage.prototype.setItem = function(key, value) {
      if (key.startsWith('ofw:workflow-draft:v1:')) throw new DOMException('full', 'QuotaExceededError')
      return set.call(this, key, value)
    }
  })
  const scenario = fixture()
  await install(page, scenario); await selectBundle(page)
  const dialog = await recoveryDialog(page)
  await expect(dialog).toContainText('recovery is not guaranteed')
  await expect(dialog.getByText('Supported workflow edits are stored in this browser tab, not saved on the server.', { exact: true })).toHaveCount(0)
  expect(await storedWorkflow(page)).toEqual([])
  expectCleanFixture(scenario)
})


test('current local changes block restore without overwriting the earlier stored draft', async ({ page }) => {
  const scenario = fixture()
  await install(page, scenario); await selectBundle(page)
  const before = await storedWorkflow(page)
  await visitWorkbench(page); await loadNamedCase(page)
  await page.getByTestId('workspace-solver').click()
  await page.getByLabel('Atomic physics package').selectOption('fm-charring-rack')
  await page.getByLabel('Fire validation stage').selectOption('startup')
  const dialog = await recoveryDialog(page)
  await expect(dialog.getByRole('button', { name: 'Restore draft', exact: true })).toBeDisabled()
  await expect(dialog).toContainText('Current local edits must be reviewed first')
  expect(await storedWorkflow(page)).toEqual(before)
  expectCleanFixture(scenario)
})

test('an unrelated snapshot edit during solver save remains dirty and recoverable', async ({ page }) => {
  const scenario = fixture(); let release
  scenario.releaseApply = new Promise(resolve => { release = resolve })
  await install(page, scenario); await selectBundle(page)
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.poll(() => scenario.calls.some(call => call.pathname === '/api/codex-bridge/execute' && !call.body.preview)).toBe(true)
  await expect(page.getByRole('button', { name: 'Check', exact: true })).toBeDisabled()
  await page.getByTestId('monitor-add-capability').click()
  await page.getByRole('menuitem', { name: 'Add Volume snapshots' }).click()
  await page.getByRole('region', { name: 'Properties', exact: true }).getByRole('spinbutton').fill('25')
  release()
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  await expect(page.getByRole('button', { name: 'Check', exact: true })).toBeEnabled()
  await expect.poll(async () => JSON.parse((await storedWorkflow(page))[0].text).baseRevision).toBe(nextRevision)
  const stored = JSON.parse((await storedWorkflow(page))[0].text)
  expect(stored.changes.find(row => row.field === 'snapshots').value.interval).toBe(25)
  expectCleanFixture(scenario)
})

test('configuration save does not acknowledge or delete a pending workflow draft', async ({ page }) => {
  const scenario = fixture()
  await install(page, scenario); await selectBundle(page)
  const before = await storedWorkflow(page)
  await visitWorkbench(page); await loadNamedCase(page)
  await page.locator('.edit-menu summary').click()
  await page.locator('.edit-menu').getByRole('button', { name: 'Advanced settings', exact: true }).click()
  await page.getByRole('tab', { name: 'Review & files', exact: true }).click()
  await page.getByText('Versioned configuration JSON', { exact: true }).click()
  const input = page.getByRole('textbox', { name: 'Configuration JSON' })
  await expect(input).toHaveValue(/unchanged/)
  await input.fill(JSON.stringify({ ...scenario.state.configuration.configuration, notes: ['independent configuration edit'] }))
  await page.getByRole('button', { name: 'Preview changes', exact: true }).click()
  await page.getByRole('button', { name: 'Save configuration', exact: true }).click()
  await expect.poll(() => scenario.state.revision).toBe(nextRevision)
  await page.getByRole('button', { name: 'Close engineering draft' }).click()
  expect(await storedWorkflow(page)).toEqual(before)
  const dialog = await recoveryDialog(page)
  await expect(dialog).toContainText('Saved revision changed', { timeout: 10000 })
  await expect(dialog.getByRole('button', { name: 'Restore draft', exact: true })).toBeDisabled()
  expectCleanFixture(scenario)
})


function flowFixture() {
  const scenario = fixture()
  const configuration = boxConfiguration({ ...starterBoxForm(), profile: flowPreset.key })
  scenario.state.configuration = { schema_version: 1, configuration, preparation: { status: 'not_prepared' } }
  scenario.state.workflow.configurationDraft = configuration
  scenario.state.workflow.solverConfig = { profile: flowPreset.key, application: flowPreset.application, openfoam_version: flowPreset.openfoam_version }
  scenario.state.workflow.snapshots = { enabled: false, interval: 100 }
  return scenario
}

function inletFixture() {
  const scenario = flowFixture()
  const configuration = boxConfiguration({ ...starterBoxForm(), profile: flowPreset.key,
    width: 0.04, height: 0.01, ny: 12, nz: 2, endTime: 0.04,
    inletMode: 'ramp_parabolic', inletSchedule: [[0, 0], [0.01, 0], [0.02, 0.02], [0.04, 0.02]],
  })
  scenario.state.configuration.configuration = configuration
  scenario.state.workflow.configurationDraft = configuration
  scenario.state.workflow.labels = configuration.boundaries.map(row => ({ patch: row.name, role: row.parameters.role.value }))
  scenario.state.case_status.mesh_boundary_patches = configuration.boundaries.map(row => ({ name: row.name, type: 'patch', n_faces: 24 }))
  scenario.state.case_status.native_boundary_conditions = Object.fromEntries(configuration.boundaries.map(row => [row.name, {
    U: { type: row.target === 'xmin' ? 'timeVaryingMappedFixedValue' : 'zeroGradient', source: '0/U' },
    p: { type: row.target === 'xmax' ? 'fixedValue' : 'zeroGradient', source: '0/p' },
  }]))
  return scenario
}

test('context inlet Properties shares guarded draft, renders ramp and clears on patch change', async ({ page }) => {
  await page.setViewportSize({ width: 980, height: 900 })
  await page.addInitScript(() => localStorage.setItem('visioncfd:layout:v2', JSON.stringify({ leftTopHeight: 260, leftWidth: 280 })))
  const scenario = inletFixture()
  await install(page, scenario)
  await expect(page.getByRole('button', { name: /^Manual setup/ })).toHaveCount(0)
  await page.getByRole('button', { name: /^boundary_xmin/ }).first().click()
  const panel = page.getByTestId('boundary-inlet-properties')
  await expect(panel).toContainText('0.0200 m/s mean')
  await expect(panel).toContainText('0.0300 m/s peak')
  await expect(panel).toContainText('0.020 s · +X')
  await expect(panel).not.toContainText('Inlet U')
  await expect(panel).not.toContainText('Y origin')
  await expect(panel).toContainText('Y = 0 to 0.04 m')
  await expect(panel.getByRole('img')).toHaveCount(2)
  const fields = page.getByTestId('native-patch-fields')
  await expect(fields).toContainText('Boundary fields')
  await expect(fields).toContainText('inlet')
  await expect(fields.getByRole('button', {name: /^U Velocity timeVaryingMappedFixedValue/})).toHaveAttribute('aria-pressed', 'true')
  await expect(fields.getByRole('button', {name: 'Open in VS Code'})).toBeVisible()
  await expect(fields.getByRole('button', {name: 'Change type'})).toHaveCount(0)
  expect(await fields.evaluate(el => Boolean(el.compareDocumentPosition(document.querySelector('[data-testid="boundary-inlet-properties"]')) & Node.DOCUMENT_POSITION_FOLLOWING))).toBe(true)
  await expect(page.getByRole('region', { name: 'Properties', exact: true })).not.toContainText('Field types do not establish')
  await expect(page.getByRole('region', { name: 'Properties', exact: true })).not.toContainText('targets this exact mesh patch')
  await expect(panel.getByTestId('boundary-explanation')).toContainText('0-0.01 s: zero')
  await expect(panel.getByTestId('boundary-explanation')).toContainText('0.01-0.02 s: linear ramp to mean 0.02 m/s')
  await expect(panel.getByTestId('boundary-explanation')).toContainText('1.5 times the mean')
  expect(await fields.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
  await panel.getByRole('img', { name: 'Inlet speed versus Y position' }).scrollIntoViewIfNeeded()
  const yPlot = await panel.getByRole('img', { name: 'Inlet speed versus Y position' }).boundingBox()
  expect(yPlot.y).toBeGreaterThanOrEqual(0)
  expect(yPlot.height).toBeGreaterThan(130)
  expect(yPlot.y + yPlot.height).toBeLessThanOrEqual(900)
  await page.screenshot({ path: path.join(evidence, 'inlet-preview-980.png') })
  await page.setViewportSize({ width: 1600, height: 1000 })
  await page.screenshot({ path: path.join(evidence, 'inlet-preview-desktop.png') })
  await page.setViewportSize({ width: 980, height: 900 })
  await fields.getByRole('button', { name: 'Open in VS Code' }).click()
  await page.getByRole('button', { name: 'View source', exact: true }).click()
  await expect(page.getByText('Boundary field source', { exact: true })).toBeVisible()
  const source = page.locator('section').filter({ has: page.locator('textarea[spellcheck="false"]') }).last()
  await expect(source.getByRole('textbox')).toHaveValue(/boundary_xmin/)
  const read = scenario.calls.find(call => call.pathname === '/api/solver/source/file/read')
  expect(read.body).toEqual({ case_path: casePath, context: 'bc:boundary_xmin', relative_path: '0/U' })
  await source.getByRole('button', { name: 'Close source editor', exact: true }).click()
  await expect(panel.getByRole('slider')).toHaveCount(0)
  await expect.poll(() => page.locator('.save-status:visible').allTextContents()).not.toContain('Unsaved changes')
  await panel.getByLabel('Edit boundary', { exact: true }).click()
  await panel.getByRole('button', { name: 'Add time sample' }).click()
  await expect(panel.getByLabel(/^Mean speed sample/)).toHaveCount(5)
  await expect(panel.getByLabel('Time sample 4', { exact: true })).toHaveValue('0.03')
  await panel.getByRole('button', { name: 'Remove time sample 4' }).click()
  await panel.getByLabel('Mean speed sample 3').fill('0.025')
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute')).toEqual([])
  expect(scenario.state.configuration.configuration.inlet_function.time_values_s_mps[2][1]).toBe(0.02)
  await panel.getByLabel('Time sample 3', { exact: true }).fill('0.005')
  await expect(panel.getByRole('alert')).toContainText('increase strictly')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.locator('.save-status')).toHaveText('Save failed')
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute')).toEqual([])
  await panel.getByLabel('Time sample 3', { exact: true }).fill('0.02')
  await expect(panel.getByRole('alert')).toHaveCount(0)
  await page.getByRole('button', { name: /^boundary_xmax/ }).first().click()
  await expect(panel).toHaveCount(0)
  await page.getByRole('button', { name: /^boundary_xmin/ }).first().click()
  await page.getByLabel('Edit boundary', { exact: true }).click()
  await expect(panel.getByLabel('Mean speed sample 3')).toHaveValue('0.025')
  expect(await panel.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
  await page.screenshot({ path: path.join(evidence, 'inlet-properties-980.png') })
  expectCleanFixture(scenario)
})

test('unclassified native patch does not infer a role or inherit inlet explanation', async ({ page }) => {
  const scenario = inletFixture()
  scenario.state.workflow.labels = []
  scenario.state.configuration.configuration.boundaries = scenario.state.configuration.configuration.boundaries.filter(row => row.name !== 'boundary_xmax')
  scenario.state.configuration.configuration.notes = ['Global Case note that must not appear as a boundary explanation']
  await install(page, scenario)
  await page.getByRole('button', { name: /^boundary_xmin/ }).first().click()
  await expect(page.getByTestId('boundary-explanation')).toBeVisible()
  await page.getByRole('button', { name: /^boundary_xmax/ }).first().click()
  await expect(page.getByTestId('native-patch-fields')).not.toContainText('Role not classified')
  await expect(page.getByTestId('native-patch-fields')).toContainText('fixedValue')
  const nativeFields = page.getByTestId('native-patch-fields')
  await expect(nativeFields.locator('.boundary-mesh, details')).toHaveCount(0)
  const toggle = nativeFields.getByRole('button', { name: 'Boundary fields', exact: true })
  await toggle.click()
  await expect(toggle).toHaveAttribute('aria-expanded', 'false')
  await expect(nativeFields.locator('.boundary-fields')).toBeHidden()
  await toggle.click()
  await expect(nativeFields.locator('.boundary-fields')).toBeVisible()
  await expect(nativeFields.getByRole('button', { name: 'Refresh fields' })).toBeVisible()
  await expect(nativeFields.getByRole('button', { name: 'Open in VS Code' })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Properties', exact: true })).not.toContainText('Boundary details')
  await expect(page.getByTestId('boundary-explanation')).toHaveCount(0)
  await expect(page.getByTestId('inlet-physical-preview')).toHaveCount(0)
  await expect(page.getByRole('region', { name: 'Properties', exact: true })).not.toContainText('Global Case note')
  delete scenario.state.case_status.native_boundary_conditions.boundary_xmax
  await loadNamedCase(page)
  await page.getByRole('button', { name: /^boundary_xmax/ }).first().click()
  await expect(page.getByTestId('native-patch-fields')).toContainText('Field conditions have not been recorded')
  expectCleanFixture(scenario)
})

test('header file menu dismisses without swallowing normal selection or inside actions', async ({ page }) => {
  const scenario = inletFixture()
  await install(page, scenario)
  const menu = page.locator('.file-menu')
  const toggle = page.locator('.file-menu summary')
  await toggle.click()
  await expect(menu).toHaveAttribute('open', '')
  await page.getByRole('button', { name: /^boundary_xmin/ }).first().click()
  await expect(menu).not.toHaveAttribute('open')
  await expect(page.getByTestId('inlet-physical-preview')).toBeVisible()
  await toggle.click()
  await page.getByRole('region', { name: 'Viewport', exact: true }).click({ position: { x: 20, y: 60 } })
  await expect(menu).not.toHaveAttribute('open')
  await toggle.click()
  await page.keyboard.press('Escape')
  await expect(menu).not.toHaveAttribute('open')
  await page.locator('.edit-menu summary').click()
  await page.locator('.edit-menu').getByRole('button', { name: 'Advanced settings', exact: true }).click()
  await expect(menu).not.toHaveAttribute('open')
  await expect(page.getByRole('dialog', { name: 'Engineering configuration', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Close engineering draft' }).click()
  await toggle.click()
  await expect(menu).toHaveAttribute('open', '')
  expectCleanFixture(scenario)
})

test('Workspace menus retain the quick actions and show Case tasks and version help', async ({ page }) => {
  const scenario = inletFixture()
  await install(page, scenario)
  const caseJobs = []
  await page.route('**/api/solver/jobs?**', route => {
    caseJobs.push(new URL(route.request().url()).searchParams.get('case_path'))
    return route.fulfill({ json: { jobs: [{ id: 'mesh-1', status: 'done', extra: { kind: 'mesh' }, started_at: 1794320000 }] } })
  })
  const header = page.locator('.workbench-header')
  await expect(header.getByRole('button', { name: 'Save', exact: true })).toBeVisible()
  await expect(header.getByRole('button', { name: 'Check', exact: true })).toBeVisible()
  await header.locator('.view-menu summary').click()
  await header.getByRole('button', { name: 'Task Manager', exact: true }).click()
  const tasks = page.getByRole('dialog', { name: 'Task Manager' })
  await expect(tasks).toContainText('mesh-1')
  await expect(tasks).toContainText('Completed')
  expect(caseJobs).toEqual([casePath])
  await tasks.getByRole('button', { name: 'Close', exact: true }).click()
  await header.locator('.help-menu summary').click()
  await header.getByRole('button', { name: 'About OpenFOAM Workbench' }).click()
  const about = page.getByRole('dialog', { name: 'Version details' })
  await expect(about).toContainText('Interface version ' + release.version)
  await about.getByRole('button', { name: 'Close', exact: true }).click()
  await header.locator('.help-menu summary').click()
  await header.getByRole('button', { name: 'Check for Updates…', exact: true }).click()
  await expect(page.getByRole('dialog', { name: 'Help', exact: true })).toContainText('Could not check this interface build')
  expectCleanFixture(scenario)
})

test('context inlet header Save persists through the existing preview and native conflict guard', async ({ page }) => {
  const scenario = inletFixture(); scenario.nativeConflict = true
  const original = structuredClone(scenario.state.configuration.configuration)
  await install(page, scenario)
  await page.getByRole('button', { name: /^boundary_xmin/ }).first().click()
  const panel = page.getByTestId('boundary-inlet-properties')
  await panel.getByLabel('Edit boundary', { exact: true }).click()
  await panel.getByLabel('Mean speed sample 3').fill('0.025')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.poll(() => page.locator('.save-status:visible').allTextContents()).not.toContain('Save failed')
  await expect.poll(() => scenario.state.revision).toBe(nextRevision)
  expect(scenario.state.configuration.configuration.inlet_function.time_values_s_mps[2][1]).toBe(0.025)
  expect(scenario.state.configuration.configuration.parameters).toEqual(original.parameters)
  expect(scenario.state.configuration.configuration.geometry).toEqual(original.geometry)
  expect(scenario.state.configuration.configuration.notes).toEqual(original.notes)
  const writes = scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute')
  expect(writes.slice(0, 2).map(call => call.body.preview)).toEqual([true, false])
  expect(writes.slice(0, 2).every(call => call.body.expected_revision === initialRevision)).toBe(true)
  await expect(page.locator('.save-status')).toContainText('files pending')
  expect(writes.some(call => call.body.action.kind === 'prepare_case' && !call.body.preview)).toBe(false)
  expectCleanFixture(scenario)
})

test('another Case fixed inlet cannot inherit a schedule and returning retains unsaved boundary edits', async ({ page }) => {
  const scenario = inletFixture()
  const other = structuredClone(scenario.state)
  other.case_id = 'case-b'; other.case_path = '/tmp/ofw-isolated-save-test/Case_B'; other.name = 'Fixed inlet Case B'
  other.workflow.geometry.case_path = other.case_path
  other.configuration.configuration = boxConfiguration({ ...starterBoxForm(), profile: flowPreset.key })
  other.workflow.configurationDraft = other.configuration.configuration
  scenario.cases = [scenario.state, other]
  await install(page, scenario)
  await page.getByRole('button', { name: /^boundary_xmin/ }).first().click()
  await page.getByLabel('Edit boundary', { exact: true }).click()
  await page.getByLabel('Mean speed sample 3').fill('0.025')
  await loadNamedCase(page, other.name)
  await page.getByRole('button', { name: /^boundary_xmin/ }).first().click()
  await expect(page.getByTestId('inlet-physical-preview')).toHaveCount(0)
  await page.getByLabel('Edit boundary', { exact: true }).click()
  await expect(page.getByTestId('boundary-inlet-properties').getByLabel('Ux', { exact: true })).toHaveValue('0.02')
  await loadNamedCase(page)
  await page.getByRole('button', { name: /^boundary_xmin/ }).first().click()
  await page.getByLabel('Edit boundary', { exact: true }).click()
  await expect(page.getByLabel('Mean speed sample 3')).toHaveValue('0.025')
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute')).toEqual([])
  expectCleanFixture(scenario)
})

test('buoyant fixed inlet offers speed editing but no unsupported time function choices', async ({ page }) => {
  const scenario = inletFixture()
  const config = boxConfiguration({ ...starterBoxForm(), profile: 'buoyantPimpleFoam-v2206', initialPressure: 101325, outletPressure: 101325 })
  scenario.state.configuration.configuration = config
  scenario.state.workflow.configurationDraft = config
  await install(page, scenario)
  await page.getByRole('button', { name: /^boundary_xmin/ }).first().click()
  await page.getByLabel('Edit boundary', { exact: true }).click()
  await expect(page.getByLabel('Velocity profile', { exact: true })).toHaveCount(0)
  await expect(page.getByTestId('inlet-physical-preview')).toHaveCount(0)
  const ux = page.getByTestId('boundary-inlet-properties').getByLabel('Ux', { exact: true })
  await ux.fill('-0.02')
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  await expect(page.getByTestId('boundary-inlet-properties').getByRole('alert')).toHaveCount(0)
  await expect(ux).not.toHaveAttribute('min')
  await expect(ux).not.toHaveAttribute('max')
  expectCleanFixture(scenario)
})

test('unsupported saved inlet is explicit and cannot invent a curve or simplified editor', async ({ page }) => {
  const scenario = inletFixture()
  scenario.state.configuration.configuration.inlet_function.direction = 'negative_x'
  await install(page, scenario)
  await page.getByRole('button', { name: /^boundary_xmin/ }).first().click()
  await expect(page.getByTestId('boundary-inlet-properties')).toContainText('not supported by this preview')
  await expect(page.getByTestId('inlet-physical-preview')).toHaveCount(0)
  await expect(page.getByTestId('boundary-inlet-edit')).toHaveCount(0)
  expectCleanFixture(scenario)
})
async function editCadence(page, interval = '25', enabled = true) {
  await page.getByTestId('monitor-add-capability').click()
  await page.getByRole('menuitem', { name: 'Add Volume snapshots' }).click()
  await page.getByRole('checkbox', { name: 'Save full 3D snapshot every N time-steps' }).setChecked(enabled)
  await page.getByLabel('Snapshot interval (time-steps)', { exact: true }).fill(interval)
}

test('volume output Save reload and disable retain the seconds cadence with native files pending', async ({ page }) => {
  const scenario = flowFixture()
  const seconds = scenario.state.configuration.configuration.parameters.write_interval.value
  await install(page, scenario); await editCadence(page)
  await expect(page.getByRole('region', { name: 'Properties', exact: true })).toContainText('reviewed preparation updates native files')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.locator('.save-status')).toHaveText('Settings saved · files pending')
  expect(scenario.state.configuration.configuration.field_output).toEqual({ enabled: true, interval_steps: 25 })
  expect(scenario.calls.filter(row => row.pathname === '/api/codex-bridge/execute')).toHaveLength(2)
  expect(await storedWorkflow(page)).toEqual([])
  await visitWorkbench(page); await loadNamedCase(page)
  await page.getByTestId('monitor-snapshots-node').click()
  await expect(page.getByLabel('Snapshot interval (time-steps)', { exact: true })).toHaveValue('25')
  await expect(page.getByRole('checkbox', { name: 'Save full 3D snapshot every N time-steps' })).toBeChecked()
  const panel = page.getByRole('region', { name: 'Properties', exact: true })
  await expect(panel.getByText('Estimate', { exact: true })).toHaveCount(0)
  await expect(panel.locator('details').filter({ has: page.getByText('Output details', { exact: true }) })).not.toHaveAttribute('open')
  await page.screenshot({ path: path.join(evidence, 'field-output-saved.png') })
  await page.getByRole('checkbox', { name: 'Save full 3D snapshot every N time-steps' }).uncheck()
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.locator('.save-status')).toHaveText('Settings saved · files pending')
  expect(scenario.state.configuration.configuration.field_output).toEqual({ enabled: false, interval_steps: 25 })
  expect(scenario.state.configuration.configuration.parameters.write_interval.value).toBe(seconds)
  expect(scenario.calls.filter(row => row.pathname === '/api/codex-bridge/execute').every(row => row.body.action.kind === 'save_case_configuration')).toBe(true)
  expectCleanFixture(scenario)
})

test('solver selection and volume output save together in one reviewed transaction', async ({ page }) => {
  const scenario = fixture()
  await install(page, scenario)
  await page.getByTestId('workspace-solver').click()
  await page.getByLabel('Solver capability profile').selectOption(flowPreset.key)
  await editCadence(page, '12')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.locator('.save-status')).toHaveText('Settings saved · files pending')
  const writes = scenario.calls.filter(row => row.pathname === '/api/codex-bridge/execute')
  expect(writes).toHaveLength(2)
  expect(writes[0].body.preview).toBe(true)
  expect(writes[1].body.action.configuration.solver_profile).toBe(flowPreset.key)
  expect(writes[1].body.action.configuration.field_output).toEqual({ enabled: true, interval_steps: 12 })
  await visitWorkbench(page); await loadNamedCase(page)
  await page.getByTestId('monitor-snapshots-node').click()
  await expect(page.getByLabel('Snapshot interval (time-steps)', { exact: true })).toHaveValue('12')
  expectCleanFixture(scenario)
})

test('newer volume interval during Save stays dirty and recoverable', async ({ page }) => {
  const scenario = flowFixture(); let release
  scenario.releaseApply = new Promise(resolve => { release = resolve })
  await install(page, scenario); await editCadence(page)
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.poll(() => scenario.calls.some(row => row.pathname === '/api/codex-bridge/execute' && !row.body.preview)).toBe(true)
  await page.getByLabel('Snapshot interval (time-steps)', { exact: true }).fill('40'); release()
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  expect(scenario.state.configuration.configuration.field_output.interval_steps).toBe(25)
  const draft = JSON.parse((await storedWorkflow(page))[0].text)
  expect(draft.baseRevision).toBe(nextRevision)
  expect(draft.changes.find(row => row.field === 'snapshots')).toMatchObject({ base: { enabled: true, interval: 25 }, value: { enabled: true, interval: 40 } })
  expectCleanFixture(scenario)
})

test('invalid cadence and unsupported profile remain unsaved without a transaction', async ({ page }) => {
  const scenario = flowFixture()
  await install(page, scenario); await editCadence(page, '')
  await expect(page.getByLabel('Snapshot interval (time-steps)', { exact: true })).toHaveValue('')
  await expect(page.getByText('Enter a positive whole number of time-steps.', { exact: true })).toBeVisible()
  await page.getByLabel('Snapshot interval (time-steps)', { exact: true }).fill('1.5')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.locator('.save-status')).toHaveText('Save failed')
  await expect(page.locator('.save-status')).toHaveAttribute('title', /positive whole number/)
  expect(scenario.calls.filter(row => row.pathname === '/api/codex-bridge/execute')).toHaveLength(0)
  await page.getByTestId('workspace-solver').click()
  await page.getByLabel('Solver capability profile').selectOption(preset.key)
  await editCadence(page, '25')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.locator('.save-status')).toHaveAttribute('title', /supported only/)
  expect(scenario.calls.filter(row => row.pathname === '/api/codex-bridge/execute')).toHaveLength(0)
  expectCleanFixture(scenario)
})


test('blank cadence survives explicit draft recovery and remains invalid for Save', async ({ page }) => {
  const scenario = flowFixture()
  await install(page, scenario); await editCadence(page, '')
  await expect(page.getByLabel('Snapshot interval (time-steps)', { exact: true })).toHaveValue('')
  await visitWorkbench(page); await loadNamedCase(page)
  const dialog = await recoveryDialog(page)
  await expect(dialog.getByRole('button', { name: 'Restore draft', exact: true })).toBeEnabled()
  await dialog.getByRole('button', { name: 'Restore draft', exact: true }).click()
  await dialog.getByRole('button', { name: 'Close', exact: true }).click()
  await page.getByTestId('monitor-snapshots-node').click()
  await expect(page.getByLabel('Snapshot interval (time-steps)', { exact: true })).toHaveValue('')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.locator('.save-status')).toHaveAttribute('title', /positive whole number/)
  expect(scenario.calls.filter(row => row.pathname === '/api/codex-bridge/execute')).toHaveLength(0)
  expectCleanFixture(scenario)
})


function stageMockProposal(scenario, row) {
  const first = row.settings[0]
  row.proposal = { schema_version: 1, suggestion_request_id: row.suggestion_request_id, case_id: row.case_id,
    base_revision: row.base_revision, draft_hash: row.draft_hash, target: row.target,
    changes: [{ key: first.key, before: first.value, after: first.unit === 'cells' ? first.value * 2 : first.value / 2, unit: first.unit, reason: 'Compare resolution and verify sensitivity.' }],
    advice: 'Compare sensitivity; this is advice rather than a validated simulation.' }
  row.proposal_digest = 'd'.repeat(64); row.status = 'proposed'
}
async function suggestTarget(page, name = 'Mesh') {
  const button = page.locator('button.tree-group-header').filter({ has: page.getByText(name, { exact: true }) })
  await button.click({ button: 'right' })
  await page.getByTestId('settings-target-menu').getByRole('button', { name: 'AI suggestion', exact: true }).click()
}

test('AI suggestion menu is keyboard accessible and built-in chat/provider UI is retired', async ({ page }) => {
  const scenario = inletFixture(); await install(page, scenario)
  const mesh = page.locator('button.tree-group-header').filter({ has: page.getByText('Mesh', { exact: true }) })
  await mesh.focus(); await mesh.press('Shift+F10')
  const menu = page.getByTestId('settings-target-menu')
  await expect(menu.getByRole('button', { name: 'Reference in Codex', exact: true })).toBeFocused()
  await expect(menu.getByRole('button', { name: 'AI suggestion', exact: true })).toBeVisible()
  await page.keyboard.press('Escape'); await expect(page.getByTestId('settings-target-menu')).toHaveCount(0)
  for (const label of ['Message to Co-Pilot', 'External suggestion draft']) await expect(page.getByRole('textbox', { name: label })).toHaveCount(0)
  await expect(page.getByTestId('assistant-mode-toggle')).toHaveCount(0)
  expect(scenario.calls.some(call => /copilot_history|providers|agent\/activity|copilot\/plan/.test(call.pathname))).toBe(false)
  expectCleanFixture(scenario)
})

test('external Solver exact request survives reload and staging leaves no duplicate review UI', async ({ page }) => {
  await installMeshAnnotationHost(page, 'missing')
  const scenario = inletFixture(); await install(page, scenario); await suggestTarget(page, 'Solver')
  await expect.poll(() => scenario.suggestions?.length).toBe(1)
  const row = scenario.suggestions[0], card = page.getByTestId('mesh-annotation-reference')
  expect(row.target).toEqual({kind:'solver',id:'solver',label:'Solver'})
  await expect(card.getByTestId('mesh-reference-details')).not.toHaveAttribute('open')
  await card.getByRole('button', {name:'Copy reference'}).click()
  expect((await page.evaluate(() => window.__meshCopied))[0]).toContain(suggestionReferenceToken(row.suggestion_request_id))
  stageMockProposal(scenario, row)
  await visitWorkbench(page); await loadNamedCase(page)
  expect(scenario.suggestions[0].proposal).toEqual(row.proposal)
  await expect(page.getByRole('button', { name: /Review AI settings suggestions|Review returned proposal|Apply settings to draft/ })).toHaveCount(0)
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute')).toHaveLength(0)
  expect(scenario.state.revision).toBe(initialRevision); expectCleanFixture(scenario)
})

function linkFixture(scenario) {
  scenario.linked = true
  scenario.uiAcks = []
  scenario.binding = { client_session_id: 'isolated-chat-task', binding_version: 1, case_id: scenario.state.case_id, command: null }
}
function persistChatSelection(scenario, row) {
  const candidate = structuredClone(scenario.state.configuration.configuration)
  for (const change of row.proposal.changes) {
    if (change.key.startsWith('mesh.')) candidate.parameters.mesh_cells.value['xyz'.indexOf(change.key.at(-1))] = change.after
    else candidate.parameters[change.key.split('.')[1]].value = change.after
  }
  candidate.notes.push('Workbench AI settings acceptance: ' + JSON.stringify({ suggestion_request_id: row.suggestion_request_id, changes: row.proposal.changes, previous_parameters: scenario.state.configuration.configuration.parameters }))
  candidate.parameters.mesh_cells.status = 'user'; candidate.parameters.mesh_cells.source = `Workbench AI suggestion ${row.suggestion_request_id}; human reviewed`
  scenario.state.configuration.configuration = candidate
  scenario.state.workflow.configurationDraft = candidate
  scenario.state.workflow.configurationStatus = { saved: true, dictionaries: 'stale_or_not_generated', mesh: 'stale_or_not_generated', runnable: false }
  scenario.state.case_status = { ...scenario.state.case_status, preparation_status: 'stale', mesh_synchronization: 'stale' }
  scenario.state.workflow.geometry.params.mesh_pending = true
  scenario.state.revision = nextRevision
  row.status = 'saved_applied'; row.application = { saved_revision: nextRevision }
}

test('chat-confirmed saved change receipt synchronizes canonical GUI without another Apply or Save', async ({ page }) => {
  const scenario = inletFixture(); await install(page, scenario); await suggestTarget(page)
  await expect.poll(() => scenario.suggestions?.length).toBe(1)
  stageMockProposal(scenario, scenario.suggestions[0])
  const row = scenario.suggestions[0], before = structuredClone(scenario.state.configuration.configuration)
  linkFixture(scenario)
  await expect.poll(() => scenario.uiAcks.some(ack => ack.revision === initialRevision && ack.ui_status === 'synced')).toBe(true)
  await expect.poll(() => scenario.calls.filter(call => call.pathname === '/api/codex-bridge/ui/poll').at(-1)?.body.settings_context?.draft_hash).toBe(row.draft_hash)
  const captured = scenario.calls.filter(call => call.pathname === '/api/codex-bridge/ui/poll').at(-1).body.settings_context
  expect(captured.draft_hash).toBe(row.draft_hash); expect(captured.case_id).toBe(row.case_id)
  persistChatSelection(scenario, row)
  await expect.poll(() => scenario.uiAcks.some(ack => ack.revision === nextRevision && ack.ui_status === 'synced')).toBe(true)
  await expect(page.locator('.save-status')).toHaveText('Settings saved · files pending')
  await page.locator('.edit-menu summary').click()
  await page.locator('.edit-menu').getByRole('button', { name: 'Advanced settings', exact: true }).click()
  await page.getByRole('tab', { name: 'Model & mesh', exact: true }).click()
  await expect(page.getByTestId('native-box-form').getByRole('spinbutton', { name: /^Cells X/ })).toHaveValue(String(before.parameters.mesh_cells.value[0] * 2))
  expect(scenario.state.configuration.configuration.inlet_function).toEqual(before.inlet_function)
  expect(scenario.state.configuration.configuration.notes.at(-1)).toContain('previous_parameters')
  await expect(page.getByRole('button', { name: /Review AI settings suggestions|Review returned proposal|Apply settings to draft/ })).toHaveCount(0)
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute')).toHaveLength(0)
  expectCleanFixture(scenario)
})

test('newer local boundary draft blocks saved receipt hydration and keeps its exact manual values', async ({ page }) => {
  const scenario = inletFixture(); await install(page, scenario); await suggestTarget(page)
  await expect.poll(() => scenario.suggestions?.length).toBe(1)
  stageMockProposal(scenario, scenario.suggestions[0])
  linkFixture(scenario)
  await expect.poll(() => scenario.uiAcks.some(ack => ack.ui_status === 'synced')).toBe(true)
  await page.getByRole('button', { name: /^boundary_xmin/ }).first().click()
  await page.getByTestId('boundary-inlet-properties').getByLabel('Edit boundary', { exact: true }).click()
  const speed = page.getByTestId('boundary-inlet-properties').getByRole('spinbutton', { name: 'Mean speed sample 3' })
  await speed.fill('0.027')
  persistChatSelection(scenario, scenario.suggestions[0])
  await expect.poll(() => scenario.calls.filter(call => call.pathname === '/api/codex-bridge/ui/poll').at(-1)?.body.dirty).toBe(true)
  await expect(speed).toHaveValue('0.027')
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  expect(scenario.uiAcks.some(ack => ack.revision === nextRevision && ack.ui_status === 'synced')).toBe(false)
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute')).toHaveLength(0)
  expectCleanFixture(scenario)
})

test('legacy applied browser draft survives reload without chat confirmation or duplicate approval UI', async ({ page }) => {
  const scenario = inletFixture(); await install(page, scenario)
  await editMeshDraft(page, 48)
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  const previous = scenario.state.configuration.configuration.parameters.mesh_cells.value[0]
  await visitWorkbench(page); await loadNamedCase(page)
  await page.locator('.edit-menu summary').click()
  await page.locator('.edit-menu').getByRole('button', { name: 'Advanced settings', exact: true }).click()
  await page.getByRole('tab', { name: 'Model & mesh', exact: true }).click()
  await expect(page.getByTestId('native-box-form').getByRole('spinbutton', { name: /^Cells X/ })).toHaveValue('48')
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  expect(scenario.state.configuration.configuration.parameters.mesh_cells.value[0]).toBe(previous)
  expect(scenario.state.revision).toBe(initialRevision)
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute')).toHaveLength(0)
  expectCleanFixture(scenario)
})

test('manual native conflict retains both refused prepare previews, blocks linked chat mutation, and clears only on edit', async ({ page }) => {
  const scenario = inletFixture(); scenario.nativeConflict = true; scenario.initialWorkspace = 'geometry'; await install(page, scenario)
  await editMeshDraft(page, 48)
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.locator('.save-status')).toContainText('Settings saved')
  await page.locator('.edit-menu summary').click()
  await page.locator('.edit-menu').getByRole('button', { name: 'Advanced settings', exact: true }).click()
  await expect(page.getByTestId('native-input-conflict')).toBeVisible()
  await expect.poll(() => scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute' && call.body.action.kind === 'prepare_case').length).toBe(1)
  await page.getByRole('button', { name: 'Save and update files', exact: true }).click()
  await expect.poll(() => scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute' && call.body.action.kind === 'prepare_case').length).toBe(2)
  await expect(page.getByTestId('native-input-conflict')).toBeVisible()
  const nativeRequests = scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute' && call.body.action.kind === 'prepare_case')
  await expect(page.getByTestId('workspace-solver').locator('[data-tree-status]')).toHaveAttribute('data-tree-status', 'conflict')
  expect(nativeRequests).toHaveLength(2); expect(nativeRequests.every(call => call.body.preview)).toBe(true)
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute').map(call => call.body.action.kind)).toEqual(['save_case_configuration', 'save_case_configuration', 'prepare_case', 'prepare_case'])
  const binding = await page.waitForResponse(response => new URL(response.url()).pathname === '/api/codex-bridge/binding', {timeout:10000})
  expect((await binding.json()).revision).toBe(nextRevision)
  await page.waitForResponse(response => new URL(response.url()).pathname === '/api/codex-bridge/ui/poll')
  await expect(page.locator('.save-status')).toContainText('Settings saved')
  await expect(page.getByTestId('native-input-conflict')).toBeVisible()
  linkFixture(scenario)
  await expect.poll(() => scenario.calls.filter(call => call.pathname === '/api/codex-bridge/ui/poll').at(-1)?.body.dirty).toBe(true)
  await page.getByRole('button', { name: 'Close engineering draft' }).click()
  await page.getByRole('button', { name: 'Project Schematic', exact: true }).click()
  await expect(page.locator('[data-system="foam-generic"] [data-stage="Setup"]')).toHaveAttribute('data-state', 'conflict')
  const child = await openProjectTab(page, 'FOAM Analysis Setup')
  await child.locator('.edit-menu summary').click()
  await child.locator('.edit-menu').getByRole('button', { name: 'Advanced settings', exact: true }).click()
  await child.getByRole('button', { name: 'Save and update files', exact: true }).click()
  await expect(child.getByTestId('native-input-conflict')).toBeVisible()
  await child.getByRole('tab', { name: 'Model & mesh', exact: true }).click()
  await expect(child.getByTestId('native-input-conflict')).toHaveCount(1)
  await child.getByRole('spinbutton', { name: /^Cells X/ }).fill('49')
  await expect(child.getByTestId('native-input-conflict')).toHaveCount(0)
  await child.getByRole('button', { name: 'Close engineering draft' }).click()
  await child.getByRole('button', { name: 'Project Schematic', exact: true }).click()
  await expect(child.locator('[data-system="foam-generic"] [data-stage="Setup"]')).toHaveAttribute('data-state', 'update')
  await expect(page.locator('[data-system="foam-generic"] [data-stage="Setup"]')).toHaveAttribute('data-state', 'conflict')
  await child.close()
  expect(scenario.calls.filter(call => /generate|run|mesh/.test(call.pathname) && call.method !== 'GET' && !call.pathname.endsWith('mesh_preview_cache') && !call.pathname.endsWith('mesh-data') && !call.pathname.endsWith('/generate'))).toHaveLength(0)
  expectCleanFixture(scenario)
})

test('chat request cancellation and archive preserve canonical settings and local draft', async ({ page }) => {
  const scenario = inletFixture(); await install(page, scenario); await suggestTarget(page, 'Solver')
  await expect.poll(() => scenario.suggestions?.length).toBe(1)
  const row = scenario.suggestions[0], revision = scenario.state.revision
  await editMeshDraft(page, 30)
  for (const action of ['cancel', 'archive']) {
    await page.evaluate(async ({ id, case_id, action }) => {
      await fetch(`/api/codex-bridge/suggestions/${id}/lifecycle`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Workbench-UI': '1' }, body: JSON.stringify({ case_id, action }) })
    }, { id: row.suggestion_request_id, case_id: row.case_id, action })
  }
  expect(row.status).toBe('archived')
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  expect(scenario.state.revision).toBe(revision)
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute')).toHaveLength(0)
  expectCleanFixture(scenario)
})

async function installMeshAnnotationHost(page, outcome = 'accepted') {
  await page.addInitScript(({ outcome }) => {
    window.__meshAnnotations = []; window.__meshCopied = []; window.__meshOrder = []
    window.__installMeshApi = result => Object.defineProperty(document, 'oai', { configurable: true, value: { annotation: { request(element, options) {
      window.__meshOrder.push('annotation')
      const rect = element.getBoundingClientRect()
      const hex = [...atob(options.metadata.reference.slice(3).replaceAll('-', '+').replaceAll('_', '/') + '==')].map(c => c.charCodeAt(0).toString(16).padStart(2, '0')).join('')
      const requestId = `${hex.slice(0,8)}-${hex.slice(8,12)}-${hex.slice(12,16)}-${hex.slice(16,20)}-${hex.slice(20)}`
      window.__meshAnnotations.push({ options, requestId, connected: element.isConnected, visible: rect.width > 0 && rect.height > 0,
        sameTarget: element === window.__meshSource, menuStillMounted: Boolean(document.querySelector('[data-testid="settings-target-menu"]')),
        topLevel: element.ownerDocument === document && window.top === window, activation: navigator.userActivation.isActive,
        text: element.textContent, insideMenu: Boolean(element.closest('[data-testid="settings-target-menu"]')) })
      if (result === 'throw') throw new Error('Host rejected annotation')
      return { accepted: result === 'accepted' }
    } } } })
    if (outcome !== 'missing') window.__installMeshApi(outcome)
    document.addEventListener('contextmenu', event => { window.__meshSource = event.target.closest('button') }, true)
    document.addEventListener('keydown', event => { if (event.key === 'F10' && event.shiftKey) window.__meshSource = event.target.closest('button') }, true)
    const digest = crypto.subtle.digest.bind(crypto.subtle)
    Object.defineProperty(crypto.subtle, 'digest', { value: async (...args) => {
      if (window.__holdMeshHash) { window.__meshOrder.push('hash'); await new Promise(resolve => { window.__releaseMeshHash = resolve }) }
      return digest(...args)
    } })
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: async text => { window.__meshCopied.push(text) } } })
  }, { outcome })
}
async function editMeshDraft(page, value) {
  await page.locator('.edit-menu summary').click()
  await page.locator('.edit-menu').getByRole('button', { name: 'Advanced settings', exact: true }).click()
  await page.getByRole('tab', { name: 'Model & mesh', exact: true }).click()
  await page.getByTestId('native-box-form').getByRole('spinbutton', { name: /^Cells X/ }).fill(String(value))
  await page.getByRole('button', { name: 'Close engineering draft' }).click()
}
function assertMeshReferenceOnly(scenario) {
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute' || call.pathname === '/api/copilot/plan'
    || /\/suggestions\/[^/]+\/generate$/.test(call.pathname) || /\/api\/(mesh\/generate|solver\/run)$/.test(call.pathname))).toHaveLength(0)
  expectCleanFixture(scenario)
}

function oneWayCavityReferenceFixture() {
  const scenario = fixture()
  const name = 'oneWayCavity Solid'
  const path = '/tmp/ofw-isolated-save-test/one_way_cavity_solid'
  const { state } = scenario
  Object.assign(state, { name, case_path: path,
    configuration: { schema_version: 1, configuration: null, stage: 'not_managed' },
    case_status: { has_mesh: true, mesh_boundary_patches: [{ name: 'interface', mesh_patch_type: 'patch' }] } })
  Object.assign(state.workflow, { caseName: name, configurationDraft: null,
    solverConfig: { application: 'solids4Foam', openfoam_version: 'v2606', transient: true } })
  Object.assign(state.workflow.geometry, { case_path: path, case_name: name, patches: ['interface', 'top', 'frontAndBack'],
    mesh_kind: 'blockMesh', params: { source: 'openfoam-blockmesh' } })
  scenario.navigation = { registryVersion: 2, nodes: [{ id: 'mesh', children: [
    { id: 'mesh_controls', label: 'Mesh controls', semanticKey: 'mesh-controls', refs: [] },
  ] }] }
  return scenario
}

test('oneWayCavity Mesh controls adds a neutral Codex reference in the native menu gesture', async ({ page }) => {
  await installMeshAnnotationHost(page)
  const scenario = oneWayCavityReferenceFixture()
  await install(page, scenario)
  await page.evaluate(() => { window.__holdMeshHash = true })
  const node = page.getByTestId('mesh-registry-node-mesh_controls')
  await node.click({ button: 'right' })
  await page.getByTestId('settings-target-menu').getByRole('button', { name: 'Reference in Codex', exact: true }).click()
  const [annotation] = await page.evaluate(() => window.__meshAnnotations)
  expect(annotation).toMatchObject({ activation: true, sameTarget: true, connected: true, menuStillMounted: true })
  expect(annotation.options.initialComment).toBe(`${scenario.state.name} › Mesh controls · ${annotation.options.metadata.reference}`)
  expect(scenario.suggestions).toBeUndefined()
  await page.evaluate(() => { window.__holdMeshHash = false; window.__releaseMeshHash() })
  await expect(page.getByTestId('durable-reference-ready')).toHaveText(annotation.options.initialComment)
  expect(scenario.suggestions[0]).toMatchObject({ reference_only: true, status: 'reference', apply_supported: false,
    case_id: scenario.state.case_id, base_revision: initialRevision, suggestion_request_id: annotation.requestId,
    target: { kind: 'mesh', id: 'mesh_controls', label: 'Mesh controls' }, instruction: annotation.options.initialComment })
  expect(await page.evaluate(() => window.__meshCopied)).toEqual([])
  expect(scenario.state.revision).toBe(initialRevision)
  assertMeshReferenceOnly(scenario)
})

test('oneWayCavity interface keyboard menu copies the exact saved reference in a normal browser', async ({ page }) => {
  await installMeshAnnotationHost(page, 'missing')
  const scenario = oneWayCavityReferenceFixture()
  await install(page, scenario)
  const node = page.getByTestId('mesh-boundary-node').and(page.locator('[data-patch-name="interface"]'))
  await node.press('Shift+F10')
  const action = page.getByTestId('geometry-tree-boundary-menu').getByRole('button', { name: 'Reference in Codex', exact: true })
  await expect(action).toBeFocused()
  await action.press('Enter')
  await expect(page.getByTestId('durable-reference-ready')).toBeVisible()
  const [reference] = scenario.suggestions
  expect(reference).toMatchObject({ reference_only: true, status: 'reference', draft_overlay: {},
    case_id: scenario.state.case_id, base_revision: initialRevision,
    target: { kind: 'patch', id: 'interface', label: 'interface' } })
  const expected = `${scenario.state.name} › interface · ${suggestionReferenceToken(reference.suggestion_request_id)}`
  expect(reference.instruction).toBe(expected)
  expect(await page.evaluate(() => window.__meshCopied)).toEqual([])
  await page.getByRole('button', { name: 'Copy reference', exact: true }).click()
  expect(await page.evaluate(() => window.__meshCopied)).toEqual([expected])
  assertMeshReferenceOnly(scenario)
})

test('Codex node reference retries the same payload without exposing or replacing an unsaved mesh draft', async ({ page }) => {
  await installMeshAnnotationHost(page, 'missing')
  const scenario = inletFixture()
  scenario.suggestionLoseResponse = true
  await install(page, scenario)
  await editMeshDraft(page, 41)
  const mesh = page.locator('button.tree-group-header').filter({ has: page.getByText('Mesh', { exact: true }) })
  await mesh.click({ button: 'right' })
  await page.getByTestId('settings-target-menu').getByRole('button', { name: 'Reference in Codex', exact: true }).click()
  const card = page.getByTestId('mesh-annotation-reference')
  await card.getByRole('button', { name: 'Retry preparation', exact: true }).click()
  await expect(card).toContainText('This reference uses the saved Case.')
  const calls = scenario.calls.filter(call => call.pathname === '/api/codex-bridge/suggestions' && call.method === 'POST')
  expect(calls).toHaveLength(2)
  expect(calls[0].rawBody).toBe(calls[1].rawBody)
  expect(calls[0].body).toMatchObject({ reference_only: true, source_dirty: true, draft_overlay: {} })
  expect(scenario.state.revision).toBe(initialRevision)
  await page.locator('.edit-menu summary').click()
  await page.locator('.edit-menu').getByRole('button', { name: 'Advanced settings', exact: true }).click()
  await page.getByRole('tab', { name: 'Model & mesh', exact: true }).click()
  await expect(page.getByTestId('native-box-form').getByRole('spinbutton', { name: /^Cells X/ })).toHaveValue('41')
  assertMeshReferenceOnly(scenario)
})

test('Mesh annotation uses synchronous real menu gesture before async hash/create and exact durable identity', async ({ page }) => {
  await installMeshAnnotationHost(page)
  const scenario = inletFixture(); await install(page, scenario)
  await page.evaluate(() => { window.__holdMeshHash = true })
  await suggestTarget(page)
  await expect(page.getByTestId('mesh-annotation-reference')).toContainText('Preparing durable reference')
  const native = await page.evaluate(() => window.__meshAnnotations)
  expect(native).toHaveLength(1)
  expect(native[0]).toMatchObject({ connected: true, visible: true, sameTarget: true, topLevel: true, activation: true, menuStillMounted: true, insideMenu: false })
  expect(native[0].text).toContain('Mesh')
  expect(native[0].options.initialComment).toContain(`${scenario.state.name} › Mesh`)
  expect(native[0].options.initialComment.length).toBeLessThanOrEqual(240)
  expect(Object.keys(native[0].options.metadata)).toEqual(['reference'])
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/suggestions' && call.method === 'POST')).toHaveLength(0)
  await expect(page.getByRole('complementary', { name: 'Codex references', exact: true })).toHaveCount(0)
  await expect(page.getByRole('textbox', { name: 'External suggestion draft' })).toHaveCount(0)
  await expect(page.getByTestId('settings-target-menu')).toHaveCount(0)
  await page.evaluate(() => { window.__holdMeshHash = false; window.__releaseMeshHash() })
  await expect.poll(() => scenario.suggestions?.length).toBe(1)
  const row = scenario.suggestions[0]
  expect(native[0].options.metadata).toEqual({ reference: suggestionReferenceToken(row.suggestion_request_id) })
  expect(native[0].requestId).toBe(row.suggestion_request_id)
  expect(row.instruction).toBe(native[0].options.initialComment)
  await expect(page.getByTestId('mesh-annotation-reference')).toContainText('browser controls editing and submission')
  expect(await page.evaluate(() => window.__meshCopied.length)).toBe(0)
  await page.screenshot({ path: path.join(evidence, 'mesh-annotation-accepted-stub.png') })
  stageMockProposal(scenario, row)
  await expect(page.getByRole('button', { name: /Review returned proposal|Review AI settings suggestions|Apply settings to draft/ })).toHaveCount(0)
  await expect(page.getByTestId('settings-proposal-review')).toHaveCount(0)
  expect(scenario.state.revision).toBe(initialRevision)
  assertMeshReferenceOnly(scenario)
})

for (const outcome of ['missing', 'refused', 'throw']) test(`Mesh annotation ${outcome} host shows compact explicit-copy fallback and runtime Add reference retry`, async ({ page }) => {
  await installMeshAnnotationHost(page, outcome)
  const scenario = inletFixture(); await install(page, scenario); await suggestTarget(page)
  const card = page.getByTestId('mesh-annotation-reference')
  await expect(card).toContainText(outcome === 'missing' ? 'Browser annotations unavailable here' : outcome === 'refused' ? 'The browser declined this reference' : 'Browser annotation request failed')
  await expect(card.getByRole('button', { name: 'Copy reference', exact: true })).toBeVisible()
  expect(scenario.suggestions).toHaveLength(1)
  const row = scenario.suggestions[0]
  await expect(card.getByTestId('mesh-compact-reference')).toContainText(suggestionReferenceToken(row.suggestion_request_id))
  await expect(card.getByTestId('mesh-compact-reference')).toContainText(scenario.state.name)
  await expect(card).toContainText(scenario.state.name)
  await expect(card.getByTestId('mesh-reference-details')).not.toHaveAttribute('open')
  await expect(card.locator('textarea')).toHaveCount(0)
  await expect(card).not.toContainText('headless')
  await expect(page.getByRole('complementary', { name: 'Codex references', exact: true })).toHaveCount(0)
  expect(await page.evaluate(() => window.__meshCopied.length)).toBe(0)
  if (outcome === 'missing') await page.screenshot({ path: path.join(evidence, 'mesh-annotation-unavailable.png') })
  await card.getByRole('button', { name: 'Copy reference', exact: true }).click()
  expect(await page.evaluate(() => window.__meshCopied)).toEqual([await card.getByTestId('mesh-compact-reference').textContent()])
  await expect(card).toContainText('Reference copied')
  await expect(card).not.toContainText('sent to Codex')
  await page.evaluate(() => window.__installMeshApi('accepted'))
  await card.getByRole('button', { name: 'Add reference', exact: true }).click()
  await expect(card).toContainText('Annotation request accepted')
  const last = (await page.evaluate(() => window.__meshAnnotations)).at(-1)
  expect(last.requestId).toBe(row.suggestion_request_id)
  expect(last.sameTarget).toBe(true); expect(last.visible).toBe(true); expect(last.activation).toBe(true)
  expect(scenario.suggestions).toHaveLength(1)
  if (outcome === 'missing') await page.screenshot({ path: path.join(evidence, 'mesh-annotation-runtime-retry.png') })
  assertMeshReferenceOnly(scenario)
})

test('Mesh annotation pending duplicate gestures create one identity and storage failure retries exactly', async ({ page }) => {
  await installMeshAnnotationHost(page)
  const scenario = inletFixture(); let release
  scenario.suggestionCreateGate = new Promise(resolve => { release = resolve }); scenario.suggestionCreateFailure = true
  await install(page, scenario); await suggestTarget(page)
  await expect(page.getByTestId('mesh-annotation-reference')).toContainText('Preparing durable reference')
  await suggestTarget(page)
  expect(await page.evaluate(() => window.__meshAnnotations.length)).toBe(1)
  await expect.poll(() => scenario.calls.filter(call => call.pathname === '/api/codex-bridge/suggestions' && call.method === 'POST').length).toBe(1)
  release()
  const card = page.getByTestId('mesh-annotation-reference')
  await expect(card).toContainText('Reference preparation not confirmed')
  await expect(card.getByRole('button', { name: 'Retry preparation' })).toBeVisible()
  await expect(card.getByRole('button', { name: 'Review returned proposal' })).toHaveCount(0)
  scenario.suggestionCreateFailure = false
  await card.getByRole('button', { name: 'Retry preparation' }).click()
  await expect(card).not.toContainText('Preparing durable reference')
  await expect(card).not.toContainText('Reference preparation not confirmed')
  await expect.poll(() => scenario.suggestions?.length).toBe(1)
  const requests = scenario.calls.filter(call => call.pathname === '/api/codex-bridge/suggestions' && call.method === 'POST')
  expect(requests).toHaveLength(2)
  expect(requests[0].body).toEqual(requests[1].body)
  expect(scenario.suggestions).toHaveLength(1)
  assertMeshReferenceOnly(scenario)
})

test('Mesh annotation Case switch during draft capture creates no stale request or replacement Case request', async ({ page }) => {
  await installMeshAnnotationHost(page)
  const scenario = inletFixture(), other = structuredClone(scenario.state)
  other.case_id = 'case-b'; other.case_path = '/tmp/ofw-isolated-save-test/Case_B'; other.name = 'Mesh_other_Case'
  other.workflow.caseName = other.name; other.workflow.geometry.case_path = other.case_path; other.workflow.geometry.case_name = other.name
  scenario.cases = [scenario.state, other]; await install(page, scenario)
  await page.evaluate(() => { window.__holdMeshHash = true }); await suggestTarget(page)
  await expect(page.getByTestId('mesh-annotation-reference')).toContainText('Preparing durable reference')
  await loadNamedCase(page, other.name)
  await page.evaluate(() => { window.__holdMeshHash = false; window.__releaseMeshHash() })
  await expect(page.getByTestId('mesh-annotation-reference')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /Review AI settings suggestions|Review returned proposal/ })).toHaveCount(0)
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/suggestions' && call.method === 'POST')).toHaveLength(0)
  expect((await page.evaluate(() => window.__meshAnnotations))[0].options.initialComment).toContain(scenario.state.name)
  assertMeshReferenceOnly(scenario)
})

test('Mesh annotation Case switch after dispatched create retains original identity without showing it in new Case', async ({ page }) => {
  await installMeshAnnotationHost(page)
  const scenario = inletFixture(), other = structuredClone(scenario.state); let release
  other.case_id = 'case-b'; other.case_path = '/tmp/ofw-isolated-save-test/Case_B'; other.name = 'Mesh_other_Case'
  other.workflow.caseName = other.name; other.workflow.geometry.case_path = other.case_path; other.workflow.geometry.case_name = other.name
  scenario.cases = [scenario.state, other]; scenario.suggestionCreateGate = new Promise(resolve => { release = resolve }); await install(page, scenario); await suggestTarget(page)
  await expect.poll(() => scenario.calls.filter(call => call.pathname === '/api/codex-bridge/suggestions' && call.method === 'POST').length).toBe(1)
  await loadNamedCase(page, other.name); release()
  await expect.poll(() => scenario.suggestions?.length).toBe(1)
  expect(scenario.suggestions[0].case_id).toBe('case-a')
  await expect(page.getByTestId('mesh-annotation-reference')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /Review AI settings suggestions|Review returned proposal/ })).toHaveCount(0)
  assertMeshReferenceOnly(scenario)
})

test('native keyboard gesture references the stable row with one external route', async ({ page }) => {
  await installMeshAnnotationHost(page)
  const scenario = inletFixture(); await install(page, scenario)
  const mesh = page.locator('button.tree-group-header').filter({has:page.getByText('Mesh',{exact:true})})
  await mesh.focus(); await mesh.press('Shift+F10')
  await expect(page.getByTestId('settings-target-menu').getByRole('button')).toHaveCount(1)
  await page.getByTestId('settings-target-menu').getByRole('button', {name:'AI suggestion',exact:true}).press('Enter')
  await expect.poll(() => scenario.suggestions?.length).toBe(1)
  const native = (await page.evaluate(() => window.__meshAnnotations))[0]
  expect(native.sameTarget).toBe(true); expect(native.activation).toBe(true)
  expect(native.requestId).toBe(scenario.suggestions[0].suggestion_request_id)
  assertMeshReferenceOnly(scenario)
})

test('Mesh annotation R1 lost response plus changed local draft replays identical frozen POST bytes', async ({ page }) => {
  await installMeshAnnotationHost(page)
  const scenario = inletFixture(); const savedCells = scenario.state.configuration.configuration.parameters.mesh_cells.value[0]
  scenario.suggestionLoseResponse = true; await install(page, scenario); await suggestTarget(page)
  const card = page.getByTestId('mesh-annotation-reference')
  await expect(card).toContainText('Reference preparation not confirmed')
  expect(scenario.suggestions).toHaveLength(1)
  const before = scenario.calls.find(call => call.pathname === '/api/codex-bridge/suggestions' && call.method === 'POST')
  await editMeshDraft(page, 30)
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  await card.getByRole('button', { name: 'Retry preparation' }).click()
  await expect(card).not.toContainText('Preparing durable reference')
  await expect(card).not.toContainText('Reference preparation not confirmed')
  await expect.poll(() => scenario.suggestions?.length).toBe(1)
  const after = scenario.calls.filter(call => call.pathname === '/api/codex-bridge/suggestions' && call.method === 'POST')
  expect(after).toHaveLength(2); expect(after[1].rawBody).toBe(before.rawBody); expect(after[1].body).toEqual(before.body)
  expect(after[1].body.draft_dirty).toBe(false); expect(after[1].body.draft_overlay).toEqual({})
  expect(scenario.suggestions).toHaveLength(1)
  expect(scenario.state.configuration.configuration.parameters.mesh_cells.value[0]).toBe(savedCells)
  assertMeshReferenceOnly(scenario)
})

test('Mesh annotation R2 fresh same-target gesture captures changed draft under new exact identity', async ({ page }) => {
  await installMeshAnnotationHost(page)
  const scenario = inletFixture(); const savedCells = scenario.state.configuration.configuration.parameters.mesh_cells.value[0]; await install(page, scenario); await suggestTarget(page)
  const card = page.getByTestId('mesh-annotation-reference')
  await expect(card).not.toContainText('Preparing durable reference')
  await expect(card).not.toContainText('Reference preparation not confirmed')
  await expect.poll(() => scenario.suggestions?.length).toBe(1)
  const first = structuredClone(scenario.suggestions[0])
  await editMeshDraft(page, 30); await suggestTarget(page)
  await expect.poll(() => scenario.suggestions?.length).toBe(2)
  const fresh = scenario.suggestions[0]
  expect(fresh.suggestion_request_id).not.toBe(first.suggestion_request_id)
  expect(fresh.draft_hash).not.toBe(first.draft_hash)
  expect(fresh.draft_dirty).toBe(true); expect(fresh.draft_overlay).toEqual({ 'mesh.cells_x': 30 })
  expect(fresh.apply_supported).toBe(false)
  const annotations = await page.evaluate(() => window.__meshAnnotations)
  expect(annotations).toHaveLength(2)
  expect(annotations[1].requestId).toBe(fresh.suggestion_request_id)
  expect(annotations[1].sameTarget).toBe(true)
  expect(scenario.state.configuration.configuration.parameters.mesh_cells.value[0]).toBe(savedCells)
  assertMeshReferenceOnly(scenario)
})

test('Mesh annotation R2 Overview collapse/reopen re-selection uses current mounted row and fresh identity', async ({ page }) => {
  await installMeshAnnotationHost(page)
  const scenario = inletFixture(); await install(page, scenario)
  const mesh = page.locator('button.tree-group-header').filter({ has: page.getByText('Mesh', { exact: true }) })
  const overview = mesh.locator('..').getByRole('button', { name: 'Overview', exact: true })
  if (await mesh.getAttribute('aria-expanded') !== 'true') await mesh.click()
  await overview.click({ button: 'right' }); await page.getByTestId('settings-target-menu').getByRole('button', { name: 'AI suggestion', exact: true }).click()
  await expect(page.getByTestId('mesh-annotation-reference')).not.toContainText('Preparing durable reference')
  const first = scenario.suggestions[0].suggestion_request_id
  await mesh.click(); await expect(overview).toBeHidden()
  await mesh.click(); await expect(overview).toBeVisible()
  await overview.click({ button: 'right' }); await page.getByTestId('settings-target-menu').getByRole('button', { name: 'AI suggestion', exact: true }).click()
  await expect.poll(() => scenario.suggestions?.length).toBe(2)
  const annotations = await page.evaluate(() => window.__meshAnnotations)
  expect(annotations).toHaveLength(2); expect(annotations[1].sameTarget).toBe(true); expect(annotations[1].visible).toBe(true)
  expect(scenario.suggestions[0].target.id).toBe('mesh_overview')
  expect(annotations[1].requestId).not.toBe(first)
  assertMeshReferenceOnly(scenario)
})

test('Mesh annotation Copy failure exposes manual exact reference and success collapses Details', async ({ page }) => {
  await installMeshAnnotationHost(page, 'missing')
  const scenario = inletFixture(); await install(page, scenario); await suggestTarget(page)
  const card = page.getByTestId('mesh-annotation-reference')
  await expect(card.getByRole('button', { name: 'Copy reference' })).toBeVisible()
  await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: async () => { throw Error('clipboard unavailable') } } }))
  await card.getByRole('button', { name: 'Copy reference' }).click()
  await expect(card.getByTestId('mesh-reference-details')).toHaveAttribute('open', '')
  await expect(card.getByTestId('mesh-compact-reference')).toBeVisible()
  await expect(card.getByTestId('mesh-compact-reference')).toContainText('Suggest improvements')
  await expect(card.getByTestId('mesh-compact-reference')).toContainText(suggestionReferenceToken(scenario.suggestions[0].suggestion_request_id))
  await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: async text => { window.__meshCopied.push(text) } } }))
  await card.getByRole('button', { name: 'Copy reference' }).click()
  await expect(card.getByTestId('mesh-reference-details')).not.toHaveAttribute('open')
  expect(await page.evaluate(() => window.__meshCopied)).toEqual([await card.getByTestId('mesh-compact-reference').textContent()])
  assertMeshReferenceOnly(scenario)
})

test('Mesh annotation R2 remounted HTML target replaces detached target on fresh menu gesture', async ({ page }) => {
  await installMeshAnnotationHost(page)
  const errors = []; page.on('pageerror', error => errors.push(error.message))
  await page.route('**/mesh-remount-fixture', route => route.fulfill({ contentType: 'text/html', body: '<!doctype html><html><head><link rel="stylesheet" href="/src/style.css"></head><body><div id="app"></div><script type="module" src="/tests/mesh-annotation-target-fixture.js"></script></body></html>' }))
  await page.goto(new URL('mesh-remount-fixture', url).href)
  const target = page.getByRole('button', { name: 'Mesh overview', exact: true })
  await target.click({ button: 'right' }); await page.getByRole('button', { name: 'AI suggestion', exact: true }).click()
  await expect(page.getByTestId('mesh-annotation-reference')).not.toContainText('Preparing durable reference')
  const first = await target.elementHandle()
  await page.getByRole('button', { name: 'Unmount Mesh row', exact: true }).click()
  expect(await first.evaluate(element => element.isConnected)).toBe(false)
  await page.getByRole('button', { name: 'Mount Mesh row', exact: true }).click()
  await target.click({ button: 'right' }); await page.getByRole('button', { name: 'AI suggestion', exact: true }).click()
  await expect.poll(() => page.evaluate(() => window.__meshAnnotations.length)).toBe(2)
  const native = await page.evaluate(() => window.__meshAnnotations)
  expect(native[1].sameTarget).toBe(true); expect(native[1].connected).toBe(true); expect(native[1].visible).toBe(true)
  expect(native[1].requestId).not.toBe(native[0].requestId)
  const requests = await page.evaluate(() => window.__remountRequests)
  expect(requests).toHaveLength(2); expect(requests[1].requestId).toBe(native[1].requestId)
  expect(errors).toEqual([])
})

test('Mesh annotation keeps fresh exact request identity with no returned review controls', async ({ page }) => {
  await installMeshAnnotationHost(page)
  const scenario = inletFixture(); await install(page, scenario); await suggestTarget(page)
  await expect.poll(() => scenario.suggestions?.length).toBe(1)
  const first = scenario.suggestions[0].suggestion_request_id
  await suggestTarget(page); await expect.poll(() => scenario.suggestions?.length).toBe(2)
  const exact = scenario.suggestions[0]; stageMockProposal(scenario, exact); exact.status = 'archived'
  const annotations = await page.evaluate(() => window.__meshAnnotations)
  expect(annotations.at(-1).requestId).toBe(exact.suggestion_request_id)
  expect(exact.suggestion_request_id).not.toBe(first)
  await expect(page.getByRole('button', { name: /Review returned proposal|Review AI settings suggestions|Apply settings to draft/ })).toHaveCount(0)
  await expect(page.getByTestId('settings-proposal-review')).toHaveCount(0)
  await expect(page.getByTestId('mesh-reference-details')).toHaveCount(0)
  assertMeshReferenceOnly(scenario)
})


test('shared native suggestion handles supported sections, exact nodes and units without writes', async ({page}) => {
  await installMeshAnnotationHost(page)
  const scenario=inletFixture(), config=scenario.state.configuration.configuration
  config.solver_profile='fm-firefoam-v2306'; config.notes=['Large FM rack evidence '+ 'x'.repeat(143468)]
  config.materials=[{name:'wood',parameters:{}}];config.sprinklers=[{name:'spray_a',object_id:'spray_a',parameters:{}}]
  config.ignitors=[{name:'pilot_a',object_id:'pilot_a',parameters:{}}];config.monitors=[{name:'probe_a',object_id:'probe_a',parameters:{}}]
  scenario.state.workflow.suppression={surface_film:true}
  await install(page,scenario)
  const header=name=>page.locator('button.tree-group-header').filter({has:page.getByText(name,{exact:true})})
  const numerics = await openNumerics(page)
  const targets=[
    [header('Boundary Conditions'),'geometry','geometry'],[page.getByRole('button',{name:/^Boundaries/}).first(),'boundaries','bc_overview'],
    [header('Mesh'),'mesh','mesh'],[page.getByTestId('workspace-solver'),'solver','solver'],
    [numerics.getByRole('button',{name:'controlDict',exact:true}),'solver','solver_controlDict'],
    [numerics.getByRole('button',{name:'fvSchemes',exact:true}),'solver','solver_schemes'],
    [numerics.getByRole('button',{name:'fvSolution',exact:true}),'solver','solver_solution'],
    [header('Initial Conditions'),'initial','ics'],[page.getByTestId('geometry-materials-node'),'materials','geom_materials'],
    [page.getByTestId('geometry-sprinklers-node'),'sprinklers','geom_sprinklers'],
    [page.getByTestId('geometry-ignitors-node'),'ignition','geom_ignitors'],
    [page.getByTestId('geometry-film-node'),'film','surface_film'],[header('Monitor'),'monitor','monitor'],
    [page.getByTestId('mesh-boundary-node').first(),'patch','boundary_xmin']]
  for (const [locator,kind,id] of targets) {
    await locator.scrollIntoViewIfNeeded(); await locator.click({button:'right'})
    const menu=kind==='patch'?page.getByTestId('geometry-tree-boundary-menu'):page.getByTestId('settings-target-menu')
    await menu.getByRole('button',{name:'AI suggestion',exact:true}).click()
    await expect(page.getByTestId('durable-reference-ready')).toBeVisible()
    const row=scenario.suggestions[0]
    expect(row.target.kind).toBe(kind);expect(row.target.id).toBe(id)
    expect(row.apply_supported).toBe(false);expect(row.settings).toEqual([])
    const native=(await page.evaluate(()=>window.__meshAnnotations)).at(-1)
    expect(native.requestId).toBe(row.suggestion_request_id);expect(native.connected).toBe(true);expect(native.activation).toBe(true)
    expect(Object.keys(native.options.metadata)).toEqual(['reference'])
    expect(native.options.initialComment).toContain(scenario.state.name)
    expect(row.target_context.details).not.toHaveProperty('scad_code')
    await page.getByRole('button',{name:'Close suggestion reference'}).click()
  }
  expect(scenario.suggestions).toHaveLength(targets.length)
  await expect(page.getByTestId('assistant-mode-toggle')).toHaveCount(0)
  expect(scenario.state.revision).toBe(initialRevision)
  assertMeshReferenceOnly(scenario)
})


test('retained Check reads saved inputs and opens the manual source viewer without a model or computation', async ({page}) => {
  const scenario=inletFixture(); await install(page,scenario)
  await expect(page.locator('button.brand')).toContainText('isolated')
  await page.getByRole('button',{name:'Check',exact:true}).click()
  const dialog=page.getByRole('dialog',{name:'Case inspection'})
  await expect(dialog).toContainText('blocking findings')
  await dialog.getByRole('button',{name:'Open input file',exact:true}).click()
  await expect(page.getByTestId('workspace-settings').getByTestId('settings-source').locator('textarea[spellcheck="false"]')).toHaveValue(/boundary_xmin/)
  expect(scenario.calls.filter(row=>row.pathname.endsWith('/check')).map(row=>row.method)).toEqual(['GET'])
  expect(scenario.calls.filter(row=>row.pathname.includes('/generate') || row.pathname.includes('/agent/prompt') || row.pathname.includes('/providers'))).toEqual([])
  expect(scenario.calls.find(row=>row.pathname==='/api/solver/source/file/read').body).toEqual({case_path:casePath,context:'bc_boundary_xmin',relative_path:'0/U'})
  expect(scenario.state.revision).toBe(initialRevision)
  expect(scenario.pageErrors).toEqual([])
})

test('dimension label native reference keeps its original keyboard target, observed value and unit', async ({page}) => {
  await installMeshAnnotationHost(page)
  await page.route('**/dimension-reference-fixture', route=>route.fulfill({contentType:'text/html',body:'<!doctype html><html><body><div id="app"></div><script type="module" src="/tests/dimension-reference-fixture.js"></script></body></html>'}))
  await page.goto(new URL('dimension-reference-fixture',url).href)
  const target=page.getByRole('button',{name:'Reference Length X',exact:true})
  await target.press('Shift+F10')
  await page.getByRole('button',{name:'AI suggestion',exact:true}).click()
  await expect(page.getByTestId('durable-reference-ready')).toBeVisible()
  const native=(await page.evaluate(()=>window.__meshAnnotations)).at(-1)
  expect(native.sameTarget).toBe(true);expect(native.activation).toBe(true);expect(native.connected).toBe(true)
  expect(native.options.initialComment).toContain('Length X');expect(native.options.initialComment).toContain('2 m')
  const [request]=await page.evaluate(()=>window.__dimensionRequests)
  expect(request.reference.kind).toBe('dimension');expect(request.reference.id).toBe('length_x')
  expect(request.requestId).toBe(native.requestId)
})


test('Case session Check evaluates saved inputs while the current draft stays unsaved', async ({ page }) => {
  const scenario = inletFixture(); await install(page, scenario)
  const before = structuredClone(scenario.state.configuration.configuration)
  await page.getByRole('button', { name: /^boundary_xmin/ }).first().click()
  const inlet = page.getByTestId('boundary-inlet-properties')
  await inlet.getByLabel('Edit boundary', { exact: true }).click()
  await inlet.getByLabel('Mean speed sample 3').fill('0.025')
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  await page.getByRole('button', { name: 'Check', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Case inspection', exact: true })
  await expect(dialog).toContainText('This check reads saved server inputs, not your unsaved edits.')
  await expect(dialog).toContainText('does not run or certify a full simulation')
  await dialog.getByRole('button', { name: 'Close inspection', exact: true }).click()
  await expect(inlet.getByLabel('Mean speed sample 3')).toHaveValue('0.025')
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  expect(scenario.state.configuration.configuration).toEqual(before)
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute')).toEqual([])
  expectCleanFixture(scenario)
})

function persistentTask(id = 'persisted-job') {
  return { job_id: id, status: 'done', n_steps: 1, return_code: 0, application: 'pimpleFoam',
    timesteps: [{ time: .02, residuals: { Ux: { initial: .001, final: .0001, iterations: 1 } } }], log_tail: 'Synthetic persisted solver log', recovered_at: 1 }
}
async function chooseCase(page, name) {
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  await page.getByRole('row').filter({ has: page.getByText(name, { exact: true }) })
    .getByRole('button', { name: `Open ${name}`, exact: true }).click()
  await expect(page.getByRole('button', { name: 'Close Load Case', exact: true })).not.toBeVisible()
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toBeEnabled()
}

test('Case opens with a separate authorization warning when the binding read is denied', async ({ page }) => {
  const scenario = fixture()
  await install(page, scenario)
  scenario.denyBinding = true
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  await page.getByRole('button', { name: 'Open ' + caseName, exact: true }).click()
  await expect(page.getByRole('button', { name: 'Close Load Case', exact: true })).not.toBeVisible()
  await expect(page.locator('.case-feedback')).toContainText('Case loaded. Workbench could not verify the Case identity.')
  await expect(page.locator('body')).not.toContainText('load failed')
  expectCleanFixture(scenario)
})

test('persisted solver task is re-read after page reconnect without making inputs dirty', async ({ page }) => {
  const scenario = inletFixture(); scenario.solverTask = persistentTask(); await install(page, scenario)
  await page.getByRole('button', { name: /open Solver › Live log/ }).click()
  const properties = page.getByRole('region', { name: 'Properties', exact: true })
  await expect(properties).toContainText('persisted-j'); await expect(properties).toContainText('done')
  await expect(page.locator('.save-status')).toHaveText('Settings saved · files pending')
  const before = scenario.calls.filter(call => call.pathname === '/api/solver/residuals_by_case').length
  await visitWorkbench(page); await chooseCase(page, caseName)
  await page.getByRole('button', { name: /open Solver › Live log/ }).click()
  await expect(properties).toContainText('persisted-j'); await expect(properties).toContainText('done')
  expect(scenario.calls.filter(call => call.pathname === '/api/solver/residuals_by_case').length).toBeGreaterThan(before)
  await expect(page.locator('.save-status')).toHaveText('Settings saved · files pending')
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute' || call.pathname === '/api/solver/run')).toEqual([])
  expect(scenario.state.revision).toBe(initialRevision); expectCleanFixture(scenario)
})

test('Case A→B→A ignores the obsolete solver reattachment response', async ({ page }) => {
  const scenario = inletFixture(), other = structuredClone(scenario.state)
  other.case_id = 'case-b'; other.case_path = '/tmp/ofw-isolated-save-test/Case_B'; other.name = 'Case B'
  other.workflow.caseName = other.name; other.workflow.geometry.case_path = other.case_path
  scenario.cases = [scenario.state, other]
  let release, first = true, returned = false
  scenario.solverReadback = async target => {
    if (target === casePath && first) { first = false; await new Promise(resolve => { release = resolve }); returned = true; return persistentTask('obsolete-job') }
    return target === casePath ? persistentTask('current-job') : null
  }
  await install(page, scenario); await expect.poll(() => Boolean(release)).toBe(true)
  await chooseCase(page, other.name); await chooseCase(page, caseName)
  await page.getByRole('button', { name: /open Solver › Live log/ }).click()
  const properties = page.getByRole('region', { name: 'Properties', exact: true })
  await expect(properties).toContainText('current-job'); release(); await expect.poll(() => returned).toBe(true)
  await page.waitForTimeout(100)
  await expect(properties).toContainText('current-job'); await expect(properties).not.toContainText('obsolete-job')
  await expect(page.locator('.save-status')).toHaveText('Settings saved · files pending')
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute')).toEqual([])
  expectCleanFixture(scenario)
})


function nativeLoadFixture() {
  const scenario = inletFixture(), state = scenario.state
  const patches = state.configuration.configuration.boundaries.map(row => ({ name: row.name,
    mesh_patch_type: ['xmin', 'xmax'].includes(row.target) ? 'patch' : 'wall', n_faces: 24 }))
  state.workflow.caseStatus = { has_mesh: true, mesh_boundary_patches: patches,
    native_boundary_conditions: structuredClone(state.case_status.native_boundary_conditions) }
  state.case_status = { has_mesh: true, inspection_status: 'not_checked', mesh_synchronization: 'unknown' }
  return scenario
}
async function expectNativeLoadFields(page, scenario) {
  for (const patch of scenario.state.workflow.caseStatus.mesh_boundary_patches) {
    const badge = page.getByTestId('mesh-boundary-node').filter({ has: page.locator(`[title="${patch.name}"]`) })
    const fields = scenario.state.workflow.caseStatus.native_boundary_conditions[patch.name]
    await expect(badge).toHaveAttribute('title', new RegExp(`Mesh type: ${patch.mesh_patch_type}\n`))
    for (const [field, entry] of Object.entries(fields)) await expect.poll(() => badge.getAttribute('title')).toContain(`${field}: ${entry.type} (${entry.source})`)
  }
  await page.getByRole('button', { name: /^boundary_xmin/ }).first().click()
  const fields = page.getByTestId('native-patch-fields')
  await expect(fields.locator('button[title="0/U: boundary_xmin = timeVaryingMappedFixedValue"]')).toBeVisible()
  await expect(fields.locator('button[title="0/p: boundary_xmin = zeroGradient"]')).toBeVisible()
}

test('server Case-load native catalogs survive partial binding without checking or saving local drafts', async ({ page }) => {
  const scenario = nativeLoadFixture(); await install(page, scenario)
  const canonical = structuredClone(scenario.state.configuration.configuration)
  await expectNativeLoadFields(page, scenario)
  const inlet = page.getByTestId('boundary-inlet-properties')
  await inlet.getByLabel('Edit boundary', { exact: true }).click()
  await inlet.getByLabel('Mean speed sample 3').fill('0.025')
  await page.getByRole('button', { name: 'Check', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Case inspection', exact: true })
  await expect(dialog).toContainText('This check reads saved server inputs, not your unsaved edits.')
  await dialog.getByRole('button', { name: 'Close inspection', exact: true }).click()
  await expectNativeLoadFields(page, scenario)
  await expect(inlet.getByLabel('Mean speed sample 3')).toHaveValue('0.025')
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  scenario.state.revision = nextRevision
  await expect(page.locator('.save-status')).toHaveAttribute('title', /Saved Case changed/, { timeout: 10000 })
  await expect(page.getByTestId('native-patch-fields')).toContainText('Field conditions have not been recorded')
  await expect(page.getByTestId('mesh-boundary-node').first()).toHaveAttribute('title', /Mesh type: unknown/)
  await expect(inlet.getByLabel('Mean speed sample 3')).toHaveValue('0.025')
  expect(scenario.state.configuration.configuration).toEqual(canonical)
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute')).toEqual([])
  expectCleanFixture(scenario)
})

test('server native catalogs stay in their original Case and require a fresh load after A→B→A', async ({ page }) => {
  const scenario = nativeLoadFixture(), other = structuredClone(scenario.state)
  other.case_id = 'case-b'; other.case_path = '/tmp/ofw-isolated-save-test/Case_B'; other.name = 'Case B'
  other.workflow.caseName = other.name; other.workflow.geometry.case_path = other.case_path
  other.workflow.caseStatus = { has_mesh: false, native_boundary_conditions: {}, mesh_boundary_patches: [] }
  other.case_status = { has_mesh: false, inspection_status: 'not_checked' }; scenario.cases = [scenario.state, other]
  await install(page, scenario); await expectNativeLoadFields(page, scenario)
  await chooseCase(page, other.name)
  await expect(page.getByTestId('mesh-boundary-node')).toHaveCount(0)
  await expect(page.getByTestId('native-patch-fields')).toHaveCount(0)
  await expect(page.getByRole('region', { name: 'Properties', exact: true })).not.toContainText('timeVaryingMappedFixedValue')
  scenario.state.workflow.caseStatus = { has_mesh: false, native_boundary_conditions: {}, mesh_boundary_patches: [] }
  scenario.state.case_status.has_mesh = false
  await chooseCase(page, caseName)
  await expect(page.getByTestId('mesh-boundary-node')).toHaveCount(0)
  await expect(page.getByTestId('native-patch-fields')).toHaveCount(0)
  await expect(page.getByRole('region', { name: 'Properties', exact: true })).not.toContainText('timeVaryingMappedFixedValue')
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute')).toEqual([])
  expectCleanFixture(scenario)
})


test('Check retains its saved-input report and task readback across equal-identity parent evidence polls', async ({ page }) => {
  const scenario = inletFixture(); scenario.persistInspection = true; scenario.solverTask = persistentTask()
  await install(page, scenario)
  await page.getByRole('button', { name: /open Solver › Live log/ }).click()
  const properties = page.getByRole('region', { name: 'Properties', exact: true })
  await expect(properties).toContainText('persisted-j'); await expect(properties).toContainText('done')
  await page.getByRole('button', { name: 'Check', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Case inspection', exact: true })
  const summary = dialog.locator('[aria-label="Inspection summary"]')
  await expect(summary).toContainText('1 blocking findings')
  await expect.poll(() => scenario.calls.filter(call => call.pathname.endsWith('/inspection')).length).toBeGreaterThan(0)
  const bindings = scenario.calls.filter(call => call.pathname === '/api/codex-bridge/binding').length
  const tasks = scenario.calls.filter(call => call.pathname === '/api/solver/residuals_by_case').length
  await expect.poll(() => scenario.calls.filter(call => call.pathname === '/api/codex-bridge/binding').length, { timeout: 12000 }).toBeGreaterThanOrEqual(bindings + 2)
  await page.waitForTimeout(100)
  await expect(summary).toContainText('1 blocking findings')
  await expect(dialog).not.toContainText('No current inspection is available')
  await expect(properties).toContainText('persisted-j'); await expect(properties).toContainText('done')
  expect(scenario.calls.filter(call => call.pathname === '/api/solver/residuals_by_case')).toHaveLength(tasks)
  await expect(page.locator('.save-status')).toHaveText('Settings saved · files pending')
  expect(scenario.state.revision).toBe(initialRevision)
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute' || call.pathname === '/api/solver/run')).toEqual([])
  expectCleanFixture(scenario)
})

test('Case A→B→A rejects an older Check response while retaining the newer report', async ({ page }) => {
  const scenario = inletFixture(), other = structuredClone(scenario.state)
  other.case_id = 'case-b'; other.case_path = '/tmp/ofw-isolated-save-test/Case_B'; other.name = 'Case B'
  other.workflow.caseName = other.name; other.workflow.geometry.case_path = other.case_path
  scenario.cases = [scenario.state, other]
  let release, requested = 0, returned = false
  scenario.checkReadback = async report => {
    if (++requested === 1) {
      await new Promise(resolve => { release = resolve }); returned = true
      return { ...report, overall: { ...report.overall, errors: 99 } }
    }
    return report
  }
  await install(page, scenario)
  await page.getByRole('button', { name: 'Check', exact: true }).click()
  await expect.poll(() => Boolean(release)).toBe(true)
  const dialog = page.getByRole('dialog', { name: 'Case inspection', exact: true })
  await dialog.getByRole('button', { name: 'Close inspection', exact: true }).click()
  await chooseCase(page, other.name); await chooseCase(page, caseName)
  await page.getByRole('button', { name: 'Check', exact: true }).click()
  const summary = dialog.locator('[aria-label="Inspection summary"]')
  await expect(summary).toContainText('1 blocking findings')
  release(); await expect.poll(() => returned).toBe(true); await page.waitForTimeout(100)
  await expect(summary).toContainText('1 blocking findings')
  await expect(dialog).not.toContainText('99 blocking findings')
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute')).toEqual([])
  expect(scenario.state.revision).toBe(initialRevision); expectCleanFixture(scenario)
})


test('linked Load Case survives an eventless binding transition without losing the page', async ({ page }) => {
  const scenario = fixture()
  await install(page, scenario)
  linkFixture(scenario)
  await expect.poll(() => scenario.uiAcks.some(ack => ack.ui_status === 'synced')).toBe(true)
  await page.route('**/api/codex-bridge/ui/select', async route => {
    scenario.binding = { ...scenario.binding, binding_version: scenario.binding.binding_version + 1 }
    await route.fulfill({ json: scenario.binding })
  })
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  await page.getByRole('row').filter({ has: page.getByText(caseName, { exact: true }) })
    .getByRole('button', { name: `Open ${caseName}`, exact: true }).click()
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toBeEnabled()
  await expect(page.getByText('prepFoam startup error', { exact: false })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Case identity' })).toContainText(caseName)
  expect(scenario.pageErrors).toEqual([])
  expect(scenario.state.revision).toBe(initialRevision)
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute')).toHaveLength(0)
})


test('failed linked Load Case stays stable through polling and retries only on explicit user request', async ({ page }) => {
  const scenario = inletFixture()
  await install(page, scenario)
  const original = structuredClone(scenario.state)
  scenario.state.case_path = '/tmp/ofw-isolated-save-test/Retry_B'
  scenario.state.name = 'Retry B'; scenario.state.workflow.caseName = scenario.state.name
  scenario.state.workflow.geometry.case_path = scenario.state.case_path
  scenario.loadFailure = true
  linkFixture(scenario)
  await expect(page.getByTestId('interaction-status')).toHaveText('Display failed')
  await expect(page.getByTestId('interaction-status')).toHaveAttribute('title', 'Request failed with status code 500')
  const retry = page.getByRole('button', { name: 'Retry loading', exact: true })
  await expect(retry).toBeVisible()
  const loads = scenario.calls.filter(call => call.pathname === '/api/case/load').length
  const polls = scenario.calls.filter(call => call.pathname === '/api/codex-bridge/ui/poll').length
  await expect.poll(() => scenario.calls.filter(call => call.pathname === '/api/codex-bridge/ui/poll').length).toBeGreaterThanOrEqual(polls + 4)
  expect(scenario.calls.filter(call => call.pathname === '/api/case/load')).toHaveLength(loads)
  await expect(page.getByTestId('interaction-status')).toHaveText('Display failed')
  expect(scenario.uiAcks.some(ack => ack.ui_status === 'synced')).toBe(false)
  scenario.loadFailure = false
  await retry.focus(); await page.keyboard.press('Enter')
  await expect.poll(() => scenario.uiAcks.some(ack => ack.ui_status === 'synced')).toBe(true)
  await expect(retry).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Case identity' })).toContainText('Retry B')
  expect(scenario.calls.filter(call => call.pathname === '/api/case/load')).toHaveLength(loads + 1)
  await page.getByRole('button', { name: /^boundary_xmin/ }).first().click()
  await page.getByTestId('boundary-inlet-properties').getByLabel('Edit boundary', { exact: true }).click()
  const speed = page.getByTestId('boundary-inlet-properties').getByRole('spinbutton', { name: 'Mean speed sample 3' })
  await speed.fill('0.027'); scenario.state.revision = nextRevision
  await expect.poll(() => scenario.calls.filter(call => call.pathname === '/api/codex-bridge/ui/poll').at(-1)?.body.dirty).toBe(true)
  await expect(speed).toHaveValue('0.027')
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  expect(scenario.uiAcks.some(ack => ack.revision === nextRevision && ack.ui_status === 'synced')).toBe(false)
  expect(scenario.calls.filter(call => call.pathname === '/api/case/load')).toHaveLength(loads + 1)
  expect(scenario.state.configuration.configuration).toEqual(original.configuration.configuration)
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute' || call.pathname === '/api/solver/run')).toEqual([])
  expectCleanFixture(scenario)
})

function stepFixture() {
  const scenario = fixture(), configuration = structuredClone(stepExample)
  scenario.state.name = 'Steady_step_SST_isolated'; scenario.state.workflow.caseName = scenario.state.name
  scenario.state.case_path = '/tmp/ofw-isolated-save-test/Steady_step_SST_isolated'
  scenario.state.configuration = { schema_version: 1, configuration, stage: 'configuration_draft', preparation: { status: 'not_prepared' } }
  scenario.state.workflow.configurationDraft = configuration
  scenario.state.workflow.solverConfig = stepPreset
  scenario.state.workflow.geometry = { ...scenario.state.workflow.geometry, case_name: scenario.state.name, case_path: scenario.state.case_path, mesh_kind: 'blockMesh',
    domain: [2.286, .1143, .0127], params: { source: 'blockmesh', mesh_pending: true, topology: 'backwardFacingStep2D-v2206', modules: [] } }
  return scenario
}
async function expandStepBoundary(page) {
  await page.getByTestId('compact-boundary-properties').getByTestId('expand-boundary-groups').click()
}
async function openStepBoundary(page, name) {
  await page.getByTestId('configured-step-patch-node').filter({ has: page.getByText(name, { exact: true }) }).click()
  await expandStepBoundary(page)
}

test('SST boundary fields stay compact until expanded', async ({ page }) => {
  const scenario = stepFixture()
  await install(page, scenario)
  await openStepBoundary(page, 'inlet')
  const panel = page.getByTestId('compact-boundary-properties')
  await expect(panel.getByRole('button', { name: 'Collapse all', exact: true })).toBeVisible()
  await expect(panel.getByRole('button', { name: 'Collapse U fields', exact: true })).toBeVisible()
  await expect(page.getByLabel('Inlet Ux', { exact: true })).toHaveValue('44.2')
  await expect(page.getByLabel('Inlet turbulent kinetic energy k', { exact: true })).toHaveValue('0.00109')
  await expect(page.getByLabel('Inlet specific dissipation ω', { exact: true })).toHaveValue('181728')
  await panel.getByRole('button', { name: 'Collapse all', exact: true }).click()
  await expect(panel.getByRole('button', { name: 'Expand all', exact: true })).toBeVisible()
  await expect(page.getByLabel('Inlet Ux', { exact: true })).toHaveCount(0)
  await expect(page.getByLabel('Inlet turbulent kinetic energy k', { exact: true })).toHaveCount(0)
  expect(scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute')).toHaveLength(0)
  expectCleanFixture(scenario)
})

async function stepFileChangesButton(page) {
  // Native review stays in Numerics while geometry and boundary properties remain compact.
  await openNumericsFile(page, 'controlDict')
  return page.getByRole('button', { name: 'Show file changes', exact: true })
}

test('SST step Properties saves dimensional settings before explicit native preview and apply', async ({ page }) => {
  const scenario = stepFixture()
  await install(page, scenario)
  await openNumericsFile(page, 'controlDict')
  const panel = page.getByTestId('rans-step-properties')
  await resizeProperties(page, 190)
  await expect(panel).toContainText('k–ω SST')
  await expect(panel).toContainText('iteration indices')
  await page.getByLabel('Maximum SIMPLE iterations', { exact: true }).fill('30')
  await page.getByLabel('Write fields every', { exact: true }).fill('30')
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  await expect((await stepFileChangesButton(page))).toBeDisabled()
  let releaseReload
  scenario.caseLoadGate = new Promise(resolve => { releaseReload = resolve })
  const priorLoads = scenario.calls.filter(call => call.pathname === '/api/case/load').length
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.poll(() => scenario.state.configuration.configuration.parameters.max_iterations.value).toBe(30)
  await expect(page.getByLabel('Maximum SIMPLE iterations', { exact: true })).toHaveValue('30')
  expect(scenario.calls.filter(call => call.body?.action?.kind === 'prepare_case')).toEqual([])
  await expect.poll(() => scenario.calls.filter(call => call.pathname === '/api/case/load').length).toBeGreaterThan(priorLoads)
  await openStepBoundary(page, 'inlet')
  await expect(page.getByLabel('Inlet specific dissipation ω', { exact: true })).toHaveValue('181728')
  await expect(panel).toContainText('inlet')
  const reloadResponse = page.waitForResponse(response => new URL(response.url()).pathname === '/api/case/load')
  releaseReload(); scenario.caseLoadGate = null; await (await reloadResponse).finished()
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
  await expect(page.getByLabel('Inlet specific dissipation ω', { exact: true })).toHaveValue('181728')
  await page.getByLabel('Inlet Ux', { exact: true }).fill('40')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.poll(() => scenario.state.configuration.configuration.parameters.inlet_velocity.value).toBe(40)
  await expect(page.getByLabel('Inlet Ux', { exact: true })).toHaveValue('40')
  await (await stepFileChangesButton(page)).click()
  await expect(page.getByRole('button', { name: 'Apply reviewed native files', exact: true })).toBeVisible()
  expect(scenario.calls.filter(call => call.body?.action?.kind === 'prepare_case').map(call => call.body.preview)).toEqual([true])
  await page.getByRole('button', { name: 'Apply reviewed native files', exact: true }).scrollIntoViewIfNeeded()
  await page.screenshot({ path: path.join(evidence, 'rans-step-reviewed-preview.png') })
  await page.getByRole('button', { name: 'Apply reviewed native files', exact: true }).click()
  await expect.poll(() => scenario.calls.filter(call => call.body?.action?.kind === 'prepare_case').length).toBe(2)
  expect(scenario.calls.filter(call => call.body?.action?.kind === 'prepare_case')[1].body.action.preview_id).toBe('native-preview')
  expectCleanFixture(scenario)
})

test('SST step draft survives saved-only Check and external native conflict without file application', async ({ page }) => {
  const scenario = stepFixture()
  await install(page, scenario)
  await openNumericsFile(page, 'fvSolution')
  await page.getByLabel('Velocity relaxation', { exact: true }).fill('0.6')
  await page.getByRole('button', { name: 'Check', exact: true }).click()
  await expect(page.getByRole('dialog', { name: 'Case inspection', exact: true })).toBeVisible()
  expect(scenario.state.configuration.configuration.parameters.velocity_relaxation.value).toBe(0.7)
  await page.getByRole('button', { name: 'Close inspection', exact: true }).click()
  await expect(page.getByLabel('Velocity relaxation', { exact: true })).toHaveValue('0.6')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.poll(() => scenario.state.configuration.configuration.parameters.velocity_relaxation.value).toBe(0.6)
  scenario.nativeConflict = true
  await (await stepFileChangesButton(page)).click()
  await expect(page.getByTestId('rans-step-properties').getByRole('alert')).toContainText('0/U was edited externally')
  await expect(page.getByRole('button', { name: 'Apply reviewed native files', exact: true })).toHaveCount(0)
  expect(scenario.calls.filter(call => call.body?.action?.kind === 'prepare_case' && !call.body.preview)).toEqual([])
  expectCleanFixture(scenario)
})

test('SST step A→B→A discards an obsolete native preview and permits a fresh review', async ({ page }) => {
  const scenario = stepFixture(), other = structuredClone(scenario.state)
  other.case_id = 'case-b'; other.case_path = '/tmp/ofw-isolated-save-test/Case_B'; other.name = 'Case B'
  other.workflow.caseName = other.name; other.workflow.geometry.case_path = other.case_path
  scenario.cases = [scenario.state, other]
  let release, first = true, returned = false
  scenario.preparePreviewResponse = async () => {
    if (first) { first = false; await new Promise(resolve => { release = resolve }); returned = true
      return { status: 'not_executed', preview_id: 'obsolete-preview', changes: [{ name: 'obsolete-native-file' }] } }
    return { status: 'not_executed', preview_id: 'fresh-preview', changes: [{ name: '0/omega' }] }
  }
  await install(page, scenario)
  await openNumericsFile(page, 'controlDict')
  await (await stepFileChangesButton(page)).click()
  await expect.poll(() => Boolean(release)).toBe(true)
  await chooseCase(page, other.name); await chooseCase(page, scenario.state.name)
  await openNumericsFile(page, 'controlDict')
  release(); await expect.poll(() => returned).toBe(true)
  await expect(page.getByTestId('rans-step-properties')).not.toContainText('obsolete-native-file')
  await expect(page.getByRole('button', { name: 'Apply reviewed native files', exact: true })).toHaveCount(0)
  await expect((await stepFileChangesButton(page))).toBeEnabled()
  await (await stepFileChangesButton(page)).click()
  await expect(page.getByTestId('rans-step-properties')).toContainText('0/omega')
  expect(scenario.calls.filter(call => call.body?.action?.kind === 'prepare_case' && !call.body.preview)).toEqual([])
  expectCleanFixture(scenario)
})


test('SST fresh teaching Case exposes every supported node and exact Check navigation before mesh', async ({ page }) => {
  const scenario = stepFixture(); scenario.freshCreation = true; scenario.persistInspection = true
  await install(page, scenario)
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  await page.getByRole('button', { name: 'New case', exact: true }).click()
  await page.getByLabel('New Case name').fill('R1_step_SST_manual')
  await page.getByRole('button', { name: 'Create step example', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Case identity' })).toContainText('R1_step_SST_manual')
  const panel = page.getByTestId('rans-step-properties')
  await expect(page.getByLabel('Step height (m)', { exact: true })).toHaveValue('0.0127')
  await expect(page.getByTestId('mesh-boundary-node')).toHaveCount(0)
  await expect(page.getByTestId('configured-step-patch-node')).toHaveCount(8)
  await page.getByLabel('Step height (m)', { exact: true }).fill('0.02')
  await page.getByLabel('Startup cells X', { exact: true }).fill('6')
  await page.getByTestId('geometry-materials-node').click()
  await page.getByLabel('Kinematic viscosity', { exact: true }).fill('0.00002')
  await page.getByLabel('Fluid name', { exact: true }).fill('')
  await openInitialAdvanced(page)
  await expect(page.getByLabel('Initial Ux', { exact: true })).toHaveValue('1e-8')
  await expect(page.getByLabel('Initial ω', { exact: true })).toHaveValue('181728')
  const patchNode = name => page.getByTestId('configured-step-patch-node').filter({ has: page.getByText(name, { exact: true }) })
  await openStepBoundary(page, 'inlet')
  await expect(panel).toContainText('inlet')
  await expect(page.getByLabel('Outlet kinematic pressure', { exact: true })).toHaveCount(0)
  await page.getByLabel('Inlet Ux', { exact: true }).fill('40')
  await page.getByLabel('Inlet specific dissipation ω', { exact: true }).fill('')
  await openStepBoundary(page, 'outlet')
  await expect(page.getByLabel('Inlet Ux', { exact: true })).toHaveCount(0)
  await page.getByLabel('Outlet kinematic pressure', { exact: true }).fill('0.5')
  for (const name of ['lowerWallStartup', 'upperWallStartup', 'upperWall', 'lowerWall', 'front', 'back']) {
    await openStepBoundary(page, name)
    await expect(panel).toContainText(name.includes('Startup') ? 'symmetryPlane' : ['front', 'back'].includes(name) ? 'empty' : 'nutUBlendedWallFunction')
  }
  await openNumericsFile(page, 'controlDict')
  await expect(page.getByLabel('Maximum SIMPLE iterations', { exact: true })).toBeVisible()
  await expect(page.getByLabel('Velocity relaxation', { exact: true })).toHaveCount(0)
  await openNumericsFile(page, 'fvSolution')
  await expect(page.getByLabel('Velocity relaxation', { exact: true })).toBeVisible()
  await expect(page.getByLabel('Maximum SIMPLE iterations', { exact: true })).toHaveCount(0)
  await openNumericsFile(page, 'fvSchemes')
  await expect(panel).toContainText('bounded Gauss upwind')
  await expect(panel.getByRole('spinbutton')).toHaveCount(0)
  await page.getByTestId('workspace-solver').click()
  const solverPanel = page.locator('[data-workflow-selection]')
  await expect(solverPanel).toContainText('simpleFoam')
  await expect(page.getByTestId('workspace-solver')).toContainText('simpleFoam')
  await expect(solverPanel.getByTestId('solver-profile-trigger')).toHaveCount(0)
  await expect(solverPanel.getByRole('spinbutton')).toHaveCount(0)
  await page.getByTestId('monitor-overview-node').click()
  await expect(panel).toContainText('residuals, inletFlow, outletFlow, downstream')
  await panel.getByText('Definitions', { exact: true }).click()
  await expect(page.locator('.tree-group-header').filter({ hasText: 'Monitor' })).toHaveAttribute('title', /4 owned definitions/)
  await expect(panel).toContainText('finite empty-direction thickness')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.poll(() => scenario.state.configuration.configuration.parameters.inlet_omega.value).toBe(null)
  const saved = scenario.state.configuration.configuration
  expect(saved.backward_step).toMatchObject({ step_height_m: 0.02, cells: [6,44,32,42,16,8] })
  expect(saved.parameters.kinematic_viscosity.value).toBe(0.00002)
  expect(saved.parameters.outlet_pressure.value).toBe(0.5)
  scenario.checkReadback = report => ({ ...report, findings: [{ id: 'rans-input:missing_input:parameters.inlet_omega', severity: 'error',
    observed: 'Supply inlet_omega in 1/s', location: { node: 'bc_inlet', entity: 'inlet', field: 'inlet_omega' } },
    { id: 'rans-input:invalid_input:intent.fluid', severity: 'error', observed: 'Supply a fluid name', location: { node: 'geom_materials', field: 'intent.fluid' } }] })
  await page.getByTestId('geometry-materials-node').click()
  await page.getByRole('button', { name: 'Check', exact: true }).click()
  await expect(page.getByRole('dialog', { name: 'Case inspection' })).toContainText('Supply inlet_omega in 1/s')
  await page.getByRole('dialog', { name: 'Case inspection' }).locator('.finding').filter({ hasText: 'Supply a fluid name' }).getByRole('button', { name: 'View settings', exact: true }).click()
  await expect(page.getByLabel('Fluid name', { exact: true })).toHaveValue('')
  await page.getByLabel('Fluid name', { exact: true }).fill('air')
  await page.getByRole('button', { name: 'Check', exact: true }).click()
  await page.getByRole('dialog', { name: 'Case inspection' }).locator('.finding').filter({ hasText: 'Supply inlet_omega in 1/s' }).getByRole('button', { name: 'View settings', exact: true }).click()
  await expect(panel).toContainText('inlet')
  await expandStepBoundary(page)
  await expect(page.getByLabel('Inlet specific dissipation ω', { exact: true })).toHaveValue('')
  await page.getByLabel('Inlet specific dissipation ω', { exact: true }).fill('181728')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.poll(() => scenario.state.configuration.configuration.parameters.inlet_omega.value).toBe(181728)
  await (await stepFileChangesButton(page)).click()
  await expect(page.getByRole('button', { name: 'Apply reviewed native files', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Apply reviewed native files', exact: true }).click()
  await expect.poll(() => scenario.state.configuration.preparation.status).toBe('native_generated')
  await chooseCase(page, scenario.state.name)
  await page.getByTestId('geometry-parameters-node').click()
  await expect(page.getByLabel('Step height (m)', { exact: true })).toHaveValue('0.02')
  await expect(page.getByLabel('Startup cells X', { exact: true })).toHaveValue('6')
  await resizeProperties(page, 190)
  await page.screenshot({ path: path.join(evidence, 'r1-step-edited-geometry.png') })
  await page.getByTestId('geometry-materials-node').click()
  await expect(page.getByLabel('Kinematic viscosity', { exact: true })).toHaveValue('0.00002')
  await page.screenshot({ path: path.join(evidence, 'r1-step-edited-viscosity.png') })
  await openStepBoundary(page, 'outlet')
  await expect(page.getByLabel('Outlet kinematic pressure', { exact: true })).toHaveValue('0.5')
  await openStepBoundary(page, 'inlet')
  await expect(page.getByLabel('Inlet Ux', { exact: true })).toHaveValue('40')
  await page.screenshot({ path: path.join(evidence, 'r1-step-edited-inlet.png') })
  expectCleanFixture(scenario)
})

test('SST saved mesh remains inspectable after velocity and output Save while height and counts invalidate it', async ({ page }) => {
  const scenario = stepFixture(); scenario.meshSave = true
  const g = scenario.state.workflow.geometry
  g.mesh_path = `${scenario.state.case_path}/mesh.vtu`; g.nodes = 3120; g.tets = 2544
  g.patches = ['inlet','outlet','lowerWallStartup','upperWallStartup','upperWall','lowerWall','front','back']
  g.params.mesh_pending = false
  scenario.state.workflow.caseStatus = { has_mesh: true, mesh_boundary_patches: g.patches.map(name => ({ name,
    mesh_patch_type: name.includes('Startup') ? 'symmetryPlane' : ['front','back'].includes(name) ? 'empty' : name.includes('Wall') ? 'wall' : 'patch' })) }
  delete scenario.state.configuration.configuration.intent.fluid
  const metadata = structuredClone(g)
  await install(page, scenario)
  await page.getByTestId('geometry-materials-node').click()
  await expect(page.getByLabel('Fluid name', { exact: true })).toHaveValue('')
  await page.getByLabel('Fluid name', { exact: true }).fill('air')
  await openStepBoundary(page, 'inlet')
  await page.getByLabel('Inlet Ux', { exact: true }).fill('40')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.poll(() => scenario.state.configuration.configuration.parameters.inlet_velocity.value).toBe(40)
  await expect(page.getByTestId('configured-step-patch-node').and(page.locator('[data-patch-name="inlet"]')))
    .toHaveAttribute('title', /generated mesh type: patch/)
  await expect(page.getByRole('button', { name: 'Boundaries', exact: true }).first()).toHaveAttribute('title', /8 generated/)
  expect(scenario.state.workflow.geometry).toEqual(metadata)
  await openNumericsFile(page, 'controlDict')
  await page.getByLabel('Write fields every', { exact: true }).fill('25')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.poll(() => scenario.state.configuration.configuration.parameters.write_interval.value).toBe(25)
  expect(scenario.state.workflow.geometry).toEqual(metadata)
  await page.getByTestId('geometry-parameters-node').click()
  await page.getByLabel('Step height (m)', { exact: true }).fill('0.02')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.poll(() => scenario.state.workflow.geometry.params.mesh_pending).toBe(true)
  expect(scenario.state.workflow.geometry.mesh_path).toBe(metadata.mesh_path)
  expect(scenario.state.workflow.geometry.patches).toEqual(metadata.patches)
  await expect(page.getByRole('button', { name: 'Boundaries', exact: true }).first()).toHaveAttribute('title', /8 generated/)
  await page.getByLabel('Startup cells X', { exact: true }).fill('6')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.poll(() => scenario.state.configuration.configuration.backward_step.cells[0]).toBe(6)
  expect(scenario.state.workflow.geometry.params.mesh_pending).toBe(true)
  expectCleanFixture(scenario)
})

function meshFixture() {
  const scenario = stepFixture()
  Object.assign(scenario, { meshSave: true, meshRevision: 0, meshRequests: {}, meshJobs: {}, meshOperations: [] })
  return scenario
}
const meshWrites = scenario => scenario.calls.filter(row => row.pathname === '/api/codex-bridge/execute' && row.body.action.kind === 'generate_blockmesh' && !row.body.preview)
async function openStepMesh(page) {
  // Monitor also has an Overview. Keep the Mesh row below the sticky tree header.
  const overview = page.locator('[data-tree-section="mesh"]').getByRole('button', { name: 'Overview', exact: true })
  await overview.evaluate(row => row.scrollIntoView({ block: 'center', behavior: 'instant' }))
  await overview.click()
  await expect(overview).toHaveAttribute('aria-current', 'page')
  await expect(page.getByTestId('sst-mesh-overview')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Refresh task status', exact: true }).last()).toBeEnabled()
}
async function requestStepMesh(page, accept = true, primary = null) {
  const handled = new Promise(resolve => page.once('dialog', async dialog => {
    expect(dialog.message()).toContain('bounded single-rank blockMesh')
    await (accept ? dialog.accept() : dialog.dismiss()); resolve()
  }))
  await (primary || page.getByTestId('sst-mesh-overview').getByRole('button', { name: 'Generate mesh', exact: true })).click()
  await handled
}
async function prepareStep(page) {
  await page.getByTestId('geometry-parameters-node').click()
  await (await stepFileChangesButton(page)).click()
  await page.getByRole('button', { name: 'Apply reviewed native files', exact: true }).click()
  await expect((await stepFileChangesButton(page))).toBeEnabled()
}
function finishMesh(scenario, status = 'done') {
  const job = Object.values(scenario.meshJobs).at(-1)
  Object.assign(job, { status, stage: 'finished', return_code: status === 'done' ? 0 : 1,
    error: status === 'done' ? null : 'Synthetic checkMesh failed', log_tail: status === 'done' ? 'Synthetic checkMesh: Mesh OK' : 'Synthetic failed mesh log' })
  if (status !== 'done') return
  scenario.state.revision = String(++scenario.meshRevision).padStart(64, '0')
  const geometry = scenario.state.workflow.geometry
  Object.assign(geometry, { mesh_path: `${scenario.state.case_path}/mesh.vtu`, nodes: 5382, tets: 2544,
    patches: stepExample.boundaries.map(row => row.name) })
  geometry.params.mesh_pending = false
  scenario.state.workflow.caseStatus = { has_mesh: true, mesh_cells: 2544, mesh_points: 5382,
    mesh_boundary_patches: geometry.patches.map(name => ({ name, mesh_patch_type: name.includes('Startup') ? 'symmetryPlane' : ['front', 'back'].includes(name) ? 'empty' : name.includes('Wall') ? 'wall' : 'patch' })) }
  scenario.state.case_status = structuredClone(scenario.state.workflow.caseStatus)
}

test('SST R2 fresh manual mesh entrance confirms one owned job, reconnects and explicitly regenerates changed geometry', async ({ page }) => {
  const scenario = meshFixture(); scenario.freshCreation = true
  await install(page, scenario)
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  await page.getByRole('button', { name: 'New case', exact: true }).click()
  await page.getByLabel('New Case name').fill('R2_step_SST_manual')
  await page.getByRole('button', { name: 'Create step example', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Case identity' })).toContainText('R2_step_SST_manual')
  await page.getByRole('button', { name: 'Project Schematic', exact: true }).click()
  page = await openProjectTab(page, 'SimpleFOAM Mesh')
  await openStepMesh(page)
  const panel = page.getByTestId('sst-mesh-overview'), generate = panel.getByRole('button', { name: 'Generate mesh', exact: true })
  const meshState = page.getByTestId('mesh-overview-state')
  const metric = label => panel.getByTestId('mesh-overview-summary').getByText(label, { exact: true }).locator('+ dd')
  await expect(meshState).toHaveText('Not generated')
  await expect(page.getByTestId('no-mesh-state')).toHaveCount(0)
  await expect(page.getByTestId('block-domain')).toHaveAttribute('data-cells','2544')
  await expect(page.getByTestId('block-domain').locator('polygon[data-patch]')).toHaveCount(24)
  const primary = page.getByTestId('block-mesh-step').getByRole('button')
  await expect(primary).toHaveText('Prepare mesh inputs')
  await expect(generate).toBeDisabled(); expect(meshWrites(scenario)).toHaveLength(0)
  await prepareStep(page); await openStepMesh(page); await expect(generate).toBeEnabled()
  await expect(primary).toHaveText('Generate Mesh')
  await requestStepMesh(page, false, primary); await expect(generate).toBeEnabled(); expect(meshWrites(scenario)).toHaveLength(0)
  await requestStepMesh(page); await expect(page.getByTestId('sst-mesh-task')).toContainText('Running')
  expect(meshWrites(scenario)).toHaveLength(1); await expect(generate).toBeDisabled()
  await resizeProperties(page, 410)
  await page.screenshot({ path: path.join(evidence, 'r2-mesh-running.png') })
  await visitWorkbench(page); await chooseCase(page, scenario.state.name); await openStepMesh(page)
  await expect(page.getByTestId('sst-mesh-task')).toContainText('mesh-job-1')
  expect(meshWrites(scenario)).toHaveLength(1)
  finishMesh(scenario)
  const proof = { status: 'current', check_mesh: { mesh_ok: true, cells: 2544, points: 5382 } }
  scenario.state.case_status.managed_mesh = scenario.state.workflow.caseStatus.managed_mesh = proof
  await panel.getByRole('button', { name: 'Refresh task status', exact: true }).click()
  await expect(metric('Cells')).toHaveText('2544')
  await expect(primary).toHaveText('Go to Solver')
  await expect(metric('Mesh points')).toHaveText('5382')
  await expect(page.getByTestId('sst-mesh-task')).toContainText('Mesh OK')
  await generate.click(); await expect(panel).toContainText('This mesh request completed')
  expect(meshWrites(scenario)).toHaveLength(1)
  await openStepBoundary(page, 'inlet')
  await page.getByLabel('Inlet Ux', { exact: true }).fill('40'); await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.poll(() => scenario.state.configuration.configuration.parameters.inlet_velocity.value).toBe(40)
  await openNumericsFile(page, 'controlDict')
  await page.getByLabel('Write fields every', { exact: true }).fill('25'); await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.poll(() => scenario.state.configuration.configuration.parameters.write_interval.value).toBe(25)
  // The fixture updates before the browser receives the save acknowledgement.
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toBeEnabled()
  await expect(page.locator('.save-status')).toHaveText('Settings saved · files pending')
  await expect(page.getByLabel('Write fields every', { exact: true })).toHaveValue('25')
  await openStepMesh(page); await expect(metric('Cells')).toHaveText('2544')
  await expect(meshState).toHaveText('Available'); await expect(generate).toBeDisabled()
  await page.getByTestId('geometry-parameters-node').click()
  await page.getByLabel('Step height (m)', { exact: true }).fill('0.02')
  await openStepMesh(page); await expect(generate).toBeDisabled(); await expect(panel).toContainText('unsaved')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.poll(() => scenario.state.configuration.configuration.backward_step.step_height_m).toBe(.02)
  await expect(meshState).toHaveText('Outdated')
  await expect(page.getByTestId('outdated-mesh-state')).toContainText('retained mesh is outdated')
  await prepareStep(page); await openStepMesh(page); await expect(generate).toBeEnabled()
  await expect(primary).toHaveText('Regenerate Mesh')
  await requestStepMesh(page, true, primary)
  await expect(page.getByTestId('sst-mesh-task')).toContainText('mesh-job-2')
  expect(meshWrites(scenario)).toHaveLength(2)
  expect(meshWrites(scenario)[1].body.request_id).not.toBe(meshWrites(scenario)[0].body.request_id)
  expect(meshWrites(scenario)[1].body.expected_revision).not.toBe(meshWrites(scenario)[0].body.expected_revision)
  await page.screenshot({ path: path.join(evidence, 'r2-mesh-regenerated.png') })
  expectCleanFixture(scenario)
})

test('SST R2 mesh hydration preserves drafts and blocks conflict, preflight failure and stale preview callbacks', async ({ page }) => {
  const scenario = meshFixture(); scenario.state.configuration.preparation.status = 'native_generated'
  const other = structuredClone(scenario.state); other.case_id = 'case-b'; other.case_path = '/tmp/ofw-isolated-save-test/Step_B'; other.name = 'Step_B'
  other.workflow.caseName = other.name; other.workflow.geometry.case_path = other.case_path; scenario.cases = [scenario.state, other]
  await install(page, scenario); await openStepMesh(page)
  const panel = page.getByTestId('sst-mesh-overview'), generate = panel.getByRole('button', { name: 'Generate mesh', exact: true })
  await expect(generate).toBeEnabled()
  scenario.meshPreflightFailure = true; await generate.click()
  await expect(panel).toContainText('Native preparation no longer current'); expect(meshWrites(scenario)).toHaveLength(0)
  scenario.meshPreflightFailure = false
  await page.getByTestId('geometry-parameters-node').click(); scenario.nativeConflict = true
  await (await stepFileChangesButton(page)).click()
  await openStepMesh(page); await expect(generate).toBeDisabled(); await expect(panel).toContainText('conflict')
  scenario.nativeConflict = false
  await page.getByTestId('geometry-parameters-node').click(); await page.getByLabel('Step height (m)', { exact: true }).fill('0.03')
  await openStepMesh(page); await expect(generate).toBeDisabled(); await expect(panel).toContainText('unsaved')
  await panel.getByRole('button', { name: 'Refresh task status', exact: true }).click()
  await page.getByTestId('geometry-parameters-node').click(); await expect(page.getByLabel('Step height (m)', { exact: true })).toHaveValue('0.03')
  await chooseCase(page, other.name); await openStepMesh(page)
  let release, entered = false
  scenario.meshPreviewGate = async () => { entered = true; await new Promise(resolve => { release = resolve }) }
  await generate.click(); await expect.poll(() => entered).toBe(true)
  await chooseCase(page, scenario.state.name)
  release(); scenario.meshPreviewGate = null
  await page.getByTestId('geometry-parameters-node').click(); await expect(page.getByLabel('Step height (m)', { exact: true })).toHaveValue('0.03')
  await expect((await stepFileChangesButton(page))).toBeDisabled()
  expect(meshWrites(scenario)).toHaveLength(0); expectCleanFixture(scenario)
})

test('SST R2 owned mesh lost response, failed job and obsolete A→B→A status never relaunch automatically', async ({ page }) => {
  const scenario = meshFixture(); scenario.state.configuration.preparation.status = 'native_generated'; scenario.meshLoseResponse = true
  const other = structuredClone(scenario.state); other.case_id = 'case-b'; other.case_path = '/tmp/ofw-isolated-save-test/Step_B'; other.name = 'Step_B'
  other.workflow.caseName = other.name; other.workflow.geometry.case_path = other.case_path; scenario.cases = [scenario.state, other]
  await install(page, scenario); await openStepMesh(page)
  const panel = page.getByTestId('sst-mesh-overview')
  await requestStepMesh(page)
  await expect(page.getByTestId('sst-mesh-task')).toContainText('mesh-job-1')
  expect(meshWrites(scenario)).toHaveLength(1)
  scenario.meshStatusFailure = true; await panel.getByRole('button', { name: 'Refresh task status', exact: true }).click()
  await expect(panel).toContainText('Task status unavailable'); expect(meshWrites(scenario)).toHaveLength(1)
  scenario.meshStatusFailure = false
  let release, entered = false
  scenario.meshJobGate = async () => { if (!entered) { entered = true; await new Promise(resolve => { release = resolve }) } }
  await panel.getByRole('button', { name: 'Refresh task status', exact: true }).click(); await expect.poll(() => entered).toBe(true)
  await chooseCase(page, other.name); await chooseCase(page, scenario.state.name)
  finishMesh(scenario, 'failed'); await openStepMesh(page)
  await expect(page.getByTestId('sst-mesh-task')).toContainText('Synthetic checkMesh failed')
  release(); scenario.meshJobGate = null
  await expect(page.getByTestId('sst-mesh-task')).toContainText('Failed')
  await visitWorkbench(page); await chooseCase(page, scenario.state.name); await openStepMesh(page)
  await expect(page.getByTestId('sst-mesh-task')).toContainText('Synthetic failed mesh log')
  expect(meshWrites(scenario)).toHaveLength(1)
  expectCleanFixture(scenario)
})

test('SST R2 configured boundary targets expose exact external suggestion and file inspection without role reassignment', async ({ page }) => {
  await installMeshAnnotationHost(page)
  const scenario = stepFixture(); await install(page, scenario)
  const target = page.getByTestId('configured-step-patch-node').filter({ has: page.getByText('lowerWallStartup', { exact: true }) })
  await target.focus(); await target.press('Shift+F10')
  await expect(page.getByTestId('settings-target-menu').getByRole('button', { name: 'Reference in Codex', exact: true })).toBeVisible()
  await page.getByTestId('settings-target-menu').getByRole('button', { name: 'AI suggestion', exact: true }).press('Enter')
  await expect(page.getByTestId('durable-reference-ready')).toBeVisible()
  expect(scenario.suggestions[0].target).toMatchObject({ kind: 'boundaries', id: 'lowerWallStartup' })
  expect(scenario.suggestions[0].apply_supported).toBe(false)
  expect(scenario.suggestions[0].settings).toEqual([])
  await page.getByRole('button', { name: 'Close suggestion reference' }).click()
  await target.dblclick()
  await expect.poll(() => scenario.calls.filter(row => row.pathname === '/api/solver/source/file/read').length).toBeGreaterThan(0)
  const row = await target.boundingBox()
  const sourceRead = scenario.calls.filter(row => row.pathname === '/api/solver/source/file/read').at(-1)
  expect(sourceRead.body).toMatchObject({ case_path: scenario.state.case_path, context: 'bc:lowerWallStartup', relative_path: '0/U' })
  await page.getByRole('button', { name: 'Close source editor', exact: true }).click()
  await target.focus(); await target.press('F2')
  await expect.poll(() => scenario.calls.filter(row => row.pathname === '/api/solver/source/file/read').length).toBeGreaterThan(1)
  expect(row.height).toBeLessThan(35)
  expect(await target.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true)
  expect(scenario.state.configuration.configuration.boundaries.find(row => row.name === 'lowerWallStartup').parameters.role.value).toBe('symmetry')
  expect(scenario.calls.filter(row => row.pathname === '/api/codex-bridge/execute')).toHaveLength(0)
  expectCleanFixture(scenario)
})

test('SST R2 uncertain cached request and newer draft during preflight block a second dispatch', async ({ page }) => {
  const scenario = meshFixture(); scenario.state.configuration.preparation.status = 'native_generated'
  scenario.meshRequests['uncertain-request'] = { status: 'unknown', case_id: 'case-a', request: { expected_revision: initialRevision, action: { kind: 'generate_blockmesh' } } }
  await install(page, scenario); await openStepMesh(page)
  await page.evaluate(() => sessionStorage.setItem('ofw-native-mesh:case-a', 'uncertain-request'))
  const panel = page.getByTestId('sst-mesh-overview')
  await panel.getByRole('button', { name: 'Generate mesh', exact: true }).click()
  await expect(panel).toContainText('Task result is uncertain')
  expect(meshWrites(scenario)).toHaveLength(0)
  expect(await page.evaluate(() => sessionStorage.getItem('ofw-native-mesh:case-a'))).toBe('uncertain-request')
  await page.evaluate(() => sessionStorage.removeItem('ofw-native-mesh:case-a'))
  let release, entered = false
  scenario.meshPreviewGate = async () => { entered = true; await new Promise(resolve => { release = resolve }) }
  const dialogs = []; page.on('dialog', async dialog => { dialogs.push(dialog.message()); await dialog.dismiss() })
  await panel.getByRole('button', { name: 'Generate mesh', exact: true }).click(); await expect.poll(() => entered).toBe(true)
  await page.getByTestId('geometry-parameters-node').click(); await page.getByLabel('Step height (m)', { exact: true }).fill('0.025')
  const finished = page.waitForResponse(response => response.url().endsWith('/api/codex-bridge/execute'))
  release(); await finished
  await openStepMesh(page); await expect(panel).toContainText('unsaved'); await expect(panel.getByRole('button', { name: 'Generate mesh', exact: true })).toBeDisabled()
  await page.getByTestId('geometry-parameters-node').click(); await expect(page.getByLabel('Step height (m)', { exact: true })).toHaveValue('0.025')
  expect(dialogs).toEqual([]); expect(meshWrites(scenario)).toHaveLength(0)
  expectCleanFixture(scenario)
})

test('SST R2 completed mesh revision readback retains a newer inlet draft', async ({ page }) => {
  const scenario = meshFixture(); scenario.state.configuration.preparation.status = 'native_generated'
  await install(page, scenario); await openStepMesh(page); await requestStepMesh(page)
  await expect(page.getByTestId('sst-mesh-task')).toContainText('Running')
  finishMesh(scenario)
  let release, entered = false
  scenario.meshJobGate = async () => { if (!entered) { entered = true; await new Promise(resolve => { release = resolve }) } }
  await page.getByTestId('sst-mesh-overview').getByRole('button', { name: 'Refresh task status', exact: true }).click()
  await expect.poll(() => entered).toBe(true)
  await openStepBoundary(page, 'inlet')
  await page.getByLabel('Inlet Ux', { exact: true }).fill('55')
  release(); scenario.meshJobGate = null
  await openStepMesh(page); await expect(page.getByTestId('sst-mesh-task')).toContainText('Done')
  await openStepBoundary(page, 'inlet')
  await expect(page.getByLabel('Inlet Ux', { exact: true })).toHaveValue('55')
  await expect(page.locator('.save-status')).toContainText('Unsaved')
  expect(scenario.state.configuration.configuration.parameters.inlet_velocity.value).toBe(44.2)
  expect(meshWrites(scenario)).toHaveLength(1); expectCleanFixture(scenario)
})


test('Properties mesh views stay distinct and preserve staged controls without dispatch', async ({ page }) => {
  const scenario = stepFixture()
  scenario.navigation = { registryVersion: 2, nodes: [{ id: 'mesh', children: [
    ['mesh_method', 'Mesh method', 'mesh-method'], ['mesh_controls', 'Mesh controls', 'mesh-controls'],
    ['mesh_quality', 'Mesh quality', 'mesh-quality'], ['mesh_validation', 'Mesh-related validation', 'mesh-validation'],
  ].map(([id, label, semanticKey]) => ({ id, label, semanticKey, status: 'missing', refs: [] })) }] }
  await install(page, scenario)
  const nav = page.getByRole('navigation', { name: 'Simulation tree' })
  const panel = page.getByTestId('mesh-properties')
  await nav.getByRole('button', { name: 'Mesh method', exact: true }).click()
  await expect(panel).toHaveAttribute('data-mesh-view', 'mesh_method')
  await expect(panel).toContainText('blockMesh')
  await expect(panel.getByRole('spinbutton')).toHaveCount(0)
  await nav.getByRole('button', { name: 'Mesh controls', exact: true }).click()
  await page.getByLabel('Downstream cells X', { exact: true }).fill('38')
  await nav.getByRole('button', { name: 'Mesh quality', exact: true }).click()
  await expect(panel).toHaveAttribute('data-mesh-view', 'mesh_quality')
  await expect(panel).toContainText('No checkMesh result')
  await expect(panel.getByRole('spinbutton')).toHaveCount(0)
  await expect(nav.locator('[aria-current="page"]')).toHaveCount(1)
  await nav.getByRole('button', { name: 'Mesh-related validation', exact: true }).click()
  await expect(panel).toHaveAttribute('data-mesh-view', 'mesh_validation')
  await nav.getByRole('button', { name: 'Mesh controls', exact: true }).click()
  await expect(page.getByLabel('Downstream cells X', { exact: true })).toHaveValue('38')
  expect(scenario.state.configuration.configuration.backward_step.cells[3]).toBe(42)
  expect(scenario.calls.filter(row => row.pathname.endsWith('/execute'))).toEqual([])
  await page.screenshot({ path: path.join(evidence, 'properties-step-mesh-controls.png') })
  expectCleanFixture(scenario)
})

test('Properties custom physics keeps server file bindings and native editing available', async ({ page }) => {
  const scenario = stepFixture(), model = 'custom.myClosure', file = 'constant/momentumTransport'
  scenario.state.workflow.physics = { enabledModels: [model] }
  scenario.state.workflow.resolvedPhysicsContext = { effectiveModels: [model] }
  scenario.navigation = { registryVersion: 2, nodes: [{ id: 'physics', children: [{
    id: 'physics-custom', relatedModelId: model, label: 'My custom closure', status: 'present',
    refs: [{ path: file, status: 'present', editable: true, role: 'momentum transport', source: 'native' }],
  }] }] }
  const reads = []
  await page.route('**/api/solver/source/catalog', route => route.fulfill({ json: { files: [{ relative_path: file, status: 'present', editable: true }] } }))
  await page.route('**/api/solver/source/file/read', route => {
    reads.push(route.request().postDataJSON())
    return route.fulfill({ json: { content: 'FoamFile { class dictionary; object momentumTransport; }\nsimulationType RAS;\nRAS { model myClosure; customCoeff 0.73; }\n',
      relative_path: file, path: scenario.state.case_path + '/' + file, editable: true, revision: 'd'.repeat(64), warnings: [] } })
  })
  await install(page, scenario)
  const physics = await expandGuidedAdvanced(page, 'Physics', 'Physics')
  const selection = page.getByTestId('guided-task-panel').getByText('Physics selection', { exact: true })
  await selection.click()
  await expect(page.getByTestId('guided-task-panel').locator('.guided-actions')).toBeHidden()
  await expect(page.getByTestId('guided-current')).toBeVisible()
  await selection.click()
  await expect(page.getByTestId('guided-task-panel').locator('.guided-actions')).toBeVisible()
  await physics.getByRole('button', { name: 'My custom closure', exact: true }).click()
  const panel = page.getByTestId('physics-properties')
  const definition = panel.locator('.property-group').first()
  await expect(definition.locator('summary')).toHaveCSS('background-color', 'rgb(234, 243, 255)')
  await definition.locator('summary').click()
  await expect(definition.locator('.property-group-body')).toBeHidden()
  await definition.locator('summary').click()
  await expect(panel).toContainText(model)
  await expect(panel).toContainText('no dedicated form yet')
  await expect(panel).toContainText(file)
  await panel.getByRole('button', { name: 'Open ' + file, exact: true }).click()
  await expect(page.getByTestId('workspace-settings').getByTestId('settings-source').locator('textarea[spellcheck="false"]')).toHaveValue(/customCoeff 0.73/)
  expect(reads[0]).toMatchObject({ case_path: scenario.state.case_path, relative_path: file })
  expect(scenario.calls.filter(row => row.pathname.endsWith('/execute'))).toEqual([])
  expect(scenario.state.revision).toBe(initialRevision)
  expectCleanFixture(scenario)
})


test('Properties browsing pending tutorial mesh never prompts or starts computation', async ({ page }) => {
  const scenario = fixture(), dialogs = []
  scenario.state.workflow.geometry.params = { source: 'openfoam_tutorial', mesh_pending: true }
  page.on('dialog', dialog => { dialogs.push(dialog.message()); void dialog.dismiss() })
  await install(page, scenario)
  await page.locator('button[title="Double-click to inspect meshing dictionaries and logs"]').click()
  await expect(page.getByTestId('properties-heading')).toContainText('Not generated')
  const overview = page.getByTestId('mesh-overview-summary')
  await expect(overview).toBeVisible()
  await expect(overview.locator('dt').filter({ hasText: /^(Cells|Mesh points)$/ })).toHaveCount(0)
  await expect(page.getByTestId('mesh-properties').locator('.property-group')).toHaveCount(0)
  const split = page.getByTestId('properties-splitter')
  await split.dblclick()
  const position = Number(await split.getAttribute('aria-valuenow'))
  await expect(split).toHaveAttribute('aria-orientation', 'vertical')
  await split.press('ArrowLeft')
  await expect(split).toHaveAttribute('aria-valuenow', String(position - 10))
  await split.press('Home')
  await expect(split).toHaveAttribute('aria-valuenow', String(position))
  await expect(page.getByRole('button', { name: 'Generate tutorial mesh', exact: true })).toBeVisible()
  expect(dialogs).toEqual([])
  expect(scenario.calls.filter(row => row.body?.build_mesh || row.pathname.endsWith('/execute'))).toEqual([])
  expect(scenario.state.revision).toBe(initialRevision)
  expectCleanFixture(scenario)
})


test('unprepared channel links planned sides, divisions, runtime and preparation without writing files', async ({page})=>{
  const scenario=flowFixture()
  const configuration=boxConfiguration({...starterBoxForm(),profile:flowPreset.key,length:.3,width:.04,height:.01,nx:24,ny:12,nz:2})
  scenario.state.configuration.configuration=configuration
  scenario.state.workflow.configurationDraft=configuration
  scenario.state.workflow.geometry={...scenario.state.workflow.geometry,mesh_kind:'blockMesh',mesh_path:'',
    params:{source:'blockmesh',mesh_pending:true,domain_bounds:{min:[0,0,0],max:[.3,.04,.01]}}}
  scenario.state.workflow.caseStatus=scenario.state.case_status={has_mesh:false,has_blockmesh:false,mesh_boundary_patches:[]}
  scenario.navigation={registryVersion:2,nodes:[{id:'mesh',children:[{id:'mesh_controls',label:'Mesh controls',semanticKey:'mesh-controls',refs:[]}]}]}
  const requirements={source:'template',profile:'pimpleFoam-v2206',application:'pimpleFoam',version:'v2206',issue:''}
  scenario.projectRuntime={target:{host:'test-host',compute_host:'test-host',files_path:scenario.state.case_path,
    compute_mode:'workbench',files_mode:'workbench'},setup:{status:'unbound'},requirements}
  scenario.preparationAssessment={can_generate:false,environment:{status:'unbound',requirements},
    findings:[{field:'solver_profile',code:'installation_unavailable'}]}
  await install(page,scenario)
  const domain=page.getByTestId('block-domain')
  const step=page.getByTestId('block-mesh-step')
  await expect(domain).toHaveAttribute('data-cells','576')
  await expect(domain).toContainText('300 × 40 × 10 mm')
  await expect(step).toContainText('Configure environment')
  await expect(page.getByTestId('no-mesh-state')).toHaveCount(0)
  await domain.locator('select').selectOption('boundary_xmin')
  await expect(page.getByTestId('properties-heading')).toContainText('boundary_xmin')
  await page.getByTestId('mesh-registry-node-mesh_controls').click()
  await page.getByRole('button',{name:'Finest',exact:true}).click()
  await expect(domain).toHaveAttribute('data-cells','1944')
  await expect(domain).toContainText('Draft')
  await step.getByRole('button',{name:'Configure environment'}).click()
  const drawer=page.getByTestId('deployment-drawer')
  await expect(drawer.getByTestId('environment-target')).toContainText('pimpleFoam · v2206')
  await drawer.getByRole('button',{name:'Browse only'}).click()
  await expect(drawer).toBeHidden()
  await expect(domain).toHaveAttribute('data-cells','1944')
  await expect(domain).toContainText('Draft')
  await page.getByTestId('reset-block-counts').click()
  await expect(domain).toHaveAttribute('data-cells','576')
  await expect(step).toContainText('Configure environment')
  await page.getByText('blockMeshDict · Pending',{exact:true}).first().click()
  await expect(page.getByTestId('native-preparation')).toHaveAttribute('open','')
  await expect(page.getByTestId('native-preparation')).toContainText('installation_unavailable')
  const engineering=page.getByRole('dialog',{name:'Engineering configuration'})
  await expect(engineering.getByRole('button',{name:'Save and update files'})).toHaveCount(0)
  await engineering.getByRole('button',{name:'Configure environment'}).click()
  await expect(drawer).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(drawer).toBeHidden()
  await expect(engineering).toBeVisible()
  await expect(page.getByTestId('native-preparation')).toHaveAttribute('open','')
  expect(scenario.calls.filter(row=>/blockmesh\/(generate|mesh-preview|validate)|codex-bridge\/execute/.test(row.pathname))).toEqual([])
  expectCleanFixture(scenario)
})

test('managed box Properties edits canonical time mesh and initial drafts through one Save', async ({ page }) => {
  const scenario = inletFixture()
  scenario.navigation = { registryVersion: 2, nodes: [{ id: 'mesh', children: [{ id: 'mesh_controls', label: 'Mesh controls', semanticKey: 'mesh-controls', refs: [] }] }] }
  await install(page, scenario)
  const controls=await openRunControls(page)
  await controls.getByLabel('endTime',{exact:true}).fill('0.05')
  await openNumericsFile(page, 'controlDict')
  const panel = page.getByTestId('managed-box-properties')
  await expect(panel.getByLabel('endTime', { exact: true })).toHaveValue('0.05')
  await panel.getByLabel('endTime', { exact: true }).fill('0.06')
  await expect(panel.locator('.property-row').filter({ has: page.getByLabel('endTime', { exact: true }) })).toHaveAttribute('data-property-state', 'modified')
  await panel.getByLabel('deltaT', { exact: true }).fill('0.002')
  await page.getByRole('navigation', { name: 'Simulation tree' }).getByRole('button', { name: 'Mesh controls', exact: true }).click()
  const resolution=panel.getByRole('group',{name:'Mesh resolution',exact:true})
  const baseX=Number(await panel.getByLabel('Cells X',{exact:true}).inputValue())
  await resolution.getByRole('button',{name:'Coarse',exact:true}).click()
  await expect(panel.getByLabel('Cells X',{exact:true})).toHaveValue(String(Math.round(baseX*.75)))
  await resolution.getByRole('button',{name:'Base',exact:true}).click()
  await expect(panel.getByLabel('Cells X',{exact:true})).toHaveValue(String(baseX))
  await panel.getByLabel('Cells X', { exact: true }).fill('26')
  await openInitialAdvanced(page)
  await panel.getByLabel('Initial pressure', { exact: true }).fill('0.3')
  await expect(panel).toContainText('m²/s²')
  await openNumericsFile(page, 'controlDict')
  await expect(panel.getByLabel('endTime', { exact: true })).toHaveValue('0.06')
  await expect(panel.getByLabel('deltaT', { exact: true })).toHaveValue('0.002')
  expect(scenario.state.configuration.configuration.parameters.delta_t.value).toBe(0.001)
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.poll(() => scenario.state.configuration.configuration.parameters.delta_t.value).toBe(0.002)
  expect(scenario.state.configuration.configuration.parameters.mesh_cells.value).toEqual([26, 12, 2])
  expect(scenario.state.configuration.configuration.parameters.initial_pressure.value).toBe(0.3)
  expect(scenario.calls.filter(row => row.pathname === '/api/solver/source/properties')).toEqual([])
  expectCleanFixture(scenario)
})


test('unmeshed thermal box exposes configured boundaries and physics with canonical temperature editing', async ({ page }) => {
  const scenario = flowFixture(), form = { ...starterBoxForm(), profile: 'buoyantPimpleFoam-v2206',
    fluid: 'air', initialPressure: 101325, outletPressure: 101325 }
  for (const [side, row] of Object.entries(form.boundaries)) { row.role = 'wall'; row.thermalCondition = side === 'zmin' ? 'fixed_temperature' : 'adiabatic' }
  const configuration = boxConfiguration(form)
  scenario.state.configuration.configuration = configuration
  scenario.state.workflow.configurationDraft = configuration
  scenario.state.workflow.solverConfig = { application: 'buoyantPimpleFoam', profile: 'buoyantPimpleFoam-v2206', openfoam_version: 'v2206' }
  scenario.state.case_status = { has_mesh: false }
  scenario.state.workflow.geometry = { ...scenario.state.workflow.geometry, mesh_kind: 'blockMesh', params: { source: 'blockmesh', mesh_pending: true } }
  await install(page, scenario)
  await expect(page.getByTestId('configured-box-patch-node')).toHaveCount(6)
  const physics = await expandGuidedAdvanced(page, 'Physics', 'Physics')
  const phase = physics.getByRole('button', { name: 'heRhoThermo energy/phase model', exact: true })
  await phase.click()
  await expect(page.getByTestId('physics-properties')).toContainText('Not checked')
  await expect(page.locator('.save-status')).not.toContainText('Unsaved')
  const bottom = page.getByTestId('configured-box-patch-node').filter({ hasText: 'boundary_zmin' })
  await bottom.click()
  const boundary = page.getByTestId('managed-boundary-properties')
  await expect(boundary.getByLabel('Wall temperature', { exact: true })).toHaveValue('323')
  await boundary.getByLabel('Wall temperature', { exact: true }).fill('325')
  await page.getByTestId('configured-box-patch-node').filter({ hasText: 'boundary_zmax' }).click()
  await expect(boundary.getByLabel('Wall temperature', { exact: true })).toHaveCount(0)
  await bottom.click()
  await expect(boundary.getByLabel('Wall temperature', { exact: true })).toHaveValue('325')
  await openInitialAdvanced(page)
  const inputs = page.getByTestId('managed-box-properties')
  await expect(inputs.getByLabel('Initial pressure', { exact: true })).toHaveValue('101325')
  await expect(inputs).toContainText('Pa')
  await inputs.getByLabel('Initial temperature', { exact: true }).fill('295')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.poll(() => scenario.state.configuration.configuration.parameters.initial_temperature.value).toBe(295)
  expect(scenario.state.configuration.configuration.boundaries.find(row => row.target === 'zmin').parameters.temperature.value).toBe(325)
  expect(scenario.calls.some(row => ['generate_blockmesh', 'run_solver'].includes(row.body?.action?.kind))).toBe(false)
  expectCleanFixture(scenario)
})


test('narrow Properties keeps scalar input values readable after sidebar resizing', async ({ page }) => {
  const scenario = stepFixture()
  await page.setViewportSize({ width: 1280, height: 900 })
  await install(page, scenario)
  await openStepBoundary(page, 'inlet')
  const divider = await page.getByTestId('simulation-tree-splitter').boundingBox()
  await page.mouse.move(divider.x + divider.width / 2, divider.y + divider.height / 2)
  await page.mouse.down()
  await page.mouse.move(180, divider.y + divider.height / 2, { steps: 8 })
  await page.mouse.up()
  const input = page.getByLabel('Inlet Ux', { exact: true })
  await expect(input).toHaveValue('44.2')
  expect((await input.boundingBox()).width).toBeGreaterThanOrEqual(70)
  const panel = page.getByRole('region', { name: 'Properties', exact: true })
  expect(await panel.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
  await page.screenshot({ path: path.join(evidence, 'properties-narrow-sidebar.png') })
  expectCleanFixture(scenario)
})

for (const dimensions of [2, 3]) test(`blockMesh-only ${dimensions}D Case opens Mesh and dictionary without a Geometry proxy or implicit generation`, async ({ page }) => {
  const scenario = fixture()
  scenario.state.case_status = { has_mesh: false, has_results: false }
  scenario.state.workflow.caseStatus = scenario.state.case_status
  scenario.state.workflow.geometry = { ...scenario.state.workflow.geometry, mesh_kind: 'blockMesh',
    params: { source: 'openfoam-blockmesh', dimensionality: { dimensionality: dimensions }, modules: [] } }
  const reads = []
  await page.route('**/api/solver/source/catalog', route => route.fulfill({ json: { files: [
    { relative_path: 'system/blockMeshDict', status: 'present', editable: true },
  ] } }))
  await page.route('**/api/solver/source/file/read', route => {
    reads.push(route.request().postDataJSON())
    return route.fulfill({ json: { content: 'FoamFile { class dictionary; object blockMeshDict; }\nblocks ();\n',
      path: scenario.state.case_path + '/system/blockMeshDict', relative_path: 'system/blockMeshDict', editable: true, revision: initialRevision, warnings: [] } })
  })
  await install(page, scenario)
  const viewport = page.getByRole('region', { name: 'Viewport', exact: true })
  await expect(viewport.getByRole('button', { name: 'mesh', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await expect(viewport.getByRole('button', { name: 'geometry', exact: true })).toHaveCount(0)
  await expect(viewport.getByTestId('no-mesh-state')).toBeVisible()
  await viewport.getByRole('button', { name: 'blockMeshDict', exact: true }).click()
  await expect(page.getByTestId('workspace-settings').getByTestId('settings-source').locator('textarea[spellcheck="false"]')).toHaveValue(/object blockMeshDict/)
  expect(reads[0]).toMatchObject({ case_path: scenario.state.case_path, context: 'geometry', relative_path: 'system/blockMeshDict' })
  expect(scenario.calls.filter(row => /geometry\/mesh-data|blockmesh\/(generate|mesh-preview|validate)|codex-bridge\/execute/.test(row.pathname))).toEqual([])
  expect(scenario.state.revision).toBe(initialRevision)
  expectCleanFixture(scenario)
})


test('resource CPU persists through Save and reload; unsaved CPU explicitly recovers after refresh', async ({ page }) => {
  const scenario = fixture()
  scenario.state.workflow.geometry.params.studio_revision = 'r000001'
  await install(page, scenario); await loadNamedCase(page)
  if (await page.getByTestId('run-execution-section').getAttribute('aria-expanded') !== 'true') await page.getByTestId('run-execution-section').click()
  await page.getByTestId('run-execution-node').click()
  await page.getByTestId('run-execution-panel').getByRole('tab',{name:'Resources',exact:true}).click()
  await page.getByTestId('run-cpu-processes').fill('2')
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.poll(() => scenario.state.configuration.configuration.run_execution?.cpu_processes).toBe(2)
  await expect(page.locator('.save-status')).toHaveText('Saved')
  await expect.poll(async () => (await storedWorkflow(page)).length).toBe(0)
  await visitWorkbench(page); await loadNamedCase(page)
  if (await page.getByTestId('run-execution-section').getAttribute('aria-expanded') !== 'true') await page.getByTestId('run-execution-section').click()
  await page.getByTestId('run-execution-node').click()
  await page.getByTestId('run-execution-panel').getByRole('tab',{name:'Resources',exact:true}).click()
  await expect(page.getByTestId('run-cpu-processes')).toHaveValue('2')
  await page.getByTestId('run-cpu-processes').fill('3')
  const before = (await storedWorkflow(page))[0].text
  const publisher = await page.context().newPage()
  await publisher.goto(url)
  scenario.geometryActive = 'r000002'
  scenario.state.workflow.geometry.params.studio_revision = 'r000002'
  await publisher.evaluate(() => {
    const channel = new BroadcastChannel('ofw:geometry-revisions:v1')
    channel.postMessage({ type: 'geometry-adopted', case_path: '/tmp/ofw-isolated-save-test/Case_A', revision: 'r000002' }); channel.close()
  })
  await expect(page.getByTestId('geometry-revision-review')).toBeVisible()
  const loadCount = scenario.calls.filter(call => call.pathname === '/api/case/load').length
  page.once('dialog', dialog => dialog.dismiss())
  await page.getByRole('button', { name: 'Reload saved Case…', exact: true }).click()
  await expect(page.getByTestId('run-cpu-processes')).toHaveValue('3')
  expect(scenario.calls.filter(call => call.pathname === '/api/case/load')).toHaveLength(loadCount)
  expect((await storedWorkflow(page))[0].text).toBe(before)
  await publisher.close()
  await visitWorkbench(page); await loadNamedCase(page)
  const dialog = await recoveryDialog(page)
  await expect(dialog.getByRole('table', { name: 'Draft changes' })).toContainText('CPU processes')
  await expect(dialog.getByRole('table')).toContainText('3')
  await dialog.getByRole('button', { name: 'Restore draft', exact: true }).click()
  await dialog.getByRole('button', { name: 'Close', exact: true }).click()
  if (await page.getByTestId('run-execution-section').getAttribute('aria-expanded') !== 'true') await page.getByTestId('run-execution-section').click()
  await page.getByTestId('run-execution-node').click()
  await page.getByTestId('run-execution-panel').getByRole('tab',{name:'Resources',exact:true}).click()
  await expect(page.getByTestId('run-cpu-processes')).toHaveValue('3')
  const writes = scenario.calls.filter(call => call.pathname === '/api/codex-bridge/execute' && !call.body.preview)
  expect(writes).toHaveLength(1)
  expect(JSON.parse(before).changes[0].value.cpu_processes).toBe(3)
  expectCleanFixture(scenario)
})


test('physical decision ranks multiple profiles, explains mismatches and cancels without changing the Case', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 })
  const scenario = fixture()
  await install(page, scenario)
  const initial = JSON.stringify(scenario.state)
  await page.getByTestId('workspace-solver').click()
  await expect(page.getByTestId('solver-profile-trigger')).toHaveCount(0)
  await page.getByRole('button', { name: 'Open Project', exact: true }).click()
  await page.getByTestId('solver-profile-trigger').click()
  const dialog = page.getByRole('dialog', { name: 'Solver physical decision', exact: true })
  const candidates = dialog.getByTestId('solver-candidate')
  await expect(dialog.getByTestId('apply-solver-context')).toBeInViewport({ ratio: .999 })
  await expect(candidates).toHaveCount(7)
  await dialog.getByTestId('solver-decision-flow').getByRole('button', { name: /^Steady/ }).click()
  await expect(candidates.first()).toHaveAttribute('data-candidate', 'profile:simpleFoam-v2206')
  await dialog.getByTestId('solver-decision-flow').getByRole('button', { name: /^Transient/ }).click()
  await expect(candidates.first()).toHaveAttribute('data-candidate', 'profile:pimpleFoam-v2206')
  await dialog.getByTestId('solver-decision-phase').getByRole('button', { name: /^Multiphase/ }).click()
  await expect(candidates.first()).toHaveAttribute('data-candidate', 'application:interFoam')
  await expect(candidates.first()).toContainText('no registered profile')
  const alternate = dialog.getByRole('button', { name: 'Select pimpleFoam pimpleFoam-v2206', exact: true })
  await alternate.click()
  await expect(alternate).toHaveAttribute('aria-pressed', 'true')
  await expect(alternate).toContainText('Phase: single')
  await expect(dialog).toContainText('Review before native preparation')
  await page.screenshot({ path: path.join(evidence, 'ranked-solver-candidates.png') })
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  expect(JSON.stringify(scenario.state)).toBe(initial)
  expect(scenario.calls.filter(call => call.pathname.endsWith('/execute'))).toEqual([])
  expectCleanFixture(scenario)
})

test('physical decision requires exact external review and human receipt before Current selections', async ({ page }) => {
  const scenario=fixture();await install(page,scenario)
  const initial=JSON.stringify(scenario.state)
  await page.getByTestId('workspace-solver').click()
  await expect(page.getByTestId('solver-profile-trigger')).toHaveCount(0)
  await page.getByRole('button', { name: 'Open Project', exact: true }).click()
  await page.getByTestId('solver-profile-trigger').click()
  const dialog=page.getByRole('dialog',{name:'Solver physical decision',exact:true})
  await expect(dialog.getByRole('heading',{name:'Proposed selections',exact:true})).toBeVisible()
  await dialog.getByTestId('request-solver-review').click()
  await expect.poll(()=>scenario.suggestions?.length).toBe(1)
  const row=scenario.suggestions[0]
  expect(row.target.id).toBe('solver_physics')
  expect(row.target_context.details.decision.candidate.application).toBeTruthy()
  const panel=dialog.getByRole('region',{name:'Codex physical review'})
  await expect(panel).toContainText(row.reference)
  row.status='proposed';row.solver_review.review_digest='e'.repeat(64)
  row.solver_review.review={verdict:'ready_for_context',rationale:'Review from external chat; native checks remain separate.',checks:['Exact physics choices checked.'],limitations:['Runtime qualification is separate.']}
  await panel.getByRole('button',{name:'Refresh review',exact:true}).click()
  await expect(panel).toContainText('Awaiting your confirmation in Codex')
  await expect(dialog.getByRole('heading',{name:'Current selections',exact:true})).toHaveCount(0)
  row.status='review_accepted';row.solver_review.acceptance={decision_hash:'d'.repeat(64),review_digest:'e'.repeat(64)}
  await panel.getByRole('button',{name:'Refresh review',exact:true}).click()
  await expect(dialog.getByRole('heading',{name:'Current selections',exact:true})).toBeVisible()
  await expect(dialog.getByRole('button',{name:'Apply reviewed context',exact:true})).toBeEnabled()
  row.solver_review.basis_stale=true
  await panel.getByRole('button',{name:'Refresh review',exact:true}).click()
  await expect(dialog.getByRole('heading',{name:'Current selections',exact:true})).toHaveCount(0)
  row.solver_review.basis_stale=false
  await panel.getByRole('button',{name:'Refresh review',exact:true}).click()
  await expect(dialog.getByRole('heading',{name:'Current selections',exact:true})).toBeVisible()
  await dialog.getByTestId('solver-decision-flow').locator('button[aria-pressed="false"]').click()
  await expect(dialog.getByRole('heading',{name:'Current selections',exact:true})).toHaveCount(0)
  await expect(panel).toContainText('Choices or saved inputs changed')
  expect(JSON.stringify(scenario.state)).toBe(initial)
  expect(scenario.calls.filter(call=>call.pathname.endsWith('/execute'))).toHaveLength(0)
  await page.screenshot({path:path.join(evidence,'physical-review-receipt-stale.png')})
  expectCleanFixture(scenario)
})

test('Simulation Plan boundary markers save independently and retain explicit directions',async({page})=>{
  const scenario=fixture(),physics=JSON.stringify(scenario.state);await install(page,scenario)
  await page.getByRole('button',{name:'Project Schematic',exact:true}).click()
  await page.getByRole('button',{name:'Edit Simulation Plan',exact:true}).click()
  const editor=page.getByRole('dialog',{name:'Edit Simulation Plan',exact:true})
  await editor.getByRole('button',{name:'Add boundary marker',exact:true}).click()
  await editor.getByLabel('Marker 1 label',{exact:true}).fill('Supply port')
  await editor.getByLabel('Marker 1 target body ID',{exact:true}).fill('cooling_unit')
  await editor.getByLabel('Marker 1 native patch',{exact:true}).fill('supply')
  await editor.getByLabel('Declare flow direction',{exact:true}).check()
  await editor.getByLabel('Marker 1 direction X',{exact:true}).fill('1')
  await editor.getByLabel('Marker 1 condition',{exact:true}).fill('291.15 K, 2 m/s — intent')
  await editor.getByRole('button',{name:'Save plan',exact:true}).click()
  await expect.poll(()=>scenario.planSaves).toBe(1)
  expect(scenario.plans[casePath].document.schematic.markers[0]).toMatchObject({label:'Supply port',direction:[1,0,0],position_m:null,target_body:'cooling_unit'})
  expect(JSON.stringify(scenario.state)).toBe(physics)
  expect(scenario.calls.filter(call=>call.pathname.endsWith('/execute'))).toHaveLength(0)
  expectCleanFixture(scenario)
})

test('project diagram deliverables generate and record named review without scientific writes',async({page})=>{
  const scenario=fixture();await install(page,scenario);const initial=JSON.stringify(scenario.state)
  await page.getByRole('button',{name:'Project Schematic',exact:true}).click()
  await page.getByRole('button',{name:'Edit Simulation Plan',exact:true}).click()
  const editor=page.getByRole('dialog',{name:'Edit Simulation Plan',exact:true}),panel=editor.getByTestId('project-diagrams')
  await expect(panel).toContainText('Engineering plan');await expect(panel).toContainText('Spatial overview')
  await expect(panel.getByText('Not generated',{exact:true})).toHaveCount(2)
  await panel.getByRole('button',{name:'Generate envelope draft',exact:true}).click()
  await expect(panel.getByText('Review needed',{exact:true})).toHaveCount(2)
  await expect(panel.getByRole('link',{name:'Editable draw.io source'})).toBeVisible()
  await panel.getByText('Record document review',{exact:true}).click()
  await panel.getByPlaceholder('Name of the person who reviewed both figures').fill('Human document reviewer')
  await panel.getByRole('button',{name:'Mark diagrams reviewed',exact:true}).click()
  await expect(panel.getByText('Reviewed',{exact:true})).toHaveCount(2)
  expect(scenario.diagramWrites.map(row=>row.command.mode)).toEqual(['generate','review'])
  expect(JSON.stringify(scenario.state)).toBe(initial)
  expect(scenario.calls.filter(call=>call.pathname.endsWith('/execute'))).toHaveLength(0)
  await editor.getByRole('button',{name:'Add boundary marker',exact:true}).click()
  await editor.getByLabel('Marker 1 label',{exact:true}).fill('Reviewed supply changed')
  await editor.getByRole('button',{name:'Save plan',exact:true}).click()
  await expect.poll(()=>scenario.planSaves).toBe(1)
  await expect(panel).toContainText('Update needed')
  await expect(panel.getByText('Reviewed',{exact:true})).toHaveCount(1)
  expectCleanFixture(scenario)
})

test('Generate in Codex prepares exact diagram reference without marking review or changing inputs',async({page})=>{
  await installMeshAnnotationHost(page)
  const scenario=fixture();await install(page,scenario);const initial=JSON.stringify(scenario.state)
  await page.getByRole('button',{name:'Project Schematic',exact:true}).click()
  await page.getByRole('button',{name:'Edit Simulation Plan',exact:true}).click()
  const panel=page.getByRole('dialog',{name:'Edit Simulation Plan',exact:true}).getByTestId('project-diagrams')
  await panel.getByRole('button',{name:'Generate in Codex',exact:true}).click()
  await expect(panel).toContainText('Browser annotation opened; submit it in Codex.')
  expect(scenario.suggestions).toHaveLength(1)
  expect(scenario.suggestions[0].target.id).toBe('project_diagrams')
  const captured=await page.evaluate(()=>window.__meshAnnotations)
  expect(captured[0].options.initialComment.length).toBeLessThanOrEqual(240)
  expect(captured[0].options.initialComment).toContain('Do not mark human-reviewed')
  await panel.getByRole('button',{name:'Copy diagram reference',exact:true}).click()
  await expect(panel).toContainText('Reference copied; paste it into Codex.')
  expect(scenario.diagramWrites || []).toHaveLength(0)
  expect(JSON.stringify(scenario.state)).toBe(initial)
  expectCleanFixture(scenario)
})

test('legacy Case layout fits the visible workflow without discarding saved card positions', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 })
  const scenario = fixture()
  await install(page, scenario)
  await page.evaluate(casePath => localStorage.setItem('ofw:schematic:v2:' + encodeURIComponent(casePath), JSON.stringify({
    positions: { geometry: [16, 3], 'foam-generic': [50, 61], report: [84, 3] },
    connections: ['simplefoam', 'firefoam', 'foam-generic'].flatMap(id => ['geometry', 'parameters'].map(source => ({ source: source + '-out', target: id + '-' + source + '-in' })))
      .concat({ source: 'foam-generic-results-out', target: 'report-results-in' }), zoom: 1,
  })), casePath)
  await page.getByRole('button', { name: 'Project Schematic', exact: true }).click()
  await expect(page.locator('.system-card')).toHaveCount(4)
  for (const id of ['geometry', 'foam-generic', 'report']) await expect(page.locator(`[data-system="${id}"]`)).toBeInViewport({ ratio: .999 })
  await expect(page.locator('[data-system="foam-generic"]')).toHaveAttribute('style', /top: 61%/)
  await expect(page.locator('.connection-path')).toHaveCount(3)
  const restored = await page.evaluate(casePath => JSON.parse(localStorage.getItem('ofw:schematic:v2:' + encodeURIComponent(casePath))), casePath)
  expect(restored.positions['foam-generic']).toEqual([50, 61])
  expect(scenario.calls.filter(call => call.pathname.endsWith('/execute'))).toEqual([])
  expectCleanFixture(scenario)
})


test('managed mesh queue cancellation and unknown-held state retain one request and expose resource receipts', async ({ page }) => {
  const scenario=meshFixture(); scenario.state.configuration.preparation.status='native_generated'
  scenario.managedMesh=true; scenario.meshPhase='queued'
  await install(page,scenario); await openStepMesh(page); await requestStepMesh(page)
  const panel=page.getByTestId('sst-mesh-overview'), task=page.getByTestId('sst-mesh-task')
  await expect(task).toContainText('Queued'); await expect(task).toContainText('2560 MiB')
  await expect(panel.getByRole('button',{name:'Generate mesh',exact:true})).toBeDisabled()
  await panel.getByRole('button',{name:'Cancel mesh task',exact:true}).click()
  await expect(task).toContainText('Terminating'); expect(scenario.meshCancels).toEqual(['mesh-job-1'])
  const job=scenario.meshJobs['mesh-job-1']; Object.assign(job,{status:'observation_unknown',blocking:true,error:'Synthetic outside owner unavailable'})
  await panel.getByRole('button',{name:'Refresh task status',exact:true}).click()
  await expect(task).toContainText('Synthetic outside owner unavailable')
  await expect(panel.getByRole('button',{name:'Generate mesh',exact:true})).toBeDisabled()
  expect(meshWrites(scenario)).toHaveLength(1)
  Object.assign(job,{status:'cancelled',blocking:false,return_code:-9,error:null})
  job.execution.terminal_receipt={actual_worker_exit_code:-9,kind:'synthetic_complete_unit_fixture'}
  await panel.getByRole('button',{name:'Refresh task status',exact:true}).click()
  await expect(task).toContainText('Cancelled'); await expect(task).toContainText('Exit code: -9')
  await expect(panel.getByRole('button',{name:'Cancel mesh task',exact:true})).toHaveCount(0)
  expect(meshWrites(scenario)).toHaveLength(1); expectCleanFixture(scenario)
})

test('managed mesh distinguishes a missing execution profile from a task status failure', async ({ page }) => {
  const scenario = meshFixture()
  scenario.state.configuration.preparation.status = 'native_generated'
  scenario.meshAdmission = { state: 'unsupported', can_queue: false, reason: 'reviewed_host_policy_missing' }
  await install(page, scenario)
  await openStepMesh(page)
  const panel = page.getByTestId('sst-mesh-overview')
  await panel.getByRole('button', { name: 'Generate mesh', exact: true }).click()
  await expect(panel.getByText(/A reviewed host execution profile is required/)).toHaveCount(1)
  await expect(panel).not.toContainText('Task status unavailable')
  await expect(panel).not.toContainText('reviewed_host_policy_missing')
  expect(meshWrites(scenario)).toHaveLength(0)
  expectCleanFixture(scenario)
})

test('managed mesh missing host profile is explicit and a valid reviewed preview can subsequently queue', async ({ page }) => {
  const scenario=meshFixture(); scenario.state.configuration.preparation.status='native_generated'
  scenario.meshAdmission={state:'unsupported',can_queue:false,reason:'Synthetic reviewed mesh host binding missing'}
  await install(page,scenario); await openStepMesh(page)
  const panel=page.getByTestId('sst-mesh-overview')
  await panel.getByRole('button',{name:'Generate mesh',exact:true}).click()
  await expect(panel).toContainText('Synthetic reviewed mesh host binding missing'); expect(meshWrites(scenario)).toHaveLength(0)
  scenario.meshAdmission={state:'available',can_queue:true}; scenario.managedMesh=true; scenario.meshPhase='queued'
  await requestStepMesh(page); await expect(page.getByTestId('sst-mesh-task')).toContainText('Queued')
  expect(meshWrites(scenario)).toHaveLength(1); expectCleanFixture(scenario)
})



test('Results keeps definitions direct and opens technical Properties without changing drafts',async({page})=>{
  const scenario=nativeResultsFixture();await install(page,scenario)
  const pane=await resultNode(page,'Sampling Locations')
  await expect(pane.getByRole('tab')).toHaveCount(0)
  await expect(pane.getByText('Native result data',{exact:true})).not.toBeVisible()
  await pane.getByTestId('guided-advanced').getByText('Advanced settings', { exact: true }).click()
  await pane.getByRole('button',{name:'Add section',exact:true}).click()
  await pane.getByRole('textbox',{name:'Object name',exact:true}).fill('Preserved sampling section')
  const before=scenario.postWrites?.length || 0
  await page.locator('[data-tree-section="results"]').getByRole('button',{name:'Sampling Locations',exact:true}).click({button:'right'})
  await page.getByTestId('settings-target-menu').getByRole('menuitem',{name:'Properties',exact:true}).click()
  const details=page.getByTestId('workspace-settings').getByRole('region',{name:'Sampling Locations · Properties',exact:true})
  await expect(details).toBeVisible();await expect(details).toContainText('Native result data')
  await expect(details.locator('[data-result-section="locations"]')).toContainText('Preserved sampling section')
  await details.getByRole('tab',{name:'Sources',exact:true}).click()
  await expect(details).toContainText('Observed source files')
  await details.press('Escape');await expect(details).not.toBeVisible()
  await expect(pane.getByRole('textbox',{name:'Object name',exact:true})).toHaveValue('Preserved sampling section')
  expect(scenario.postWrites?.length || 0).toBe(before)
  const quantities=await resultNode(page,'Engineering Quantities')
  await expect(quantities.getByRole('button',{name:'Add section',exact:true})).toHaveCount(0)
  await expect(quantities.getByRole('tab')).toHaveCount(0)
  expect(scenario.calls.filter(c=>/execute|convert|prepare|generate|start/.test(c.pathname) && c.method!=='GET')).toEqual([])
  expectCleanFixture(scenario)
})

function samplingChannel(){
  const scenario=flowFixture()
  const configuration=boxConfiguration({...starterBoxForm(),profile:flowPreset.key,length:.3,width:.04,height:.01,nx:24,ny:12,nz:2})
  scenario.state.configuration.configuration=configuration
  scenario.state.workflow.configurationDraft=configuration
  scenario.state.workflow.geometry={...scenario.state.workflow.geometry,mesh_kind:'blockMesh',mesh_path:'',
    params:{source:'blockmesh',mesh_pending:true,domain_bounds:{min:[0,0,0],max:[.3,.04,.01]}}}
  return scenario
}

async function markSampling(page,from,to=from){
  const capture=page.getByTestId('sampling-capture')
  await expect(capture).toBeVisible()
  const bounds=await capture.boundingBox()
  const move=([x,y])=>page.mouse.move(bounds.x+x*bounds.width,bounds.y+y*bounds.height)
  await move(from)
  await page.mouse.down()
  await move(to)
  await page.mouse.up()
}

test('Sampling picker preserves a rotated stretched channel draft through cancel, offline picking and revision checks',async({page})=>{
  const scenario=samplingChannel()
  await installMeshAnnotationHost(page,'missing')
  await install(page,scenario)
  const domain=page.getByTestId('block-domain')
  const view=domain.locator('.view > svg')
  await domain.getByRole('button',{name:'Z 1×'}).click()
  const bounds=await view.boundingBox()
  await page.mouse.move(bounds.x+50,bounds.y+50)
  await page.mouse.down()
  await page.mouse.move(bounds.x+120,bounds.y+100,{steps:5})
  await page.mouse.up()
  await page.mouse.wheel(0,-150)
  const pane=await resultNode(page,'Sampling Locations')
  const picker=page.getByTestId('sampling-picker')
  const overlay=domain.locator('[data-sampling-reference]')
  const button=name=>pane.getByRole('button',{name,exact:true})
  const action=name=>picker.getByRole('button',{name,exact:true})
  const originX=pane.getByRole('spinbutton',{name:'Position X'})
  await button('Add point').click()
  await button('Locate in geometry').click()
  await markSampling(page,[.93,.06])
  await expect(picker).toContainText('No visible surface hit')
  await markSampling(page,[.48,.46],[.52,.54])
  await expect(picker).toContainText('Surface hit')
  await action('Mid-depth').click()
  const point=JSON.parse(await overlay.getAttribute('data-sampling-origin'))
  ;[.15,.02,.005].forEach((x,i)=>expect(point[i]).toBeCloseTo(x,3))
  await expect(originX).toHaveValue('')
  await page.keyboard.press('Escape')
  await expect(picker).toHaveCount(0)
  await expect(overlay).toHaveCount(0)
  await button('Locate in geometry').click()
  await markSampling(page,[.5,.5])
  await action('Mid-depth').click()
  await picker.getByRole('spinbutton',{name:'Position X'}).fill('.5')
  await expect(action('Use in draft')).toBeDisabled()
  await picker.getByRole('spinbutton',{name:'Position X'}).fill('.15')
  await action('Ask Codex').click()
  await expect.poll(()=>scenario.suggestions?.length || 0).toBe(1)
  const reference=scenario.suggestions[0]
  expect(reference).toMatchObject({
    reference_only:true, target:{kind:'results',id:'sampling_point'}, target_context:{details:{
      location_kind:'point',draft:true,source_id:'case',target_id:await overlay.getAttribute('data-sampling-reference'),
      sampling_mark:{unit:'m',view:'domain',camera:{stretch:3},mark:{kind:'point'},surface:false},
    }},
  })
  expect(reference.target_context.details.sampling_mark.origin[0]).toBe(.15)
  expect(JSON.stringify(reference.target_context.details)).not.toContain('data:image')
  expect(Buffer.byteLength(JSON.stringify(reference.target_context.details))).toBeLessThanOrEqual(8192)
  await expect(originX).toHaveValue('')
  await action('Use in draft').click()
  await expect(originX).toHaveValue('0.15')
  await expect(pane.locator('.post-object')).toHaveCount(1)
  await button('Locate in geometry').click()
  await expect(picker).toHaveCount(0)
  await button('Relocate').click()
  await markSampling(page,[.5,.5])
  await action('Cancel').click()
  await expect(originX).toHaveValue('0.15')
  await button('Add section').click()
  await button('Locate in geometry').click()
  await markSampling(page,[.5,.35],[.5,.65])
  await expect(picker.getByRole('combobox',{name:'Normal'})).toHaveValue('X')
  await picker.getByRole('combobox',{name:'Normal'}).selectOption('line')
  await page.mouse.move(bounds.x+bounds.width*.65,bounds.y+bounds.height*.4)
  await page.mouse.down()
  await page.mouse.move(bounds.x+bounds.width*.65+90,bounds.y+bounds.height*.4+25,{steps:5})
  await page.mouse.up()
  await expect(overlay.locator('polygon')).toBeVisible()
  await page.screenshot({path:path.join(evidence,'sampling-channel-cut.png')})
  await action('Pick again').click()
  await markSampling(page,[.5,.5])
  await expect(picker.getByRole('combobox',{name:'Normal'})).toHaveValue('face')
  await action('Use in draft').click()
  await expect(picker).toHaveCount(0)
  expect(scenario.postWrites || []).toEqual([])
  await button('Preview definitions').click()
  await button('Save definitions').click()
  await expect.poll(()=>scenario.postPlan?.document.locations.length).toBe(2)
  // The mock records the write before the client receives its new revision.
  // Await the UI acknowledgement so reload cannot restore the pre-save draft.
  await expect(pane).toContainText('Definitions saved. No sampling or solver job was started.')
  const saved=structuredClone(scenario.postPlan.document.locations)
  await visitWorkbench(page)
  const reopened=await resultNode(page,'Sampling Locations')
  await reopened.getByTestId('guided-advanced').getByText('Advanced settings',{exact:true}).click()
  await expect(reopened.getByRole('button',{name:'Replace with saved definitions'})).toHaveCount(0)
  await reopened.locator('.post-object').first().click()
  await expect(overlay).toHaveAttribute('data-sampling-origin',JSON.stringify(saved[0].origin))
  await button('Relocate').click()
  await markSampling(page,[.5,.5])
  scenario.postPlan={...scenario.postPlan,revision:'e'.repeat(64)}
  await action('Use in draft').click()
  await expect(picker).toContainText('Location changed')
  expect(scenario.postPlan.document.locations).toEqual(saved)
  expectCleanFixture(scenario)
})

test('Physics presets preserve the current draft through review, Codex reference, cancellation and configuration-only Save', async ({page}) => {
  const scenario = stepFixture()
  scenario.physics = { profile:stepPreset.key, version:'v2206', mode:'steady', adapter:'step', issues:[],
    regions:[{name:'', kind:'fluid', flow:['kOmegaSST'], thermal:['isothermal'], other:[], native:{fields:[]}}] }
  await installMeshAnnotationHost(page)
  await install(page, scenario)
  const pane = page.getByTestId('physics-setup')
  const choose = name => page.getByTestId('setup-physics-' + name).click()
  const writes = () => scenario.calls.filter(row => row.pathname === '/api/codex-bridge/execute').map(row => row.body.action.kind)
  await choose('flow')
  await expect(pane).toContainText('RANS · k–ω SST')
  await expect(pane).toContainText('LES requires a transient solver')
  await pane.getByLabel('Inlet k').fill('0.025')
  await pane.getByTestId('physics-preview').click()
  await expect(pane.getByTestId('physics-diff')).toContainText('0.00109 → 0.025')
  await pane.getByTestId('physics-cancel').click()
  await expect(pane.getByLabel('Inlet k')).toHaveValue('0.00109')
  await pane.getByLabel('Inlet k').fill('0.02')
  await choose('thermal')
  await expect(pane).toContainText('Isothermal')
  await choose('other')
  await expect(pane).toContainText('No matching preset')
  await choose('flow')
  await expect(pane.getByLabel('Inlet k')).toHaveValue('0.02')
  await pane.getByTestId('physics-ask').click()
  await expect.poll(() => scenario.suggestions?.length).toBe(1)
  expect(scenario.suggestions[0]).toMatchObject({reference_only:true, apply_supported:false, target:{id:'setup-physics-flow'},
    target_context:{details:{base_revision:initialRevision, draft_dirty:true, preset:'kOmegaSST', values:{inlet_k:{value:0.02,unit:'m2/s2'}}}}})
  await selectLanguage(page,'zh-CN')
  await expect(pane.getByLabel('入口 k')).toHaveValue('0.02')
  await pane.getByTestId('physics-preview').click()
  await expect(pane.getByTestId('physics-diff')).toContainText('壁')
  await page.screenshot({path:path.join(evidence,'physics-sst-draft-zh.png')})
  await pane.getByTestId('physics-confirm').click()
  await selectLanguage(page,'en')
  expect(writes()).toEqual([])
  await page.getByRole('button',{name:'Save',exact:true}).click()
  await expect.poll(() => scenario.state.revision).toBe(nextRevision)
  expect(writes()).toEqual(['save_case_configuration','save_case_configuration'])
  await visitWorkbench(page)
  await choose('flow')
  await expect(pane.getByLabel('Inlet k')).toHaveValue('0.02')
  await expect(pane.getByLabel('Inlet ω')).toHaveValue('181728')
  expectCleanFixture(scenario)
})

test('Physics box changes survive tab recovery without native preparation', async ({page}) => {
  const scenario = flowFixture()
  scenario.physics = {profile:flowPreset.key, version:'v2206', mode:'transient', adapter:'box', issues:[],
    regions:[{name:'',kind:'fluid',flow:['laminar'],thermal:['isothermal'],other:[],native:{fields:[]}}]}
  await install(page,scenario)
  const pane = page.getByTestId('physics-setup')
  await page.getByTestId('setup-physics-thermal').click()
  await pane.getByLabel('Kinematic viscosity').fill('0.000002')
  await pane.getByTestId('physics-preview').click()
  await pane.getByTestId('physics-confirm').click()
  await expect(pane).toContainText('Unsaved configuration')
  await visitWorkbench(page)
  await page.getByTestId('setup-physics-thermal').click()
  await expect(pane.getByLabel('Kinematic viscosity')).toHaveValue('0.000002')
  await page.getByRole('button',{name:'Save',exact:true}).click()
  await expect.poll(() => scenario.state.revision).toBe(nextRevision)
  expect(scenario.state.configuration.configuration.parameters.kinematic_viscosity.value).toBe(0.000002)
  expect(scenario.calls.filter(row => row.pathname.endsWith('/execute')).map(row => row.body.action.kind))
    .toEqual(['save_case_configuration','save_case_configuration'])
  expectCleanFixture(scenario)
})

async function editProjectLayout(page) {
  await page.getByRole('button',{name:'Project Schematic',exact:true}).click()
  const project = page.locator('.schematic-window')
  await expect(project.getByRole('button',{name:'Save',exact:true})).toBeEnabled()
  const card = project.locator('[data-system="geometry"]')
  const title = await card.locator('h2').boundingBox()
  const before = await card.getAttribute('style')
  await page.mouse.move(title.x+20,title.y+9)
  await page.mouse.down()
  await page.mouse.move(title.x+82,title.y+58,{steps:5})
  await page.mouse.up()
  await expect(card).not.toHaveAttribute('style',before)
  await project.locator('.connection-path').first().dispatchEvent('click')
  await project.getByRole('button',{name:'Delete connection',exact:true}).click()
  await expect(project.locator('.save-status')).toHaveText('Unsaved changes')
  return project
}

test('Project Save persists moved cards and removed connections across tabs and deduplicates clicks', async ({page}) => {
  const scenario=fixture()
  let release
  scenario.systemSaveGate = new Promise(resolve => { release=resolve })
  await install(page,scenario)
  const project=await editProjectLayout(page)
  const position=await project.locator('[data-system="geometry"]').getAttribute('style')
  const writes=()=>scenario.calls.filter(c=>c.method==='PUT' && c.pathname==='/api/systems/project')
  expect(writes()).toHaveLength(0)
  const button=project.getByRole('button',{name:'Save',exact:true})
  await button.evaluate(el=>{el.click();el.click()})
  await expect(button).toBeDisabled()
  await expect.poll(()=>writes().length).toBe(1)
  const request=writes()[0].body
  expect(request.input_revision).toBe(initialRevision)
  expect(request.expected_revision).toBe('0'.repeat(64))
  expect(request.document.positions.geometry).toHaveLength(2)
  expect(request.document.links).toHaveLength(2)
  release()
  await expect(project.locator('.save-status')).toHaveText('Saved')
  expect(writes()).toHaveLength(1)
  expect(scenario.calls.filter(c=>c.pathname.endsWith('/execute'))).toEqual([])
  const other=await page.context().newPage()
  await visitWorkbench(other,page.url())
  await other.evaluate(()=>{for(const key of Object.keys(localStorage))if(key.startsWith('ofw:schematic:'))localStorage.removeItem(key)})
  await other.getByRole('button',{name:'Project Schematic',exact:true}).click()
  await expect(other.locator('[data-system="geometry"]')).toHaveAttribute('style',position)
  await expect(other.locator('.connection-path')).toHaveCount(2)
  await other.screenshot({path:path.join(evidence,'project-saved-other-tab.png')})
  await other.close()
  expect(writes()).toHaveLength(1)
  expectCleanFixture(scenario)
})

test('Project Save stops at a conflicting layout and retains both pending drafts',async({page})=>{
  const scenario=fixture()
  scenario.systemConflict=true
  await install(page,scenario)
  await selectBundle(page)
  const project=await editProjectLayout(page)
  await project.getByRole('button',{name:'Save',exact:true}).click()
  await expect(project.locator('.save-status')).toHaveText('Save failed')
  await expect(project.getByRole('alert').filter({hasText:/Systems changed elsewhere/})).toBeVisible()
  await expect(project.getByRole('button',{name:'Save',exact:true})).toBeDisabled()
  await expect(project.locator('.connection-path')).toHaveCount(2)
  expect(scenario.calls.filter(c=>c.pathname.endsWith('/execute'))).toEqual([])
  expect(scenario.state.revision).toBe(initialRevision)
  await page.screenshot({path:path.join(evidence,'project-conflict-retained.png')})
  await project.getByRole('button',{name:'Review unsaved changes',exact:true}).click()
  await page.getByRole('dialog',{name:'Unsaved changes details'}).getByRole('button',{name:'Close',exact:true}).click()
  await expect(page.getByLabel('Atomic physics package')).toHaveValue('fm-charring-rack')
  expectCleanFixture(scenario)
})

test('Project Save reports partial success and retries only the remaining Case inputs',async({page})=>{
  const scenario=fixture()
  scenario.reject=true
  await install(page,scenario)
  await selectBundle(page)
  const project=await editProjectLayout(page)
  const save=project.getByRole('button',{name:'Save',exact:true})
  await save.click()
  await expect(project.getByTestId('project-partial-save')).toContainText('Systems saved')
  await expect(project.locator('.save-status')).toHaveText('Save failed')
  expect(scenario.systemSaves).toBe(1)
  expect(scenario.state.revision).toBe(initialRevision)
  await page.screenshot({path:path.join(evidence,'project-partial-save.png')})
  scenario.reject=false
  await save.click()
  await expect(project.locator('.save-status')).toHaveText('Saved')
  expect(scenario.state.revision).toBe(nextRevision)
  expect(scenario.systemSaves).toBe(1)
  expectCleanFixture(scenario)
})

test('regional settings compare two walls, keep the group draft across widths and only preview', async ({ page }) => {
  const scenario = fixture()
  const patches = ['air','aluminium'].map((region, i) => ({
    id: region + '/walls', region, name:'walls', generated:true, mesh_face_count: i ? 1560 : 75731,
    fields:i ? {T:{type:'zeroGradient'}} : {U:{type:'noSlip'}, k:{type:'kqRWallFunction'}},
    issues:i ? ['confirm_solid_walls'] : [], missing_fields:[], mesh_patch_type:'wall',
  }))
  scenario.state.workflow.caseStatus = scenario.state.case_status = {
    has_mesh:true, boundary_review:{regions:['air','aluminium'], patches, issues:[]},
    mesh_evidence:{freshness:'recorded_inputs_current',preview:{revision:initialRevision,
      patches:patches.map(({ id }) => ({name:id, static_url:'/api/fixture.vtp?sha=sample'}))}},
  }
  await install(page, scenario)
  const nav = page.locator('.tree-nav')
  const separator = page.getByTestId('properties-splitter')
  const panel = page.locator('[data-surface-inspector]')
  const walls = nav.locator('[data-region][data-patch-name=walls]')
  await walls.first().click()
  await walls.last().click({modifiers:['ControlOrMeta']})
  await expect(panel.locator('[data-face-total]')).toHaveText(/77,291 faces/)
  await expect(panel.locator('[data-face-total]')).toHaveCSS('background-color','rgb(236, 239, 242)')
  await expect(panel).toContainText('noSlip')
  await expect(panel).toContainText('zeroGradient')
  await expect(panel).toContainText('Confirm the thermal condition')
  await panel.getByText('Other fields (1)').click()
  await expect(panel.getByText('kqRWallFunction')).toBeVisible()
  const name = panel.getByRole('textbox')
  await expect(name).toHaveCSS('background-color','rgb(255, 255, 255)')
  await name.fill('Both walls')
  const handle = await name.elementHandle()
  await expect(separator).toHaveAttribute('aria-orientation','vertical')
  expect((await panel.boundingBox()).x).toBeGreaterThan((await nav.boundingBox()).width)
  await page.setViewportSize({width:780,height:820})
  await expect(separator).toHaveAttribute('aria-orientation','horizontal')
  await expect(name).toHaveValue('Both walls')
  await page.setViewportSize({width:1200,height:820})
  await expect(separator).toHaveAttribute('aria-orientation','vertical')
  expect(await handle.evaluate(el => el.isConnected)).toBe(true)
  await name.press('Enter')
  const editor = page.getByTestId('workspace-settings').locator('[data-surface-editor]')
  await expect(editor.getByRole('textbox')).toHaveValue('Both walls')
  await expect(editor.getByRole('checkbox',{checked:true})).toHaveCount(2)
  await expect(page.locator('dialog[open]')).toHaveCount(0)
  await editor.getByRole('button',{name:'Cancel'}).click()
  await expect(name).toHaveValue('Both walls')
  expect(scenario.calls.filter(call => call.method === 'PUT')).toEqual([])
  expect(scenario.state.revision).toBe(initialRevision)
})

test('External CAD stays inside Settings and opens its module without a window or implicit create', async ({ page }) => {
  const scenario=fixture()
  scenario.state.workflow.geometry.params={source:'freecad',modules:[]}
  await install(page,scenario)
  await page.evaluate(()=>{window.open=()=>{throw Error('Unexpected new tab')}})
  await page.getByTestId('geometry-authoring').click()
  const middle=page.getByTestId('workspace-settings')
  const cad=middle.getByTestId('settings-cad')
  await expect(cad).toBeVisible()
  const add=cad.getByRole('button',{name:/New External CAD module/})
  await expect(add).toBeEnabled()
  await expect(page.locator('dialog[open]')).toHaveCount(0)
  expect(scenario.systemSaves).toBeUndefined()
  await add.click()
  await expect.poll(()=>scenario.systemSaves).toBe(1)
  await expect(cad.getByRole('button',{name:'Back to CAD modules'})).toBeVisible()
  await cad.getByRole('button',{name:'Back to CAD modules'}).click()
  await cad.locator('.cad-entry').click()
  await expect(cad.getByRole('button',{name:'Back to CAD modules'})).toBeVisible()
  await expect(page.locator('dialog[open]')).toHaveCount(0)
  await expect(cad.locator('.cad-content')).toBeVisible()
  expect(scenario.systemSaves).toBe(1)
  expect(scenario.pageErrors).toEqual([])
})

test('OpenFOAM file opens inline and explicit VS Code uses the saved Case path without losing the draft',async({page})=>{
  const scenario=fixture()
  scenario.state.workflow.geometry.params={source:'blockmesh'}
  scenario.state.workflow.caseStatus=scenario.state.case_status={has_blockmesh:true,has_mesh:false,mesh_boundary_patches:[]}
  const file='system/blockMeshDict'
  await page.route('**/api/solver/source/file/read',route=>route.fulfill({json:{
    relative_path:file,path:casePath+'/'+file,content:'convertToMeters 1;',editable:true,revision:initialRevision,
  }}))
  await page.route('**/api/codex-bridge/editor**',route=>route.fulfill({json:{
    status:'service_reachable',case_path:casePath,browser_origin:'http://127.0.0.1:18801/editor/',
  }}))
  await install(page,scenario)
  await page.evaluate(()=>{
    window.__editorTabs=[]
    window.open=(url,name)=>{
      const tab={name,location:{href:'about:blank'}}
      window.__editorTabs.push(tab)
      return tab
    }
  })
  await page.getByTestId('geometry-authoring').click()
  const middle=page.getByTestId('workspace-settings')
  const pane=middle.getByTestId('settings-source')
  const editor=pane.getByRole('textbox',{name:file})
  await expect(editor).toHaveValue('convertToMeters 1;')
  await expect(page.locator('dialog[open]')).toHaveCount(0)
  await editor.fill('convertToMeters 0.001;')
  expect(await page.evaluate(()=>window.__editorTabs.length)).toBe(0)
  await pane.getByTestId('source-vscode').click()
  await expect.poll(()=>page.evaluate(()=>window.__editorTabs[0]?.location.href)).toContain('payload=')
  const target=new URL(await page.evaluate(()=>window.__editorTabs[0].location.href))
  expect(target.searchParams.get('folder')).toBe(casePath)
  expect(JSON.parse(target.searchParams.get('payload'))).toEqual([['openFile','vscode-remote://127.0.0.1:18801'+casePath+'/'+file]])
  await resultNode(page,'Fields & Regions')
  await expect(pane).toBeHidden()
  await middle.getByRole('button',{name:/Resume file draft/}).click()
  await expect(editor).toHaveValue('convertToMeters 0.001;')
  expect(scenario.calls.some(c=>c.pathname.endsWith('/file/write'))).toBe(false)
  expect(scenario.pageErrors).toEqual([])
})

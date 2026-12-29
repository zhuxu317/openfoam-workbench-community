import { test, expect } from '@playwright/test'
import { readFileSync, mkdtempSync } from 'node:fs'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath } from 'node:url'
import { tmpdir } from 'node:os'
import path from 'node:path'


const SOURCE = '/data/OpenFOAM/OpenFOAM-v9999/tutorials/incompressible/simpleFoam/example'
const DESTINATION = '/data/team/openfoam-cases'
const artifacts = mkdtempSync(path.join(tmpdir(), 'ofw-gallery-cards-'))
const cover = readFileSync(new URL('../src/assets/template-covers/fm-cartons-tutorial.svg', import.meta.url))

let server, url
const frontend=path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
test.beforeAll(async()=>{
  server=await createServer({configFile:false,root:frontend,cacheDir:path.join(artifacts,'vite'),server:{host:'127.0.0.1',port:0,watch:null},plugins:[vue()]})
  await server.listen();url=`http://127.0.0.1:${server.httpServer.address().port}/`
})
test.afterAll(async()=>{await server?.close()})

test.beforeEach(async ({page}) => {
  await page.context().route('**/api/**', route => route.fulfill({json:{
    providers:[], materials:[], messages:[], references:[], mode:'ephemeral',
    solvers:[], templates:[], cases:[], source_available:false, issue:'', tutorials:[],
  }}))
  await page.context().route('**/image.png', route => route.fulfill({body:cover, contentType:'image/svg+xml'}))
})


test('Project Templates filters Example Cases above the gallery and keeps manual Tutorial management', async ({ page }) => {
  await page.context().route('**/api/geometry/templates', async (route) => {
    await route.fulfill({
      contentType: 'application/json',
      body: JSON.stringify({ templates: [
        { key: 'ai_freeform', name: 'AI Freeform', caption: 'Mixed input', kind: 'ai_freeform', params: {}, thumbnail_url: '' },
        { key: 'source', name: 'Server Tutorial', caption: 'Source', kind: 'openfoam_tutorial_source', solver: 'simpleFoam', category: 'Incompressible', case_path: SOURCE, params: {}, thumbnail_url: '' },
        { key: 'image-example', name: 'Existing Image Example', caption: 'Retained example', kind: 'openfoam_tutorial', solver: 'fireFoam', category: 'Fire', case_path: '/server/example', params: {}, thumbnail_url: '/image.png' },
      ] }),
    })
  })
  await page.context().route('**/api/case/tutorial/sources', async (route) => {
    await route.fulfill({
      contentType: 'application/json',
      body: JSON.stringify({
        roots: ['/data/OpenFOAM/OpenFOAM-v9999/tutorials'],
        cases_root: '/fixture/workbench/data/cases',
        destination_roots: ['/fixture/workbench/data/cases', DESTINATION],
        default_source: SOURCE,
        tutorials: [
          { label: 'pitzDaily', case_name: 'pitzDaily', case_path: SOURCE, openfoam_version: 'OpenFOAM-v9999', runtime_version: 'OpenFOAM-v2206', version_match: false, application: 'simpleFoam', has_zero: true, has_blockmesh: true, has_snappyhexmesh: false, has_polymesh: false, input_files: 17, source_fingerprint: 'a'.repeat(64) },
          { label: 'smallPoolFire2D', case_name: 'smallPoolFire2D', case_path: '/data/OpenFOAM/OpenFOAM-v9999/tutorials/fire/smallPoolFire2D', openfoam_version: 'OpenFOAM-v9999', runtime_version: 'OpenFOAM-v2206', version_match: false, application: 'fireFoam', has_zero: true, has_blockmesh: true, has_snappyhexmesh: false, has_polymesh: false, input_files: 31, source_fingerprint: 'b'.repeat(64) },
        ],
      }),
    })
  })
  await page.goto(url)
  await page.getByRole('button', { name: 'Templates', exact: true }).click()
  const start = page.getByRole('heading', { name: 'Start a Case', exact: true })
  const examples = page.getByRole('heading', { name: 'Example Cases', exact: true })
  await expect(start).toBeVisible()
  await expect(examples).toBeVisible()
  await expect(page.getByTestId('simulation-sidebar')).toHaveCount(0)
  await expect(page.getByTestId('initialize-from-tutorial')).toHaveCount(0)
  await expect(page.getByTestId('project-template-blank')).toBeVisible()
  const filter = page.getByRole('group', { name: 'Template collection' }).getByRole('button', { name: 'Example Cases' })
  const [filterBox, examplesBox] = await Promise.all([filter.boundingBox(), examples.boundingBox()])
  expect(filterBox.y).toBeLessThan(examplesBox.y)
  await filter.focus()
  await page.keyboard.press('Space')
  await expect(filter).toHaveAttribute('aria-pressed', 'true')
  await expect(start).toHaveCount(0)

  await page.getByTestId('add-example-case').click()
  const manager = page.getByTestId('example-case-manager')
  await expect(manager).toBeVisible()
  await manager.getByRole('button', { name: 'Tutorial', exact: true }).click()
  await expect(manager.locator('option', { hasText: 'pitzDaily · simpleFoam' })).toHaveCount(1)
  await expect(manager.locator('select')).toHaveValue(SOURCE)
})

test('gallery cards show only the title below a square cover and keep metadata in hover details', async ({page}) => {
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  const entries = [
    {key:'panels', name:'Opposite Burning Panels', kind:'openfoam_tutorial', source_type:'tutorial', solver:'fireFoam', origin:'builtin', foam_distribution:'OpenFOAM', openfoam_version:'OpenFOAM-v2206'},
    {key:'rack', name:'FM Cardboard Box Rack · Refined Mesh Preview', kind:'user_case', source_type:'case', solver:'fireFoam', origin:'user', foam_distribution:'FM FireFOAM', openfoam_version:'OpenFOAM-v2306', favorite:true},
    {key:'ventilation', name:'Data Center Ventilation', kind:'user_case', source_type:'case', solver:'buoyantPimpleFoam', origin:'user', foam_distribution:'OpenFOAM', openfoam_version:'OpenFOAM-v2306'},
  ].map(entry => ({...entry, params:{}, thumbnail_url:'/image.png', caption:'Detailed source information stays available on hover.'}))
  let removed, favorited
  await page.context().route('**/api/geometry/templates', route => route.fulfill({json:{templates:entries.filter(entry=>entry.key!==removed)}}))
  await page.context().route('**/api/case/gallery/rack/favorite', route => {
    favorited=route.request().postDataJSON().favorite
    entries[1].favorite=favorited
    return route.fulfill({json:{found:true}})
  })
  await page.context().route('**/api/case/gallery/ventilation?builtin=false', route => {
    expect(route.request().method()).toBe('DELETE')
    removed='ventilation'
    return route.fulfill({json:{found:true,deleted_from_disk:false}})
  })
  await page.goto(url)
  await page.getByRole('button', { name: 'Templates', exact: true }).click()
  await expect(page.getByTestId('example-case-card')).toHaveCount(3)
  await page.getByLabel('Target version').selectOption('OpenFOAM-v2306')
  const panels=page.locator('[data-case-key="panels"]')
  await expect(panels.getByLabel('Possible version conflict')).toBeVisible()
  await expect(panels.getByRole('button')).toHaveAttribute('title',/Tutorial · OpenFOAM-v2206/)
  await expect(panels).toHaveText('Opposite Burning Panels')
  await page.getByLabel('FOAM distribution').selectOption('FM FireFOAM')
  await expect(page.getByTestId('example-case-card')).toHaveCount(1)
  await page.getByLabel('Source version').selectOption('OpenFOAM-v2206')
  await expect(page.getByTestId('example-case-card')).toHaveCount(0)
  await page.getByLabel('Source version').selectOption('OpenFOAM-v2306')
  await expect(page.getByTestId('example-case-card')).toHaveCount(1)
  await page.getByLabel('Source version').selectOption('all')
  await page.getByLabel('FOAM distribution').selectOption('all')
  await page.getByRole('combobox',{name:'Solver',exact:true}).selectOption('fireFoam')
  await expect(page.getByTestId('example-case-card')).toHaveCount(2)
  await page.getByRole('combobox',{name:'Solver',exact:true}).selectOption('all')
  for (const width of [1440,390]) {
    await page.setViewportSize({width,height:1000})
    for (const entry of entries) {
      const card=page.locator(`[data-case-key="${entry.key}"]`)
      await expect.poll(()=>card.locator('img').evaluate(img=>img.naturalWidth)).toBeGreaterThan(0)
      const image=await card.locator('img').boundingBox(), title=await card.getByTestId('example-case-title').boundingBox()
      expect(image.width).toBeLessThanOrEqual(180)
      expect(Math.abs(image.width-image.height)).toBeLessThan(1)
      expect(title.y).toBeGreaterThanOrEqual(image.y+image.height)
      await expect(card).toHaveText(entry.name)
    }
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)
    await page.screenshot({path:path.join(artifacts,`gallery-${width}.png`),fullPage:true})
  }
  await page.locator('[data-case-key="rack"]').click({button:'right'})
  await page.getByRole('button',{name:'Remove from favorites'}).click()
  await expect.poll(()=>favorited).toBe(false)
  page.once('dialog', dialog=>dialog.accept())
  await page.locator('[data-case-key="ventilation"]').click({button:'right'})
  await page.getByRole('button',{name:'Remove from gallery'}).click()
  await expect(page.getByTestId('example-case-card')).toHaveCount(2)
  expect(removed).toBe('ventilation')
  expect(errors).toEqual([])
  console.log(`Gallery screenshots: ${artifacts}`)
})

test('Chinese template collection supports narrow keyboard browsing and image failure fallback', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 720 })
  await page.addInitScript(() => localStorage.setItem('ofw:ui-language:v1', 'zh-CN'))
  const requests = []
  page.on('request', request => requests.push(request.url()))
  await page.context().route('**/api/geometry/templates', route => route.fulfill({ json: { templates: [
    { key: 'fresh', name: '已登记算例', kind: 'user_case', solver: 'simpleFoam', thumbnail_url: '/old.png' },
    { key: 'broken', name: '缺封面算例', kind: 'user_case', solver: 'simpleFoam', thumbnail_url: '/missing.png' },
    { key: 'mesh', name: '只有体网格', kind: 'user_case', solver: 'simpleFoam', thumbnail_url: '/data/mesh.vtu' },
  ] } }))
  await page.context().route('**/api/case/gallery', route => route.fulfill({ json: { user_entries: [
    { key: 'fresh', solver: 'simpleFoam', thumbnail_url: '/image.png' },
  ] } }))
  await page.context().route('**/missing.png', route => route.fulfill({ status: 404 }))
  await page.goto(url)
  await page.getByRole('button', { name: '选择模板', exact: true }).click()
  const gallery = page.getByRole('dialog', { name: '模板', exact: true })
  const collections = gallery.getByRole('group', { name: '模板集合' })
  const examples = collections.getByRole('button', { name: '示例算例' })
  await examples.focus()
  await page.keyboard.press('Enter')
  await expect(examples).toHaveAttribute('aria-pressed', 'true')
  await expect(gallery.getByRole('combobox', { name: '源版本' })).toBeVisible()
  await expect.poll(() => gallery.locator('[data-case-key="fresh"] img').evaluate(img => img.naturalWidth)).toBeGreaterThan(0)
  for (const key of ['broken', 'mesh']) {
    const card = gallery.locator(`[data-case-key="${key}"]`)
    await card.scrollIntoViewIfNeeded()
    await expect(card.getByTestId('case-thumbnail-placeholder')).toBeVisible()
  }
  expect(requests.some(request => /old\.png|mesh\.vtu/.test(request))).toBe(false)
  expect(await gallery.evaluate(dialog => dialog.scrollWidth <= dialog.clientWidth + 1)).toBe(true)
  await page.screenshot({ path: path.join(artifacts, 'gallery-zh-360.png'), fullPage: true })
  const starters = collections.getByRole('button', { name: '起步模板' })
  await starters.focus()
  await page.keyboard.press('Space')
  await expect(starters).toHaveAttribute('aria-pressed', 'true')
  await expect(gallery.getByTestId('example-case-card')).toHaveCount(0)
  await expect(gallery.getByTestId('project-template-channel-teaching')).toContainText('槽道流动')
  await expect(gallery.getByTestId('project-template-blank').getByTestId('case-thumbnail-placeholder')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(gallery).toBeHidden()
})


test('image example creates a working copy before loading the case', async ({ page }) => {
  const templatePath = '/fixture/workbench/data/cases/Templates/OpenFOAM/image-example'
  const workingPath = '/fixture/workbench/data/cases/image-example_case'
  let createPayload = null
  let loadedPath = null

  await page.context().route('**/api/geometry/templates', async (route) => {
    await route.fulfill({
      contentType: 'application/json',
      body: JSON.stringify({ templates: [{
        key: 'image-example',
        name: 'Small Pool Fire 2D',
        caption: 'Retained example',
        kind: 'openfoam_tutorial',
        solver: 'fireFoam',
        category: 'Fire',
        case_path: templatePath,
        params: {},
        thumbnail_url: '',
      }] }),
    })
  })
  await page.context().route('**/api/case/tutorial/sources', async (route) => {
    await route.fulfill({
      contentType: 'application/json',
      body: JSON.stringify({ roots: [], cases_root: '/data/cases', destination_roots: [], default_source: '', tutorials: [] }),
    })
  })
  await page.context().route('**/api/geometry/tutorial/create_working_copy', async (route) => {
    createPayload = route.request().postDataJSON()
    await route.fulfill({
      contentType: 'application/json',
      body: JSON.stringify({
        case_name: 'image-example_case',
        case_path: workingPath,
        template_key: 'image-example',
        historical_results_copied: false,
      }),
    })
  })
  await page.context().route('**/api/case/load', async (route) => {
    loadedPath = route.request().postDataJSON().case_path
    await route.fulfill({
      contentType: 'application/json',
      body: JSON.stringify({
        case_name: 'image-example_case',
        case_path: workingPath,
        has_results: false,
        n_time_dirs: 1,
        n_vtk_snapshots: 0,
        bytes_on_disk: 2048,
        metadata_source: 'sidecar',
        schema_version: '1',
        source_schema_version: '1',
        compatibility: 'current',
        workflow_patch: {
          caseName: 'image-example_case',
          geometry: {
            case_path: workingPath,
            mesh_path: '',
            domain: [1, 1, 0.1],
            nodes: 8,
            tets: 0,
            patches: ['pool'],
            params: { source: 'openfoam_tutorial', working_copy_of: 'image-example' },
          },
          caseStatus: { has_mesh: false, has_results: false },
        },
      }),
    })
  })
  await page.context().route('**/api/geometry/mesh_data', async (route) => {
    await route.fulfill({
      contentType: 'application/json',
      body: JSON.stringify({ patches: [], bounds: { min: [0, 0, 0], max: [1, 1, 0.1] } }),
    })
  })

  await page.goto(url)
  await page.getByRole('button', { name: 'Templates', exact: true }).click()
  await page.getByRole('button', { name: /Small Pool Fire 2D/ }).click()
  await expect.poll(() => createPayload).not.toBeNull()
  await expect.poll(() => loadedPath).toBe(workingPath)
  await expect(page.locator('.project-pill')).toHaveText('image-example_case')
  const opened = page.waitForEvent('popup')
  await page.getByRole('button', { name: 'Geometry Source', exact: true }).click()
  const geometry = await opened
  await expect(geometry.getByTestId('simulation-sidebar')).toBeVisible()
  await geometry.getByTestId('simulation-tree-splitter').dblclick()
  await expect(geometry.getByTestId('simulation-sidebar')).toBeHidden()
  await expect(geometry.getByTestId('simulation-sidebar-toggle')).toBeVisible()
  await geometry.getByTestId('simulation-sidebar-toggle').click()
  await expect(geometry.getByTestId('simulation-sidebar')).toBeVisible()
  await expect(page.locator('.schematic-window')).toBeVisible()
  await geometry.close()
  expect(createPayload).toEqual({
    template_key: 'image-example',
    case_name: 'image-example_case',
  })
  expect(loadedPath).not.toBe(templatePath)
})

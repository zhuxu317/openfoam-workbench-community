import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { defaultProjectDeployment } from '../src/lib/projectDeployment.js'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const evidence = process.env.PREPFOAM_SOLVER_PALETTE_EVIDENCE || mkdtempSync(path.join(tmpdir(), 'ofw-solver-palette-'))
let server, url
test.beforeAll(async () => {
  server = await createServer({ configFile: false, envFile: false, root, cacheDir: path.join(evidence, 'vite'),
    server: { host: '127.0.0.1', port: 0, watch: null }, plugins: [vue(), {
      name: 'solver-palette-fixture',
      configureServer(s) { s.middlewares.use('/__solver_palette', (_, res) => { res.setHeader('Content-Type', 'text/html'); res.end('<div id="app"></div><script type="module" src="/@id/virtual:solver-palette"></script>') }) },
      resolveId: id => id === 'virtual:solver-palette' ? '\0virtual:solver-palette' : null,
      load(id) {
        if (id !== '\0virtual:solver-palette') return
        return `
          import { createApp, h, reactive, ref } from 'vue';
          import Panel from '/src/components/ProjectSchematic.vue';
          import Servers from '/src/components/ServerDirectory.vue';
          import '/src/style.css';
          const servers = ref(null);
          window.paletteFixture = reactive({
            workflow: {caseName:'Fixture A', geometry:{case_path:'/fixture/A',params:{source:'external'}},solverConfig:{application:'simpleFoam'}},
            evidence: {case_path:'/fixture/A',case_id:'fixture-a',revision:'case-0'}, events:[], workspaceOpened:true
          });
          createApp({render:()=>[
            h(Panel, {
              workflow: paletteFixture.workflow, evidence: paletteFixture.evidence, saveControlState: {disabled:true},
              createReviewRequest: (reference, instruction) => { paletteFixture.events.push(['recommendation', reference, instruction]) },
              onOpenWorkspace: (value, complete)=>{paletteFixture.events.push(['workspace',value]);if(paletteFixture.workspaceOpened)complete?.()},
              onLoadCase: ()=>paletteFixture.events.push(['load']),
              onOpenEditor: ()=>paletteFixture.events.push(['editor']),
              onOpenTemplates: ()=>paletteFixture.events.push(['templates']),
              onOpenServers: ()=>servers.value.open()
            }),
            h(Servers,{ref:servers})
          ]}).mount('#app');
        `
      },
    }] })
  await server.listen()
  url = `http://127.0.0.1:${server.httpServer.address().port}/__solver_palette`
})
test.afterAll(async () => { await server?.close() })

function catalog(casePath = '/fixture/A', version = 'v2306', applications = ['simpleFoam', 'pimpleFoam', 'interFoam', 'rhoCentralFoam', 'icoFoam', 'sonicFoam', 'solidFoam', 'laplacianFoam', 'acousticFoam']) {
  return { case_path: casePath, requested_case_path: casePath, status: 'available', application: 'simpleFoam', runtime: { id: 'stock-' + version.slice(1), version, release_channel: version === 'v2606' ? 'prerelease' : 'unclassified' }, catalog_revision: 'a'.repeat(64), solvers: applications.map(application => ({ application, category: application === 'simpleFoam' ? 'incompressible' : 'compressible', installed: true, selected: application === 'simpleFoam', common: ['simpleFoam', 'pimpleFoam', 'interFoam'].includes(application), integration: application === 'simpleFoam' ? 'native-preflight' : 'native-files', evidence: 'installation-manifest' })) }
}
function environment(version = 'v2306') {
  return { revision: 'binding-0', case_revision: 'case-0', status: 'bound', application: 'simpleFoam',
    record: { binding: { version, release_channel: version === 'v2606' ? 'prerelease' : 'unclassified' }, selection: { runtime_id: 'stock-' + version.slice(1), capabilities: ['native-flow'], knowledge: [], accept_prerelease: false } },
    catalog: { versions: ['v2306', 'v2606'], capabilities: [], knowledge: [] },
    inventory: { runtimes: ['v2306', 'v2606'].map(version => ({ id: 'stock-' + version.slice(1), version, configured: true, release_channel: version === 'v2606' ? 'prerelease' : 'unclassified' })) } }
}
async function commonRoutes(page) {
  await page.route('**/api/systems/solver-state?**', route => route.fulfill({ json: { requested_case_path: new URL(route.request().url()).searchParams.get('case_path'), systems:{} } }))
  await page.route('**/api/systems/project?**', route => route.fulfill({ json: { project: { revision: 'systems-0', input_revision: 'case-0', document: { schema_version: 1, hidden_systems: [], plugins: [], instances: [], links: [], positions: {}, artifacts: [] } } } }))
  await page.route('**/api/case/diagrams?**', route => route.fulfill({ json: { views: [] } }))
  await page.route('**/api/case/environment?**', route => route.fulfill({ json: environment() }))
  await page.route('**/api/case/deployment?**', route => route.fulfill({ json: deploymentResponse(new URL(route.request().url()).searchParams.get('case_path')) }))
}

function deploymentResponse(casePath, document = defaultProjectDeployment(), revision = 'deployment-0') {
  return { revision, document, observed: { host: 'review-host', case_directory: casePath, workspace_id: 'review' } }
}

function manualSettings(drawer) {
  return drawer.locator('summary:visible').filter({ hasText: /^More settings$/ })
}

async function showRuntimeSettings(page) {
  await page.getByTestId('deployment-summary').getByRole('button', { name: 'Compute', exact: true }).click()
  const drawer = page.getByTestId('deployment-drawer')
  await drawer.getByRole('button', { name: 'OpenFOAM', exact: true }).click()
  await manualSettings(drawer).click()
  return drawer
}

function solverShortcuts(page) {
  return page.getByTestId('runtime-solver-palette').locator('.solver-shortcut:not(.catalog-more)')
}

async function openSolverCatalog(page) {
  const palette = page.getByTestId('runtime-solver-palette')
  const more = palette.getByRole('button', { name: 'Browse all solvers', exact: true })
  if (await more.isVisible()) await more.click()
  else await solverShortcuts(page).first().click()
  return page.getByRole('dialog', { name: 'Solver catalog', exact: true })
}

test('Project environment separates the connected host from saved targets and retains conflicting drafts by Case', async ({ page }) => {
  await commonRoutes(page)
  const initial = defaultProjectDeployment()
  initial.workbench = { name: 'Planned server', browser_url: 'https://another.example.com' }
  const writes = []
  let deploymentA = deploymentResponse('/fixture/A', initial)
  await page.route('**/api/case/deployment?**', route => {
    const path = new URL(route.request().url()).searchParams.get('case_path')
    return route.fulfill({ json: path === '/fixture/A' ? deploymentA : deploymentResponse(path) })
  })
  await page.route('**/api/case/deployment', route => {
    const write = route.request().postDataJSON()
    writes.push(write)
    if (write.expected_revision !== deploymentA.revision) return route.fulfill({ status: 409, json: {} })
    deploymentA = deploymentResponse(write.case_path, write.document, 'deployment-1')
    return route.fulfill({ json: deploymentA })
  })
  await page.goto(url)
  const summary = page.getByTestId('deployment-summary')
  const service = summary.getByRole('button', { name: 'Workbench', exact: true })
  await expect(service).toContainText('Workbench-1')
  await summary.getByRole('button', { name: 'Workbench', exact: true }).click()
  const drawer = page.getByTestId('deployment-drawer')
  const settings = manualSettings(drawer)
  await settings.click()
  await expect(drawer.locator('.connection-overview')).toContainText('review-host')
  await expect(drawer.getByLabel('Saved service name')).toHaveValue('Planned server')
  await expect(drawer.getByLabel('Saved service address')).toHaveValue('https://another.example.com')
  await drawer.getByRole('button', { name: 'Compute', exact: true }).click()
  await expect(drawer.getByLabel('Execution mode')).toBeHidden()
  await settings.click()
  await drawer.getByLabel('Execution mode').selectOption('slurm')
  await drawer.getByLabel('Compute host').fill('cluster-login')
  await drawer.getByLabel('Tasks', { exact: true }).fill('12')
  await drawer.getByLabel('Time limit').fill('00:30:00')
  await drawer.getByRole('button', { name: 'Save settings', exact: true }).click()
  await expect.poll(() => deploymentA.revision).toBe('deployment-1')
  await expect(summary).toContainText('cluster-login · Slurm')
  expect(writes[0]).toMatchObject({
    case_path: '/fixture/A', expected_revision: 'deployment-0',
    document: { compute: { mode: 'slurm', host: 'cluster-login', ntasks: 12, wall_time: '00:30:00' } },
  })

  deploymentA = { ...deploymentA, revision: 'external-change' }
  await drawer.getByLabel('Compute host').fill('draft-only')
  await drawer.getByRole('button', { name: 'Save settings', exact: true }).click()
  await expect(drawer.getByRole('alert')).toContainText('Your draft is retained')
  await page.evaluate(() => { paletteFixture.workflow.geometry.case_path = '/fixture/B' })
  await expect(drawer).toBeHidden()
  await summary.getByRole('button', { name: 'Compute', exact: true }).click()
  await settings.click()
  await expect(drawer.getByLabel('Execution mode')).toHaveValue('workbench')
  await expect(drawer.getByRole('button', { name: 'Save settings', exact: true })).toBeDisabled()
  await page.evaluate(() => { paletteFixture.workflow.geometry.case_path = '/fixture/A' })
  await summary.getByRole('button', { name: 'Compute', exact: true }).click()
  await settings.click()
  await expect(drawer.getByLabel('Compute host')).toHaveValue('draft-only')
  await expect(drawer.getByRole('button', { name: 'Save settings', exact: true })).toBeDisabled()
  await drawer.getByRole('button', { name: 'Discard draft', exact: true }).click()
  await expect(drawer.getByLabel('Compute host')).toHaveValue('cluster-login')
  expect(writes.map(write => write.case_path)).toEqual(['/fixture/A', '/fixture/A'])

  await drawer.getByRole('button', { name: 'Workbench', exact: true }).click()
  await settings.click()
  await drawer.getByLabel('Saved service name').fill('pserver Workbench')
  await drawer.getByLabel('Saved service address').fill('')
  await drawer.getByRole('button', { name: 'Save settings', exact: true }).click()
  await expect(service).toContainText('pserver Workbench')
  expect(writes[2].document.workbench.browser_url).toBe(new URL(url).origin)
  await drawer.getByLabel('Saved service name').fill('')
  await drawer.getByRole('button', { name: 'Save settings', exact: true }).click()
  await expect(service).toContainText('Workbench-1')

  await page.evaluate(() => { paletteFixture.workflow.geometry = null })
  await expect(drawer).toBeHidden()
  await summary.getByRole('button', { name: 'Workbench', exact: true }).click()
  await settings.click()
  const manageServers = drawer.getByRole('button', { name: 'Manage servers', exact: true })
  await manageServers.click()
  const servers = page.getByRole('dialog', { name: 'Servers', exact: true })
  await expect(servers).toBeVisible()
  await servers.getByRole('button', { name: 'Close', exact: true }).click()
  await expect(manageServers).toBeFocused()
  await expect(drawer.getByRole('button', { name: 'Save settings', exact: true })).toBeDisabled()
})

test('Workbench shows saved connections before the setup actions and keeps the current tab open', async ({ page, context }) => {
  await commonRoutes(page)
  await page.addInitScript(() => {
    window.localStorage.setItem('openfoam-workbench:browser-servers:v1', JSON.stringify([
      { name: 'Saved current', url: location.origin, scope: 'local' },
      { name: 'Saved remote', url: 'https://workbench.example', scope: 'public' },
    ]))
  })
  await context.route('https://workbench.example/', route => route.fulfill({ body: 'Remote Workbench' }))
  await page.goto(url)
  await page.getByTestId('deployment-summary').getByRole('button', { name: 'Workbench', exact: true }).click()
  const drawer = page.getByTestId('deployment-drawer')
  const servers = drawer.getByRole('list', { name: 'Servers' })
  await expect(servers.locator('[aria-current="true"]')).toHaveText(/Current/)
  await expect(servers.getByRole('link', { name: 'Saved current' })).toHaveCount(0)
  const opened = context.waitForEvent('page')
  await servers.getByRole('link', { name: 'Saved remote' }).click()
  const remote = await opened
  await expect(remote.locator('body')).toHaveText('Remote Workbench')
  await expect(drawer).toBeVisible()
  await expect(page).toHaveURL(url)
})

test('Workbench setup exposes two Codex actions with a copy fallback before a Case is loaded', async ({ page, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  await commonRoutes(page)
  await page.addInitScript(() => {
    window.setupRequests = []
    Object.defineProperty(document, 'oai', { configurable: true, value: { annotation: {
      request(element, options) {
        setupRequests.push({ label: element.textContent.trim(), options })
        return { accepted: true }
      },
    } } })
  })
  const writes = []
  page.on('request', request => { if (request.url().includes('/api/') && request.method() !== 'GET') writes.push(request) })
  await page.goto(url)
  await page.evaluate(() => { paletteFixture.workflow.geometry = null })
  await page.getByTestId('deployment-summary').getByRole('button', { name: 'Workbench', exact: true }).click()
  const drawer = page.getByTestId('deployment-drawer')
  await expect(drawer.getByLabel('Saved service address')).toBeHidden()
  await expect(drawer.getByRole('button', { name: 'Save settings' })).toHaveCount(0)
  await drawer.getByRole('button', { name: 'Add local', exact: true }).click()
  await drawer.getByRole('button', { name: 'Add remote', exact: true }).click()
  const requests = await page.evaluate(() => setupRequests)
  expect(requests.map(row => row.options.metadata.location)).toEqual(['local', 'remote'])
  expect(requests[0].options.initialComment).toContain('without a password')
  expect(requests[1].options.initialComment).toContain('Check SSH and browser access separately')
  await page.evaluate(() => { delete document.oai })
  await drawer.getByRole('button', { name: 'Add local', exact: true }).click()
  await drawer.getByRole('button', { name: 'Copy request', exact: true }).click()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain('Set up or reuse local Workbench')
  expect(writes).toEqual([])
})

test('File and compute tabs save independent profiles and VS Code keeps the Project open', async ({ page }) => {
  await commonRoutes(page)
  let saved = deploymentResponse('/fixture/A')
  await page.route('**/api/case/deployment?**', route => route.fulfill({ json: saved }))
  await page.route('**/api/case/deployment', route => {
    const { document, expected_revision } = route.request().postDataJSON()
    expect(expected_revision).toBe(saved.revision)
    saved = deploymentResponse('/fixture/A', document, saved.revision + '-next')
    return route.fulfill({ json: saved })
  })
  await page.route('**/api/codex-bridge/editor?**', route => route.fulfill({ json: {
    case_path: '/fixture/A', status: 'service_reachable', browser_origin: new URL('/editor/', url).href,
  } }))
  await page.context().route('**/editor/**', route => route.fulfill({ contentType: 'text/html',
    body: '<title>VS Code</title><meta id="vscode-workbench-web-configuration"><main>Fixture editor</main>' }))
  await page.goto(url)
  const summary = page.getByTestId('deployment-summary')
  await expect(summary.getByRole('combobox')).toHaveCount(0)
  await expect(summary.getByRole('button', { name: 'Save as profile' })).toHaveCount(0)
  await summary.getByRole('button', { name: 'Compute', exact: true }).click()
  const drawer = page.getByTestId('deployment-drawer')
  const compute = drawer.getByRole('combobox', { name: 'Compute profile' })
  await expect(compute).toHaveCount(0)
  await manualSettings(drawer).click()
  await drawer.getByLabel('Execution mode').selectOption('slurm')
  await drawer.getByLabel('Compute host').fill('cluster-login')
  await drawer.getByRole('button', { name: 'Save as profile' }).click()
  await drawer.getByRole('textbox', { name: 'Profile name' }).fill('Cluster')
  await drawer.getByRole('button', { name: 'Save profile', exact: true }).click()
  await expect(compute).toHaveValue('Cluster')
  expect(saved.document.profiles.compute.saved[0].settings.mode).toBe('workbench')
  await drawer.getByRole('button', { name: 'Case files', exact: true }).click()
  await manualSettings(drawer).click()
  await drawer.getByLabel('File storage').selectOption('local')
  await drawer.getByLabel('Case directory', { exact: true }).fill('D:\\CFD\\fixture')
  await drawer.getByRole('button', { name: 'Save as profile' }).click()
  await drawer.getByRole('textbox', { name: 'Profile name' }).fill('Laptop')
  await drawer.getByRole('button', { name: 'Save profile', exact: true }).click()
  await expect(drawer.getByRole('combobox', { name: 'Storage profile' })).toHaveValue('Laptop')
  await drawer.getByRole('button', { name: 'Compute', exact: true }).click()
  await compute.selectOption({ label: 'Default' })
  await expect(compute).toHaveValue('')
  expect(saved.document.files.mode).toBe('local')
  expect(saved.document.profiles.files.active).toBe('Laptop')
  await compute.selectOption({ label: 'Cluster' })
  await expect(compute).toHaveValue('Cluster')
  await page.reload()
  await expect(summary.getByRole('button', { name: 'Compute' })).toContainText('cluster-login · Slurm')
  await expect(summary.getByRole('button', { name: 'Case files' })).toContainText('On this device')
  const projectUrl = page.url()
  const opened = page.waitForEvent('popup')
  await summary.getByTestId('project-editor-shortcut').click()
  const editorPage = await opened
  await expect(editorPage.getByText('Fixture editor')).toBeVisible()
  expect(new URL(editorPage.url()).searchParams.get('folder')).toBe('/fixture/A')
  expect(await editorPage.evaluate(() => window.opener)).toBe(null)
  expect(page.url()).toBe(projectUrl)
  await expect(summary.getByRole('button', { name: 'Case files' })).toContainText('On this device')
})

test('Blocked VS Code windows show a manual link and retain the setup draft', async ({ page }) => {
  await commonRoutes(page)
  await page.addInitScript(() => { window.open = () => null })
  await page.route('**/api/codex-bridge/editor?**', route => route.fulfill({ json: {
    case_path: '/fixture/A', status: 'service_reachable', browser_origin: new URL('/editor/', url).href,
  } }))
  await page.context().route('**/editor/**', route => route.fulfill({ contentType: 'text/html',
    body: '<title>VS Code</title><meta id="vscode-workbench-web-configuration"><main>Fixture editor</main>' }))
  await page.goto(url)
  const projectUrl = page.url()
  const summary = page.getByTestId('deployment-summary')
  const shortcut = summary.getByTestId('project-editor-shortcut')
  const notice = page.getByTestId('editor-window-notice')
  await expect(shortcut).toHaveAttribute('href', /folder=%2Ffixture%2FA/)
  await shortcut.click()
  await expect(notice.getByRole('alert')).toContainText('The browser blocked the VS Code window')
  await expect(notice.getByRole('link')).toHaveAttribute('target', '_blank')
  expect(page.url()).toBe(projectUrl)
  expect(page.context().pages()).toHaveLength(1)
  await notice.getByRole('button', { name: 'Close', exact: true }).click()

  await summary.getByRole('button', { name: 'Case files', exact: true }).click()
  const drawer = page.getByTestId('deployment-drawer')
  await manualSettings(drawer).click()
  await drawer.getByLabel('File storage').selectOption('local')
  await drawer.getByLabel('Case directory', { exact: true }).fill('D:\\CaseDraft')
  await drawer.getByRole('link', { name: 'Open in VS Code', exact: true }).click()
  const fallback = drawer.getByRole('link', { name: 'Open VS Code in a new tab' })
  await expect(fallback).toBeVisible()
  const opened = page.waitForEvent('popup')
  await fallback.click()
  const editorPage = await opened
  await expect(editorPage.getByText('Fixture editor')).toBeVisible()
  expect(new URL(editorPage.url()).searchParams.get('folder')).toBe('/fixture/A')
  expect(page.url()).toBe(projectUrl)
  await expect(drawer).toBeVisible()
  await expect(drawer.getByLabel('Case directory', { exact: true })).toHaveValue('D:\\CaseDraft')
})

test('Case files shows VS Code setup status and rechecks a saved editor address', async ({ page }) => {
  await commonRoutes(page)
  let saved = deploymentResponse('/fixture/A')
  await page.route('**/api/case/deployment?**', route => route.fulfill({ json: saved }))
  await page.route('**/api/case/deployment', route => {
    saved = deploymentResponse('/fixture/A', route.request().postDataJSON().document, 'deployment-editor')
    return route.fulfill({ json: saved })
  })
  await page.route('**/api/codex-bridge/editor?**', route => route.fulfill({ json: {
    case_path: '/fixture/A',
    status: saved.document.files.editor_url ? 'service_reachable' : 'not_configured',
    browser_origin: saved.document.files.editor_url,
  } }))
  await page.route('**/editor/', route => route.fulfill({ contentType:'text/html', body:'<title>VS Code</title><meta id="vscode-workbench-web-configuration">' }))
  await page.goto(url)
  const summary = page.getByTestId('deployment-summary')
  await expect(summary.getByTestId('editor-configuration-indicator')).toHaveAttribute('title', 'VS Code setup needed')
  await summary.getByRole('button', { name: 'Case files', exact: true }).click()
  const drawer = page.getByTestId('deployment-drawer')
  const editor = drawer.getByTestId('deployment-editor')
  await expect(editor.getByRole('link', { name: 'Open in VS Code' })).toHaveCount(0)
  await expect(editor.getByRole('button', { name: 'Set up VS Code' })).toBeVisible()
  await manualSettings(drawer).click()
  await expect(editor.getByRole('textbox', { name: 'Editor address' })).toHaveCount(0)
  await editor.getByRole('button', { name: 'Configure VS Code' }).click()
  await editor.getByRole('textbox', { name: 'Editor address' }).fill(new URL('/editor', url).href)
  await expect(editor.getByRole('status')).toHaveText('Save address to check')
  await drawer.getByRole('button', { name: 'Save settings' }).click()
  await expect(editor.getByRole('status')).toHaveText('Editor reachable')
  await expect(editor.getByRole('link', { name: 'Open in VS Code' })).toHaveAttribute('href', /folder=%2Ffixture%2FA/)
  await expect(summary.getByTestId('editor-configuration-indicator')).toHaveCount(0)
  expect(saved.document.files.editor_url).toBe(new URL('/editor/', url).href)
})

test('Environment recommendations use the saved Case and settings stay collapsed until relevant', async ({ page, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  await commonRoutes(page)
  await page.addInitScript(() => {
    window.setupAnnotations = []
    Object.defineProperty(document, 'oai', { configurable: true, value: { annotation: {
      request(element, options) {
        setupAnnotations.push({ label: element.textContent.trim(), options })
        return { accepted: true }
      },
    } } })
  })
  const writes = []
  page.on('request', request => {
    if (request.url().includes('/api/case/') && request.method() !== 'GET') writes.push(request.url())
  })
  await page.goto(url)
  await page.getByTestId('deployment-summary').getByRole('button', { name: 'Case files', exact: true }).click()
  const drawer = page.getByTestId('deployment-drawer')
  const actions = drawer.getByRole('group', { name: 'Ask Codex', exact: true })
  const request = drawer.getByTestId('durable-reference-ready')
  await expect(drawer.getByLabel('File storage')).toBeHidden()
  await expect(drawer.getByLabel('Case directory', { exact: true })).toBeHidden()
  await expect(drawer.getByRole('button', { name: 'Copy case directory' })).toBeVisible()
  await expect(actions.getByRole('button')).toHaveCount(3)
  await manualSettings(drawer).click()
  await drawer.getByLabel('File storage').selectOption('remote')
  await drawer.getByLabel('Case directory', { exact: true }).fill('/draft/private-path')
  await manualSettings(drawer).click()
  await actions.getByRole('button', { name: 'On this device', exact: true }).click()
  await expect(request).toContainText(/Set up local Case files.*WB-[\w-]{22}/)

  await drawer.getByRole('button', { name: 'Compute', exact: true }).click()
  await expect(request).toHaveCount(0)
  for (const label of ['Execution mode', 'Compute host', 'Tasks', 'Time limit']) {
    await expect(drawer.getByLabel(label, { exact: true })).toBeHidden()
  }
  await expect(actions.getByRole('button')).toHaveCount(3)
  await actions.getByRole('button', { name: 'Direct SSH', exact: true }).click()
  await expect(request).toContainText('Set up direct SSH compute')
  await actions.getByRole('button', { name: 'Slurm cluster', exact: true }).click()
  await expect(request).toContainText('Set up Slurm for this Case')
  await manualSettings(drawer).click()
  await drawer.getByLabel('Execution mode').selectOption('slurm')
  await expect(drawer.getByLabel('Tasks', { exact: true })).toBeVisible()
  await expect(drawer.getByLabel('Partition')).toBeVisible()

  await drawer.getByRole('button', { name: 'OpenFOAM', exact: true }).click()
  await expect(drawer.getByLabel('OpenFOAM installation')).toBeHidden()
  await expect(actions.getByRole('button')).toHaveCount(2)
  await actions.getByRole('button', { name: 'Use an installed version', exact: true }).click()
  await expect(request).toContainText('Find compatible OpenFOAM')
  await manualSettings(drawer).click()
  await drawer.getByLabel('OpenFOAM installation').selectOption('stock-2606')
  await expect(drawer.getByRole('checkbox', { name: 'Accept this RC-labelled installation' })).toBeVisible()
  await expect(drawer.getByRole('tab', { name: 'Capability packages' })).toBeVisible()
  await page.evaluate(() => { delete document.oai })
  await actions.getByRole('button', { name: 'Set up another installation', exact: true }).click()
  await expect(request).toContainText('Help locate or set up OpenFOAM')
  await drawer.getByRole('button', { name: 'Copy request', exact: true }).click()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(await request.textContent())

  const annotations = await page.evaluate(() => setupAnnotations)
  expect(annotations.map(row => row.label)).toEqual(['On this device', 'Direct SSH', 'Slurm cluster', 'Use an installed version'])
  for (const { options } of annotations) {
    expect(options.metadata).toMatchObject({ workspace_id: 'review', browser_origin: new URL(url).origin })
    expect(options.metadata.reference).toMatch(/^WB-[\w-]{22}$/)
  }
  await drawer.getByRole('button', { name: 'Workbench', exact: true }).click()
  await expect(actions).toHaveCount(0)
  await expect(drawer.getByRole('button', { name: 'Add local', exact: true })).toBeVisible()
  await expect(drawer.getByRole('button', { name: 'Add remote', exact: true })).toBeVisible()
  const captured = await page.evaluate(() => paletteFixture.events.filter(event => event[0] === 'recommendation'))
  expect(captured.map(event => [event[1].id, event[1].details.setup_choice])).toEqual([
    ['project_environment_files', 'local'], ['project_environment_compute', 'direct'], ['project_environment_compute', 'slurm'],
    ['project_environment_runtime', 'installed'], ['project_environment_runtime', 'other'],
  ])
  for (const [, reference, instruction] of captured) {
    expect(reference).toMatchObject({ case_id: 'fixture-a', input_revision: 'case-0', intent: 'recommendation' })
    expect(instruction).not.toContain('/draft/private-path')
  }
  expect(writes).toEqual([])
})

test('Solver palette browses installed programs without replacing the current Case physics', async ({ page }) => {
  await commonRoutes(page)
  await page.setViewportSize({ width: 1050, height: 540 })
  const writes = []
  page.on('request', req => { if (req.url().includes('/api/') && req.method() !== 'GET') writes.push(req.url()) })
  await page.route('**/api/solver/runtime-catalog?**', route => route.fulfill({ json: catalog() }))
  await page.goto(url)
  const palette = page.getByTestId('runtime-solver-palette')
  await expect(palette).toContainText('v2306')
  await expect(palette).toContainText('9 installed solver programs')
  await expect(page.getByRole('button', { name: 'Solver catalog', exact: true })).toBeHidden()
  await expect(solverShortcuts(page)).toHaveCount(0)
  await page.screenshot({ path: path.join(evidence, 'solver-palette-en-desktop.png'), fullPage: true })
  await expect(palette.getByRole('button', { name: 'rhoCentralFoam' })).toHaveCount(0)
  await palette.getByRole('button', { name: /Browse all solvers/ }).click()
  const dialog = page.getByRole('dialog', { name: 'Solver catalog', exact: true })
  await dialog.getByLabel('Search solvers', { exact: true }).fill('rhoCentral')
  await dialog.getByRole('button', { name: /rhoCentralFoam/ }).click()
  await expect(dialog.getByRole('region', { name: 'Solver details' })).toContainText('Full setup and run controls are not available for this solver')
  await expect(dialog.getByRole('button', { name: 'Open current Case setup' })).toHaveCount(0)
  await dialog.getByRole('button', { name: 'Choose an existing Case' }).click()
  expect(await page.evaluate(() => paletteFixture.events)).toEqual([['load']])
  expect(await page.evaluate(() => paletteFixture.workflow.solverConfig.application)).toBe('simpleFoam')
  expect(writes).toEqual([])
  await page.setViewportSize({ width: 1050, height: 900 })
  const current = palette.getByRole('button', { name: 'simpleFoam', exact: true })
  await expect(current).toBeVisible()
  await current.click()
  await page.getByRole('button', { name: 'Open current Case setup' }).click()
  expect(await page.evaluate(() => paletteFixture.events.at(-1)[1])).toMatchObject({ id: 'simplefoam', cell: 'Setup', bound: true })
  console.log('Solver palette evidence:', evidence)
})

test('Project keeps compact actions and shows configured solver names before environment binding', async ({ page }) => {
  await commonRoutes(page)
  await page.route('**/api/case/environment?**', route => route.fulfill({ json: { ...environment(), status: 'unbound', record: null } }))
  const writes = [], diagramReads = []
  let profileReads = 0
  page.on('request', req => {
    if (req.url().includes('/api/') && req.method() !== 'GET') writes.push(req.url())
    if (req.url().includes('/api/case/diagrams')) diagramReads.push(req.url())
  })
  await page.route('**/api/solver/runtime-catalog?**', route => route.fulfill({ json: {
    ...catalog(), status: 'unbound', runtime: null, solvers: [], catalog_revision: '',
  } }))
  await page.route('**/api/solver/list', route => { profileReads++; return route.fulfill({ json: { solvers:
    ['simpleFoam', 'pimpleFoam', 'interFoam', 'chtMultiRegionSimpleFoam', 'rhoPimpleFoam'].map(application => ({ application, available: true })),
  } }) })
  await page.goto(url)
  const palette = page.getByTestId('runtime-solver-palette')
  await expect(solverShortcuts(page)).toHaveText(['simpleFoam', 'pimpleFoam', 'interFoam', 'chtMultiRegionSimpleFoam', 'rhoPimpleFoam'])
  await expect(palette.getByRole('button', { name: 'Browse all solvers', exact: true })).toHaveCount(0)
  await expect(palette.locator('.catalog-summary')).toHaveCount(0)
  await expect(palette.getByRole('button', { name: 'Review environment', exact: true })).toHaveCount(0)
  await expect(palette.getByRole('button', { name: 'FOAM Analysis', exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Project help', exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Import CAD', exact: true })).toHaveCount(0)
  await expect(page.locator('.inspector-pane').getByTestId('project-diagrams')).toHaveCount(0)
  expect(diagramReads).toEqual([])
  const newSystem = page.locator('.palette-pane').getByRole('button', { name: 'New System', exact: true })
  const navBox = await page.getByRole('navigation', { name: 'Project Systems' }).boundingBox()
  const newBox = await newSystem.boundingBox()
  expect(newBox.y).toBeGreaterThanOrEqual(navBox.y + navBox.height)
  await expect(page.getByRole('button', { name: 'Refresh systems', exact: true })).toBeHidden()
  await newSystem.click()
  const manager = page.getByRole('dialog', { name: 'New System', exact: true })
  await expect(manager.getByRole('button', { name: 'Save systems', exact: true })).toBeDisabled()
  await manager.getByRole('button', { name: 'Refresh systems', exact: true }).click()
  await manager.getByRole('button', { name: 'Close', exact: true }).click()
  const project = page.locator('.canvas-toolbar .project-pill')
  await expect(project).toHaveText('Fixture A')
  await expect(page.locator('.schematic-topbar .project-pill')).toHaveCount(0)
  await project.click()
  await page.getByRole('button', { name: 'Open VS Code in Codex sidebar', exact: true }).click()
  expect(await page.evaluate(() => paletteFixture.events)).toEqual([['editor']])
  const dialog = await openSolverCatalog(page)
  await dialog.getByRole('button', { name: /rhoPimpleFoam/ }).click()
  await expect(dialog.getByRole('region', { name: 'Solver details' })).toContainText('server configuration')
  await expect(dialog.getByRole('region', { name: 'Solver details' })).not.toContainText('Program installed.')
  await dialog.getByRole('button', { name: 'Close', exact: true }).click()
  await page.screenshot({ path: path.join(evidence, 'compact-project-unbound.png'), fullPage: true })
  expect(await page.evaluate(() => paletteFixture.workflow.solverConfig.application)).toBe('simpleFoam')
  await page.evaluate(() => { paletteFixture.workflow.geometry = null; paletteFixture.workflow.solverConfig = {} })
  await expect.poll(() => profileReads).toBe(2)
  await expect(solverShortcuts(page)).toHaveText(['simpleFoam', 'pimpleFoam', 'interFoam', 'chtMultiRegionSimpleFoam', 'rhoPimpleFoam'])
  await expect(palette.getByRole('button', { name: 'simpleFoam', exact: true })).toHaveAttribute('draggable', 'false')
  expect(writes).toEqual([])
})

test('Saving the Project environment refreshes the solver palette from that exact binding', async ({ page }) => {
  await commonRoutes(page)
  let version = 'v2306'
  const calls = [], writes = []
  await page.route('**/api/solver/runtime-catalog?**', route => { calls.push(version); return route.fulfill({ json: catalog('/fixture/A', version, version === 'v2306' ? ['simpleFoam', 'icoFoam'] : ['simpleFoam', 'newVersionFoam']) }) })
  await page.route('**/api/case/environment/**', route => {
    const mode = new URL(route.request().url()).pathname.split('/').at(-1)
    writes.push(mode)
    if (mode === 'preview') return route.fulfill({ json: { binding: { id: 'stock-2606', version: 'v2606', release_channel: 'prerelease' }, packages: { capabilities: [], knowledge: [] }, case_revision: 'case-0', preview_hash: 'exact-review', scope: 'Metadata only' } })
    version = 'v2606'
    return route.fulfill({ json: environment(version) })
  })
  await page.goto(url)
  await expect(page.getByTestId('runtime-solver-palette')).toContainText('v2306')
  const drawer = await showRuntimeSettings(page)
  await page.getByLabel('OpenFOAM installation').selectOption('stock-2606')
  await page.getByRole('checkbox', { name: 'Accept this RC-labelled installation' }).check()
  await page.getByRole('button', { name: 'Preview binding', exact: true }).click()
  await page.getByRole('button', { name: 'Save environment binding', exact: true }).click()
  await drawer.getByRole('button', { name: 'Close', exact: true }).click()
  const palette = page.getByTestId('runtime-solver-palette')
  await expect(palette).toContainText('v2606 · RC')
  const dialog = await openSolverCatalog(page)
  await expect(dialog.getByRole('button', { name: /newVersionFoam/ })).toBeVisible()
  await expect(dialog.getByRole('button', { name: /icoFoam/ })).toHaveCount(0)
  expect(calls).toEqual(['v2306', 'v2606'])
  expect(writes).toEqual(['preview', 'save'])
  expect(await page.evaluate(() => paletteFixture.workflow.solverConfig.application)).toBe('simpleFoam')
  await page.screenshot({ path: path.join(evidence, 'saved-runtime-2606-en.png'), fullPage: true })
})

test('Solver palette rejects a late prior Case response and retains no installed list on failure', async ({ page }) => {
  await commonRoutes(page)
  let pending
  await page.route('**/api/solver/runtime-catalog?**', route => {
    const path = new URL(route.request().url()).searchParams.get('case_path')
    if (path === '/fixture/A') { pending = route; return }
    return route.fulfill({ json: catalog('/fixture/B', 'v2506', ['simpleFoam', 'BOnlyFoam']) })
  })
  await page.goto(url)
  await expect.poll(() => Boolean(pending)).toBe(true)
  await page.evaluate(() => { paletteFixture.workflow.geometry.case_path = '/fixture/B' })
  const palette = page.getByTestId('runtime-solver-palette')
  await expect(palette).toContainText('v2506')
  await pending.fulfill({ json: catalog('/fixture/A', 'v2306', ['simpleFoam', 'AOnlyFoam']) })
  const dialog = await openSolverCatalog(page)
  await expect(dialog.getByRole('button', { name: /BOnlyFoam/ })).toBeVisible()
  await expect(dialog.getByRole('button', { name: /AOnlyFoam/ })).toHaveCount(0)
  await page.route('**/api/solver/runtime-catalog?**', route => route.fulfill({ status: 503, json: { detail: 'Installation is offline' } }))
  await page.getByRole('button', { name: 'Refresh catalog', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('Installation is offline')
  await expect(page.getByRole('button', { name: /BOnlyFoam/ })).toHaveCount(0)
})

test('Solver catalog remains accessible in a Chinese narrow Project window', async ({ page }) => {
  await commonRoutes(page)
  await page.route('**/api/solver/runtime-catalog?**', route => route.fulfill({ json: catalog() }))
  await page.addInitScript(() => localStorage.setItem('ofw:ui-language:v1', 'zh-CN'))
  await page.setViewportSize({ width: 420, height: 860 })
  await page.goto(url)
  await page.getByRole('button', { name: '求解器目录', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '求解器目录', exact: true })
  await expect(dialog).toBeVisible()
  await dialog.getByLabel('搜索求解器', { exact: true }).fill('simple')
  await expect(dialog.getByRole('region', { name: '求解器详情' })).toContainText('当前')
  const box = await dialog.boundingBox()
  expect(box.width).toBeLessThanOrEqual(420)
  expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
  await page.screenshot({ path: path.join(evidence, 'solver-catalog-zh-narrow.png'), fullPage: true })
})

test('Solver palette accepts a canonical Case response with the exact requested alias', async ({ page }) => {
  await commonRoutes(page)
  await page.route('**/api/solver/runtime-catalog?**', route => {
    const requested = new URL(route.request().url()).searchParams.get('case_path')
    return route.fulfill({ json: { ...catalog('/fixture/A'), requested_case_path: requested } })
  })
  await page.goto(url)
  await page.evaluate(() => { paletteFixture.workflow.geometry.case_path = '/fixture/A/' })
  await expect(page.getByTestId('runtime-solver-palette')).toContainText('9 installed solver programs')
  await expect(page.getByTestId('runtime-solver-palette')).not.toContainText('unavailable')
})

test('Solver palette preserves custom solver System entries and their workspace navigation', async ({ page }) => {
  await commonRoutes(page)
  await page.route('**/api/solver/runtime-catalog?**', route => route.fulfill({ json: catalog() }))
  await page.route('**/api/systems/project?**', route => route.fulfill({ json: { project: {
    revision: 'systems-custom', input_revision: 'case-0', document: {
      schema_version: 1, hidden_systems: [], links: [], positions: {}, artifacts: [],
      plugins: [{ manifest: { id: 'external.solver', version: '1.0.0', name: 'External solver', category: 'solvers', icon: 'analysis', ports: [] } }],
      instances: [{ id: 'sys_custom', type_id: 'external.solver', title: 'Custom acoustics', values: {}, archived: false }],
    },
  } } }))
  await page.goto(url)
  const palette = page.getByRole('navigation', { name: 'Project Systems' })
  await expect(palette.getByRole('button', { name: 'Custom acoustics', exact: true })).toBeVisible()
  await palette.getByRole('button', { name: 'Custom acoustics', exact: true }).dblclick()
  expect(await page.evaluate(() => paletteFixture.events.at(-1)[1])).toMatchObject({ id: 'custom-system', instanceId: 'sys_custom', bound: true })
})

test('Project places discovered solvers and desktop CAD without changing the Case application', async ({ page }) => {
  await commonRoutes(page)
  const original = { schema_version: 1, hidden_systems: [], plugins: [], instances: [], links: [], positions: {}, artifacts: [] }
  let document = original
  await page.route('**/api/systems/project', async route => {
    expect(route.request().method()).toBe('PUT')
    document = route.request().postDataJSON().document
    await route.fulfill({ json: { document, revision: 'systems-1', input_revision: 'case-0' } })
  })
  await page.route('**/api/solver/runtime-catalog?**', route => route.fulfill({ json: catalog() }))
  await page.goto(url)
  const palette = page.getByTestId('runtime-solver-palette')
  const dialog = await openSolverCatalog(page)
  await dialog.getByRole('button', { name: /rhoCentralFoam/ }).click()
  await dialog.getByRole('button', { name: 'Add to schematic' }).click()
  await expect.poll(() => document.instances.length).toBe(1)
  await expect(solverShortcuts(page).first()).toHaveText('rhoCentralFoam')
  expect(document.instances[0]).toMatchObject({ title: 'rhoCentralFoam', values: { application: 'rhoCentralFoam', runtime: 'v2306' } })
  const placedSolver = page.locator('.schematic-canvas .system-card').filter({ hasText:'rhoCentralFoam' })
  await expect(placedSolver.locator('[data-stage]')).toHaveCount(6)
  expect(await placedSolver.locator('[data-stage]').evaluateAll(rows => rows.map(row => row.dataset.stage))).toEqual(['Plan','Geometry','Mesh','Setup','Solution','Results'])

  const canvas = page.locator('.schematic-canvas')
  const geometry = canvas.locator('[data-system="geometry"]')
  const initialPosition = await geometry.getAttribute('style')
  const nav = page.getByRole('navigation', { name: 'Project Systems' })
  await nav.getByRole('button', { name: 'Geometry', exact: true }).dragTo(canvas, { targetPosition: { x: 420, y: 230 } })
  await expect(geometry).not.toHaveAttribute('style', initialPosition)
  await expect(geometry).toHaveCount(1)
  await nav.getByRole('button', { name: 'External CAD', exact: true }).dragTo(canvas, { targetPosition: { x: 300, y: 300 } })
  await expect.poll(() => document.instances.length).toBe(2)
  expect(document.instances[1]).toMatchObject({ type_id: 'workbench.external-cad', host: 'desktop' })
  expect(document.plugins[1].manifest.parameters).toContainEqual({ name: 'cad_tool', label: 'CAD software', kind: 'string' })
  await expect(canvas.locator('.system-card').filter({ hasText: 'External CAD' })).toHaveCount(1)
  const cad = nav.getByRole('button', { name: 'External CAD', exact: true })
  await expect(cad).toHaveCount(1)
  const links = () => canvas.locator('.connection-path').evaluateAll(rows => rows.map(row => [row.dataset.source,row.dataset.target]))
  const before = await links()
  const originals = await canvas.locator('.system-card').evaluateAll(cards => cards.map(c=>[c.dataset.system,c.offsetLeft,c.offsetTop]))
  const first = canvas.locator('.system-card').filter({ hasText: 'External CAD' }).first()
  for (const count of [3,4]) {
    await expect(cad).toBeEnabled()
    await cad.dragTo(first, { targetPosition: {x: 65,y: 30} })
    await expect.poll(() => document.instances.length).toBe(count)
    await expect(canvas.locator('.system-card').filter({ hasText:'External CAD' })).toHaveCount(count-1)
    const last = canvas.locator('[data-system="' + document.instances.at(-1).id + '"]')
    expect(await last.evaluate(card => {
      const a = card.getBoundingClientRect()
      return [...card.parentElement.querySelectorAll('.system-card')].every(other => {
        if (other === card) return true
        const b = other.getBoundingClientRect()
        return a.left >= b.right || b.left >= a.right || a.top >= b.bottom || b.top >= a.bottom
      })
    })).toBe(true)
    expect(await links()).toEqual(before)
    for (const [id,x,y] of originals) {
      expect(await canvas.locator('[data-system="' + id + '"]').evaluate(c=>[c.offsetLeft,c.offsetTop])).toEqual([x,y])
    }
  }
  await cad.dragTo(nav.getByText('Geometry', {exact:true}).first())
  await expect(canvas.locator('.system-card').filter({ hasText:'External CAD' })).toHaveCount(3)
  expect(document.instances).toHaveLength(4)
  expect(await page.evaluate(() => paletteFixture.workflow.solverConfig.application)).toBe('simpleFoam')
})

test('Shortcuts use the available height and preserve full solver names in a narrow sidebar', async ({ page }) => {
  await commonRoutes(page)
  const longName = 'chtMultiRegionReactingTwoPhaseEulerFoam'
  await page.route('**/api/solver/runtime-catalog?**', route => route.fulfill({
    json: catalog('/fixture/A', 'v2306', ['simpleFoam', longName, ...Array.from({ length: 12 }, (_, i) => `extra${i}Foam`)]),
  }))
  await page.setViewportSize({ width: 820, height: 740 })
  await page.goto(url)
  const palette = page.getByTestId('runtime-solver-palette')
  const shortcuts = solverShortcuts(page)
  const more = palette.getByRole('button', { name: 'Browse all solvers', exact: true })
  const long = palette.getByRole('button', { name: longName, exact: true })
  await expect(long).toHaveAttribute('title', longName)
  await expect(more).toBeVisible()
  expect(await long.locator('span').evaluate(element =>
    element.scrollWidth > element.clientWidth && getComputedStyle(element).whiteSpace === 'nowrap')).toBe(true)
  expect((await long.boundingBox()).height).toBe((await shortcuts.first().boundingBox()).height)
  const count = await shortcuts.count()
  await more.click()
  const dialog = page.getByRole('dialog', { name: 'Solver catalog', exact: true })
  await expect(dialog.getByRole('button', { name: /^extra11Foam/ })).toBeVisible()
  await dialog.getByRole('button', { name: 'Close', exact: true }).click()
  await page.setViewportSize({ width: 820, height: 880 })
  await expect.poll(() => shortcuts.count()).toBeGreaterThan(count)
  await expect(more).toBeVisible()
  const reports = page.getByRole('region', { name: 'Reports & Results', exact: true })
  const footer = page.locator('.palette-pane').getByRole('button', { name: 'New System', exact: true })
  expect((await more.boundingBox()).y + (await more.boundingBox()).height).toBeLessThan((await reports.boundingBox()).y)
  expect((await reports.boundingBox()).y + (await reports.boundingBox()).height).toBeLessThan((await footer.boundingBox()).y)
  await page.setViewportSize({ width: 820, height: 1300 })
  await expect(shortcuts).toHaveCount(14)
  await expect(more).toHaveCount(0)
})

test('Recently used solvers reflect completed actions and stay scoped to an installation', async ({ page }) => {
  await commonRoutes(page)
  let version = 'v2306'
  const applications = ['simpleFoam', 'pimpleFoam', 'rhoCentralFoam']
  await page.route('**/api/solver/runtime-catalog?**', route => route.fulfill({
    json: catalog('/fixture/A', version, version === 'v2306' ? applications : ['simpleFoam', 'otherFoam']),
  }))
  await page.route('**/api/systems/project', route => route.fulfill({ json: {
    document: route.request().postDataJSON().document, revision: 'systems-1', input_revision: 'case-0',
  } }))
  await page.goto(url)
  const shortcuts = solverShortcuts(page)
  await expect(shortcuts.first()).toHaveText('simpleFoam')
  await shortcuts.getByText('rhoCentralFoam', { exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Solver catalog', exact: true })
  await dialog.getByRole('button', { name: 'Close', exact: true }).click()
  await expect(shortcuts.first()).toHaveText('simpleFoam')
  await shortcuts.getByText('rhoCentralFoam', { exact: true }).click()
  await dialog.getByRole('button', { name: 'Add to schematic', exact: true }).click()
  await expect(shortcuts.first()).toHaveText('rhoCentralFoam')
  await page.reload()
  await expect(shortcuts.first()).toHaveText('rhoCentralFoam')
  await page.evaluate(() => { paletteFixture.workspaceOpened = false })
  await shortcuts.getByText('simpleFoam', { exact: true }).click()
  await dialog.getByRole('button', { name: 'Open current Case setup', exact: true }).click()
  await expect(shortcuts.first()).toHaveText('rhoCentralFoam')

  version = 'v2606'
  await page.evaluate(() => { paletteFixture.evidence.revision = 'revision-2606' })
  await expect(shortcuts).toHaveText(['simpleFoam', 'otherFoam'])
  version = 'v2306'
  await page.evaluate(() => { paletteFixture.evidence.revision = 'revision-2306' })
  await expect(shortcuts.first()).toHaveText('rhoCentralFoam')
  await page.evaluate(() => { paletteFixture.workspaceOpened = true })
  await shortcuts.getByText('simpleFoam', { exact: true }).click()
  await dialog.getByRole('button', { name: 'Open current Case setup', exact: true }).click()
  await expect(shortcuts.first()).toHaveText('simpleFoam')
})

test('External same-Case environment saves refresh observed solvers and labels while retaining drafts', async ({ page }) => {
  await commonRoutes(page)
  let version = 'v2306', caseRevision = 'case-0', bindingRevision = 'binding-0'
  const catalogCalls = [], environmentCalls = [], writes = []
  let pendingCatalog, pendingEnvironment
  const savedEnvironment = () => ({ ...environment(version), revision: bindingRevision, case_revision: caseRevision })
  page.on('request', req => { if (req.url().includes('/api/') && req.method() !== 'GET') writes.push(req.url()) })
  await page.route('**/api/case/environment?**', route => {
    environmentCalls.push(caseRevision)
    const response = savedEnvironment()
    if (environmentCalls.length === 2) { pendingEnvironment = { route, response }; return }
    return route.fulfill({ json: response })
  })
  await page.route('**/api/solver/runtime-catalog?**', route => {
    catalogCalls.push(caseRevision)
    const response = catalog('/fixture/A', version, version === 'v2306' ? ['simpleFoam', 'OldVersionFoam'] : ['simpleFoam', 'NewVersionFoam'])
    if (catalogCalls.length === 2) { pendingCatalog = { route, response }; return }
    return route.fulfill({ json: response })
  })
  await page.goto(url)
  const palette = page.getByTestId('runtime-solver-palette')
  const environmentButton = page.getByTestId('deployment-summary').locator('[aria-label="Compute"]')
  await expect(palette).toContainText('v2306')
  const drawer = await showRuntimeSettings(page)
  await page.getByLabel('OpenFOAM installation').selectOption('stock-2606')
  await page.getByRole('checkbox', { name: 'Accept this RC-labelled installation' }).check()
  const draft = await page.evaluate(() => sessionStorage.getItem('ofw:project-environment:v1:' + encodeURIComponent('/fixture/A')))

  caseRevision = 'case-1'
  await page.evaluate(() => { paletteFixture.evidence = { case_path: '/fixture/A', revision: 'case-1' } })
  await expect.poll(() => Boolean(pendingCatalog && pendingEnvironment)).toBe(true)
  version = 'v2606'; bindingRevision = 'binding-1'; caseRevision = 'case-2'
  await page.evaluate(() => { paletteFixture.evidence = { case_path: '/fixture/A', revision: 'case-2' } })
  await expect(palette).toContainText('v2606 · RC')
  await expect(environmentButton).toContainText('v2606 · RC')
  const manager = drawer.getByRole('region', { name: 'Project environment and packages' })
  await expect(manager).toBeVisible()
  await expect(manager).toContainText('The saved environment changed elsewhere. Your draft is retained')
  await expect(page.getByLabel('OpenFOAM installation')).toHaveValue('stock-2606')
  await expect(page.getByRole('checkbox', { name: 'Accept this RC-labelled installation' })).toBeChecked()
  await expect(page.getByRole('button', { name: 'Preview binding', exact: true })).toBeDisabled()
  expect(await page.evaluate(() => sessionStorage.getItem('ofw:project-environment:v1:' + encodeURIComponent('/fixture/A')))).toBe(draft)

  await pendingCatalog.route.fulfill({ json: pendingCatalog.response })
  await pendingEnvironment.route.fulfill({ json: pendingEnvironment.response })
  await expect(palette).toContainText('v2606 · RC')
  await expect(environmentButton).toContainText('v2606 · RC')
  await page.getByRole('button', { name: 'Refresh saved state', exact: true }).click()
  await expect(manager).not.toContainText('The saved environment changed elsewhere')
  await expect(page.getByRole('button', { name: 'Preview binding', exact: true })).toBeEnabled()
  await expect(page.getByRole('checkbox', { name: 'Accept this RC-labelled installation' })).toBeChecked()

  caseRevision = 'case-3'
  await page.evaluate(() => { paletteFixture.evidence = { case_path: '/fixture/A', revision: 'case-3' } })
  await expect.poll(() => environmentCalls.length).toBe(5)
  await expect.poll(() => catalogCalls.length).toBe(4)
  await expect(manager).not.toContainText('The saved environment changed elsewhere')
  expect(await page.evaluate(() => sessionStorage.getItem('ofw:project-environment:v1:' + encodeURIComponent('/fixture/A')))).toBe(draft)
  await page.evaluate(async () => {
    paletteFixture.evidence = { case_path: '/fixture/A', revision: 'case-3', status: 'updated-poll' }
    await new Promise(requestAnimationFrame)
    paletteFixture.evidence = { ...paletteFixture.evidence, status: 'another-poll' }
    await new Promise(requestAnimationFrame)
  })
  expect(environmentCalls).toEqual(['case-0', 'case-1', 'case-2', 'case-2', 'case-3'])
  expect(catalogCalls).toEqual(['case-0', 'case-1', 'case-2', 'case-3'])
  expect(writes).toEqual([])
  await drawer.getByRole('button', { name: 'Close', exact: true }).click()
  await expect(environmentButton).toContainText('v2606 · RC')
  const dialog = await openSolverCatalog(page)
  await expect(dialog.getByRole('button', { name: /NewVersionFoam/ })).toBeVisible()
  await expect(dialog.getByRole('button', { name: /OldVersionFoam/ })).toHaveCount(0)
})

async function solverChangeRoutes(page, { lostResponse = false, holdApply = null } = {}) {
  await commonRoutes(page)
  const { solverPlanSystem, emptySystems } = await import('../src/lib/customSystems.js')
  let document = emptySystems(), revision = 'systems-0', observed = {}, frozen = null, applied = null
  const calls = { apply: 0, preview: 0, operations: 0 }
  await page.route('**/api/systems/project?**', route => route.fulfill({ json: { project:{ document, revision, input_revision:'case-0' } } }))
  await page.route('**/api/systems/solver-state?**', route => route.fulfill({ json:{ requested_case_path:new URL(route.request().url()).searchParams.get('case_path'), systems:observed } }))
  await page.route('**/api/solver/runtime-catalog?**', route => route.fulfill({ json:catalog() }))
  await page.route('**/api/systems/solver-options?**', route => route.fulfill({ json:{ project_revision:revision, input_revision:'case-0', source_case_path:'/fixture/A', source_revision:'case-0', source_application:'simpleFoam', source_version:'v2306', runtime_id:'stock-2306', runtime:{version:'v2306'}, runtimes:[{id:'stock-2306',version:'v2306'}], solvers:['simpleFoam','pimpleFoam','fireFoam'].map(application=>({application})) } }))
  await page.route('**/api/systems/solver-cases?**', route => route.fulfill({json:{cases:[]}}))
  await page.route('**/api/systems/solver-preview', route => {
    calls.preview++; const request = route.request().postDataJSON()
    frozen = {request, preview_hash:'preview-hash', destination:'/fixture/fire-target', target_version:'v2306', source_application:'simpleFoam', plan:{recipe:'target-setup-draft',copy_files:5,copy_bytes:1024,reasons:['Target thermal fields require configuration.'],retained:['Geometry and saved mesh'],rebuilt:['Target physical models'],excluded:['Original results'],required_review:['Pressure units and boundary conditions'],changes:[{path:'system/controlDict',after:'application fireFoam;'}]}}
    return route.fulfill({json:frozen})
  })
  await page.route('**/api/systems/solver-apply', async route => {
    calls.apply++; expect(route.request().postDataJSON()).toMatchObject({request_id:frozen.request.request_id,confirm:true})
    if (holdApply) await holdApply
    document = {...emptySystems(), plugins:[solverPlanSystem()], hidden_systems:['simplefoam'], instances:[{id:'sys_target',type_id:'workbench.solver-plan',title:'fireFoam',host:'server',values:{application:'fireFoam',runtime:'v2306'},archived:false}]}
    revision='systems-1'
    observed = {sys_target:{status:'bound',case_path:'/fixture/fire-target',application:'fireFoam',revision:'target-revision',stages:{Geometry:{key:'complete'},Setup:{key:'update'},Solution:{key:'waiting'},Results:{key:'waiting'}}}}
    applied={status:'applied',case_path:'/fixture/fire-target',instance_id:'sys_target'}
    return lostResponse ? route.abort('failed') : route.fulfill({json:applied})
  })
  await page.route('**/api/systems/solver-operation?**', route => { calls.operations++; expect(new URL(route.request().url()).searchParams.get('request_id')).toBe(frozen.request.request_id); return route.fulfill({json:applied}) })
  return calls
}
async function changeSolverDialog(page, keyboard = false) {
  await page.goto(url)
  const card = page.locator('.schematic-canvas [data-system="simplefoam"]')
  await expect(card).toBeVisible()
  if (keyboard) { await card.focus(); await page.keyboard.press('Shift+F10') }
  else await card.click({button:'right'})
  await page.getByRole('menuitem',{name:'Change solver…'}).click()
  const dialog=page.getByRole('dialog',{name:'Solver System',exact:true})
  await expect(dialog.getByRole('combobox',{name:'Target solver',exact:true})).toBeEnabled()
  await dialog.getByRole('combobox',{name:'Target solver',exact:true}).selectOption('fireFoam')
  await dialog.getByLabel('New Case name',{exact:true}).fill('fire-target')
  return dialog
}

test('Solver change previews independent target inputs and opens all stages on that target Case', async ({page}) => {
  const calls=await solverChangeRoutes(page)
  const dialog=await changeSolverDialog(page,true)
  await dialog.getByRole('button',{name:'Preview solver change',exact:true}).click()
  await expect(dialog).toContainText('Target thermal fields require configuration.')
  const apply=dialog.getByRole('button',{name:'Create Case and switch card',exact:true})
  await expect(apply).toBeDisabled()
  expect(calls.apply).toBe(0)
  await dialog.getByLabel('End time (s)',{exact:true}).fill('2')
  await expect(apply).toHaveCount(0)
  await dialog.getByRole('button',{name:'Preview solver change',exact:true}).click()
  await dialog.getByRole('checkbox',{name:/I reviewed this plan/}).check()
  await dialog.getByRole('button',{name:'Create Case and switch card',exact:true}).click()
  await expect(dialog.getByRole('navigation').getByRole('button',{name:'Mesh',exact:true})).toBeVisible()
  await dialog.getByRole('navigation').getByRole('button',{name:'Mesh',exact:true}).click()
  await expect.poll(()=>page.evaluate(()=>paletteFixture.events.filter(e=>e[0]==='workspace').at(-1)?.[1])).toMatchObject({cell:'Mesh',targetCasePath:'/fixture/fire-target',id:'firefoam'})
  const card=page.locator('.schematic-canvas [data-system="sys_target"]')
  await expect(card.locator('[data-stage]')).toHaveCount(6)
  await expect(card.locator('[data-stage="Results"]')).toHaveAttribute('data-state','waiting')
  expect(calls).toMatchObject({apply:1,preview:2})
  expect(await page.evaluate(()=>paletteFixture.workflow.solverConfig.application)).toBe('simpleFoam')
})

test('Solver change lost response checks the original request without creating another target', async ({page}) => {
  const calls=await solverChangeRoutes(page,{lostResponse:true})
  const dialog=await changeSolverDialog(page)
  await dialog.getByRole('button',{name:'Preview solver change',exact:true}).click()
  await dialog.getByRole('checkbox',{name:/I reviewed this plan/}).check()
  await dialog.getByRole('button',{name:'Create Case and switch card',exact:true}).click()
  await expect(dialog.getByRole('alert')).toContainText('Check the original request')
  await expect(dialog.getByRole('button',{name:'Create Case and switch card',exact:true})).toHaveCount(0)
  await dialog.getByRole('button',{name:'Check original request',exact:true}).click()
  await expect(dialog).toContainText('/fixture/fire-target')
  await expect(dialog.getByRole('button',{name:'Mesh',exact:true})).toBeVisible()
  expect(calls).toMatchObject({apply:1,operations:1})
})

test('Solver change discards a late apply response after the Project switches Case', async ({page}) => {
  let release; const holdApply=new Promise(resolve=>{release=resolve})
  const calls=await solverChangeRoutes(page,{holdApply})
  const dialog=await changeSolverDialog(page)
  await dialog.getByRole('button',{name:'Preview solver change',exact:true}).click()
  await dialog.getByRole('checkbox',{name:/I reviewed this plan/}).check()
  await dialog.getByRole('button',{name:'Create Case and switch card',exact:true}).click()
  await expect.poll(()=>calls.apply).toBe(1)
  await page.evaluate(()=>{ paletteFixture.workflow.geometry.case_path='/fixture/B'; paletteFixture.evidence={case_path:'/fixture/B',revision:'case-B'} })
  release()
  await expect(dialog).toBeHidden()
  expect(await page.evaluate(()=>paletteFixture.events)).toEqual([])
  expect(await page.evaluate(()=>JSON.parse(sessionStorage.getItem('ofw:solver-change:'+encodeURIComponent('/fixture/A')+':simplefoam')).case_path)).toBe('/fixture/A')
})

test('Solver runtime failure clears old choices and retains draft controls until an explicit retry', async ({page}) => {
  const calls = await solverChangeRoutes(page)
  let available = false
  await page.route('**/api/systems/solver-options?**', route => {
    const runtime = new URL(route.request().url()).searchParams.get('runtime_id') || 'stock-2306'
    if (runtime === 'stock-2606' && !available) return route.fulfill({status:503,json:{detail:'Selected installation unavailable'}})
    return route.fulfill({json:{project_revision:'systems-0',input_revision:'case-0',source_case_path:'/fixture/A',source_application:'simpleFoam',source_version:'v2306',runtime_id:runtime,runtime:{version:runtime==='stock-2606'?'v2606':'v2306',release_channel:runtime==='stock-2606'?'prerelease':'unclassified'},runtimes:[{id:'stock-2306',version:'v2306'},{id:'stock-2606',version:'v2606'}],solvers:[{application:'simpleFoam'},{application:'fireFoam'}]}})
  })
  const dialog = await changeSolverDialog(page)
  await dialog.getByLabel('End time (s)',{exact:true}).fill('3')
  await dialog.getByRole('combobox',{name:'Target environment',exact:true}).selectOption('stock-2606')
  await expect(dialog.getByRole('alert')).toContainText('Selected installation unavailable')
  await expect(dialog.getByRole('combobox',{name:'Target solver',exact:true}).locator('option')).toHaveCount(0)
  await expect(dialog.getByRole('button',{name:'Preview solver change',exact:true})).toBeDisabled()
  await expect(dialog.getByLabel('New Case name',{exact:true})).toHaveValue('fire-target')
  await expect(dialog.getByLabel('End time (s)',{exact:true})).toHaveValue('3')
  available = true
  await dialog.getByRole('button',{name:'Retry environment',exact:true}).click()
  await expect(dialog.getByRole('combobox',{name:'Target solver',exact:true})).toHaveValue('fireFoam')
  await expect(dialog.getByRole('checkbox',{name:/RC/})).not.toBeChecked()
  await expect(dialog.getByLabel('New Case name',{exact:true})).toHaveValue('fire-target')
  await expect(dialog.getByLabel('End time (s)',{exact:true})).toHaveValue('3')
  await dialog.getByRole('checkbox',{name:/RC/}).check()
  await dialog.getByRole('button',{name:'Preview solver change',exact:true}).click()
  await expect(dialog).toContainText('Target thermal fields require configuration.')
  expect(calls).toMatchObject({apply:0,preview:1})
})

test('Bound solver cards poll active target tasks to completion without starting computation', async ({page}) => {
  await commonRoutes(page)
  const {solverPlanSystem,emptySystems} = await import('../src/lib/customSystems.js')
  const document = {...emptySystems(),plugins:[solverPlanSystem()],instances:[{id:'sys_target',type_id:'workbench.solver-plan',title:'pimpleFoam',host:'server',values:{application:'pimpleFoam'},archived:false}]}
  await page.route('**/api/systems/project?**',route=>route.fulfill({json:{project:{document,revision:'systems-0',input_revision:'case-0'}}}))
  await page.route('**/api/solver/runtime-catalog?**',route=>route.fulfill({json:catalog()}))
  let reads = 0
  const writes = []
  page.on('request',request=>{if(request.url().includes('/api/')&&request.method()!=='GET')writes.push(request.url())})
  await page.route('**/api/systems/solver-state?**',route=>{
    const done = ++reads > 1
    return route.fulfill({json:{requested_case_path:'/fixture/A',systems:{sys_target:{status:'bound',case_path:'/fixture/target',application:'pimpleFoam',native_task:{status:done?'done':'running',blocking:!done},stages:{Solution:{key:done?'complete':'update'},Results:{key:done?'complete':'waiting'}}}}}})
  })
  await page.goto(url)
  const card = page.locator('.schematic-canvas [data-system="sys_target"]')
  await expect(card.locator('[data-stage="Solution"]')).toHaveAttribute('data-state','update')
  await expect(card.locator('[data-stage="Results"]')).toHaveAttribute('data-state','complete',{timeout:7000})
  expect(reads).toBe(2); expect(writes).toEqual([])
})

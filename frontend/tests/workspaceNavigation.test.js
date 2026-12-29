import test from 'node:test'
import assert from 'node:assert/strict'
import { useWorkspaceNavigation, workspaceTabUrl, workspaceTabName, openWorkspaceTab, initializeWorkspacePage } from '../src/lib/workspaceNavigation.js'

test('the shell opens Project by default and preserves the standalone Studio deep link', () => {
  assert.equal(useWorkspaceNavigation().schematicMode.value, true)
  const studio = useWorkspaceNavigation({ query: '?geometry-studio=1&case_path=%2Fcases%2Fa' })
  assert.equal(studio.geometryStudioStandalone, true)
  assert.equal(studio.geometryStudioQuery.get('case_path'), '/cases/a')
  studio.caseLoaded()
  assert.equal(studio.schematicMode.value, false)
})

test('passive Case synchronization never chooses a workspace; explicit navigation does', async () => {
  let resized = 0
  const navigation = useWorkspaceNavigation({ resize: () => resized++ })
  navigation.caseLoaded({ preserveUi: true })
  assert.equal(navigation.schematicMode.value, true)
  await navigation.openSystem({ bound: true, cell: 'Setup' })
  assert.equal(navigation.currentNode.value, 'solver_select')
  assert.equal(navigation.schematicMode.value, false)
  assert.equal(resized, 1)
  navigation.caseLoaded({ destination: 'project' })
  assert.equal(navigation.schematicMode.value, true)
})

test('browsing templates retains workspace selection and opens no Case', async () => {
  const navigation = useWorkspaceNavigation()
  await navigation.showWorkspace('geom_params')
  navigation.openTemplates()
  navigation.closeTemplates()
  assert.equal(navigation.currentNode.value, 'geom_params')
  assert.equal(navigation.schematicMode.value, false)
  navigation.openSystem({ bound: false })
  assert.equal(navigation.templatesOpen.value, true)
})

test('opening the Geometry component without a cell selects geometry properties', async () => {
  const navigation = useWorkspaceNavigation()
  await navigation.openSystem({ bound: true, id: 'geometry' })
  assert.equal(navigation.currentNode.value, 'geom_params')
})

test('Report Plots and parameter rows enter existing results or parameter workspaces', async () => {
  const navigation = useWorkspaceNavigation()
  await navigation.openSystem({ bound: true, id: 'report', cell: 'Plots' })
  assert.equal(navigation.currentNode.value, 'results_quantities')
  await navigation.openSystem({ bound: true, id: 'parameters', cell: 'Parameters' })
  assert.equal(navigation.currentNode.value, 'geom_params')
})

test('workspace links keep the saved Case and target without inheriting Studio or task binding', async () => {
  const href = 'http://127.0.0.1:5177/?geometry-studio=1&operation=old#workbench-session=parent-task'
  const url = new URL(workspaceTabUrl(href, '/cases/Case A+#', { id: 'firefoam', bound: true, cell: 'Setup' }))
  assert.equal(url.hash, '#cell=Setup')
  assert.equal(url.searchParams.has('geometry-studio'), false)
  assert.equal(url.searchParams.has('operation'), false)
  const child = useWorkspaceNavigation({ query: url.search, hash: url.hash })
  assert.equal(child.schematicMode.value, false)
  assert.equal(child.workspaceEntry.casePath, '/cases/Case A+#')
  await child.openSystem(child.workspaceEntry.system)
  assert.equal(child.currentNode.value, 'solver_select')
  assert.equal(useWorkspaceNavigation().schematicMode.value, true)
  assert.equal(workspaceTabUrl(href, '/cases/a', { id: 'simplefoam', bound: false }), null)
  assert.equal(workspaceTabUrl(href, '', { id: 'geometry', bound: true }), null)
  assert.equal(useWorkspaceNavigation({ query: '?workspace=unknown&case_path=/cases/a' }).workspaceEntry, null)
  assert.equal(useWorkspaceNavigation({ query: '?workspace=firefoam' }).schematicMode.value, true)
})

test('solver stages share a named tab while Cases, servers and file viewers remain separate', () => {
  const href = 'http://127.0.0.1:5177/'
  const system = { id: 'simplefoam', bound: true, cell: 'Geometry' }
  const name = workspaceTabName(href, '/cases/a', system)
  assert.equal(name, workspaceTabName(href, '/cases/a', { ...system, cell: 'Mesh' }))
  assert.notEqual(name, workspaceTabName(href, '/cases/b', system))
  assert.notEqual(name, workspaceTabName('http://127.0.0.1:5178/', '/cases/a', system))
  const files = { id: 'report', bound: true, cell: 'Reports' }
  assert.equal(workspaceTabName(href, '/cases/a', files), workspaceTabName(href, '/cases/a', { ...files, cell: 'History' }))
  assert.notEqual(workspaceTabName(href, '/cases/a', files), workspaceTabName(href, '/cases/a', { ...files, cell: 'Plots' }))
})

test('fresh workspace storage is isolated without severing the opener or clearing a reused page', () => {
  function page(href, id, values = []) {
    const storage = new Map(values)
    return { location: { href }, crypto: { randomUUID: () => id }, sessionStorage: {
      getItem: key => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value), clear: () => storage.clear(),
    }, storage }
  }
  const parent = page('http://localhost:5177/', 'parent', [['draft', 'parent draft']])
  const child = { opener: parent, focus: () => {} }
  let opened
  parent.open = (url, name) => { opened = url; assert.match(name, /simplefoam$/); return child }
  assert.equal(openWorkspaceTab(parent, '/cases/a', { id: 'simplefoam', bound: true, cell: 'Mesh' }), true)
  const fresh = page(opened, 'child', parent.storage)
  assert.equal(initializeWorkspacePage(fresh), 'child')
  assert.equal(fresh.sessionStorage.getItem('draft'), null)
  assert.equal(parent.sessionStorage.getItem('draft'), 'parent draft')
  assert.equal(child.opener, parent)
  fresh.sessionStorage.setItem('draft', 'child draft')
  assert.equal(initializeWorkspacePage(fresh), 'child')
  assert.equal(fresh.sessionStorage.getItem('draft'), 'child draft')
  assert.equal(initializeWorkspacePage(page(opened, 'existing', [['draft', 'older tab draft']])), 'existing')
})

test('the practice entry opens an empty workspace without taking over another project', () => {
  const open = query => useWorkspaceNavigation({ query }).schematicMode.value
  assert.equal(open('?practice=pool-fire-2d'), false)
  assert.equal(open('?practice=unknown'), true)
  assert.equal(open('?practice=pool-fire-2d&project_case=kept'), true)
  assert.equal(open('?practice=pool-fire-2d&case_path=kept'), true)
})

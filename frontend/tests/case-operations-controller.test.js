import assert from 'node:assert/strict'
import { reactive, ref } from 'vue'
import { test } from 'node:test'
import { useCaseOperationsController } from '../src/lib/caseOperationsController.js'

function makeController(overrides = {}) {
  const workflow = reactive({
    caseName: 'demo',
    geometry: { case_path: '/cases/demo' },
  })
  const caseMessage = ref('')
  const unsavedSources = ref([{ path: 'system/controlDict' }])
  const calls = []
  const downloads = []
  const clipboard = []
  const axios = {
    get: async (url, config) => {
      calls.push({ method: 'get', url, config })
      if (url.includes('/binding')) return { data: { case_path: '/cases/demo', revision: 'rev-1', workflow: { caseName: 'demo' } } }
      return { data: { status: 'service_reachable', case_path: '/cases/demo', case_name: 'demo', browser_origin: 'https://editor.example' } }
    },
    post: async (url, payload, config) => {
      calls.push({ method: 'post', url, payload, config })
      if (url.includes('/export')) return { data: 'archive', headers: { 'x-prepfoam-files': '12', 'x-prepfoam-rawbytes': '2000000' } }
      if (url.includes('/save_server')) return { data: { archive_name: 'demo.viscfd.zip', archive_bytes: 3000000 } }
      return { data: { opened: false, case_path: '/cases/demo', message: 'Copy path' } }
    },
  }
  const controller = useCaseOperationsController({
    workflow,
    workflowSnapshot: () => ({ caseName: workflow.caseName }),
    unsavedSources,
    axios,
    caseMessage,
    pickError: error => error.message,
    downloadBlob: (blob, filename) => downloads.push({ blob, filename }),
    clipboardWriteText: async value => clipboard.push(value),
    ...overrides,
  })
  return { controller, workflow, caseMessage, calls, downloads, clipboard }
}

test('case operations export a verified saved snapshot and preserves unsaved warning', async () => {
  const { controller, caseMessage, calls, downloads } = makeController()
  controller.exportIncludeResults.value = false
  await controller.exportCase('local')
  assert.equal(calls[0].url, '/api/codex-bridge/binding')
  assert.equal(calls[1].payload.include_vtk, false)
  assert.equal(calls[1].payload.include_time_dirs, false)
  assert.equal(downloads[0].filename, 'demo_setup.viscfd.zip')
  assert.match(caseMessage.value, /browser edits remain unsaved/)
  assert.equal(controller.exportBusy.value, false)
})

test('case operations can create a server archive without changing revision', async () => {
  const { controller, caseMessage, calls } = makeController()
  await controller.exportCase('server')
  assert.equal(calls[1].url, '/api/case/save_server')
  assert.match(caseMessage.value, /Archive created/)
})

test('case operations open folder or copy the server path', async () => {
  const { controller, caseMessage, clipboard, calls } = makeController()
  await controller.openCaseFolder()
  assert.equal(calls[0].url, '/api/case/open_folder')
  assert.deepEqual(clipboard, ['/cases/demo'])
  assert.match(caseMessage.value, /server path copied/)
  assert.equal(controller.openFolderBusy.value, false)
})

test('case operations reveal the current Case through the host bridge when available', async () => {
  const messages = []
  const { controller, caseMessage } = makeController({
    isVsCodeMode: true,
    postHostMessage: message => messages.push(message),
  })
  controller.revealCaseFolder()
  assert.deepEqual(messages, [{ type: 'prepfoam:reveal-case' }])
  assert.match(caseMessage.value, /revealed workspace case/)
})

test('a concrete source redirects the existing Case IDE tab and reports the loaded revision', async () => {
  let focused = 0
  const tab = { location: { href: 'https://editor.example/?folder=%2Fcases%2Fdemo' }, focus: () => focused++ }
  const { controller } = makeController({ openWindow: (_url, name) => {
    assert.equal(name, 'ofw-editor-/cases/demo')
    return tab
  } })
  const source = { initialPath: 'system/blockMeshDict', context: 'mesh' }
  const baseline = await new Promise(resolve => controller.openCodeEditor({
    ...source,
    onOpened: resolve,
    readSource: async request => {
      assert.deepEqual(request, { case_path: '/cases/demo', relative_path: source.initialPath, context: source.context })
      return { editable: true, relative_path: source.initialPath, revision: 'mesh-revision' }
    },
  }))
  assert.equal(focused, 1)
  assert.equal(baseline.revision, 'mesh-revision')
  const url = new URL(tab.location.href)
  assert.deepEqual(JSON.parse(url.searchParams.get('payload')), [
    ['openFile', 'vscode-remote://editor.example/cases/demo/system/blockMeshDict'],
  ])
  const existing = tab.location.href
  await controller.openCodeEditor({ ...source, readSource: async () => ({ editable: false }) })
  assert.equal(tab.location.href, existing)
})

test('opening the same controlDict twice focuses the cross-origin editor without reloading its buffer', async () => {
  let navigations = 0, focused = 0
  const tab = { focus: () => focused++, location: {
    get href() { throw new Error('cross-origin frame') },
    set href(value) { assert.match(decodeURIComponent(value), /system\/controlDict/); navigations++ },
  } }
  const { controller } = makeController({ openWindow: () => tab })
  const initialPath = 'system/controlDict'
  const request = { initialPath, context:'numerics', readSource: async () => ({
    editable: true, relative_path:initialPath, revision:'saved',
  }) }
  await controller.openCodeEditor(request)
  await controller.openCodeEditor(request)
  assert.equal(navigations, 1)
  assert.equal(focused, 2)
})

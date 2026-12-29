import assert from 'node:assert/strict'
import { test } from 'node:test'
import { caseLoadReason, createCaseLoader } from '../src/lib/caseLoader.js'

test('Case load shows the diagnostic without leaking paths or serializing objects', () => {
  const reason = detail => caseLoadReason({ response: { data: { detail } } })
  assert.equal(reason({ stage: 'parse', msg: 'Check blockMeshDict.' }), 'Check blockMeshDict.')
  assert.equal(reason([{ msg: 'Invalid name' }]), 'Invalid name')
  assert.equal(reason('No saved Case'), 'No saved Case')
  assert.equal(caseLoadReason(new Error('Network Error')), 'Network Error')
  for (const value of [{ path: '/home/test' }, { msg: 'Missing /home/test' }, 'G:\\test', '{"path":"hidden"}']) {
    assert.equal(reason(value), 'Check the selected Case and its input files.')
  }
})

function makeLoader() {
  const workflow = { caseName: '', geometry: null }
  const refs = {
    caseLoading: { value: true },
    caseDetails: { value: null },
    workflowDirty: { value: true },
    workflowDirtyKeys: { value: ['geometry'] },
    currentNode: { value: 'solver_select' },
    caseMessage: { value: 'loading' },
  }
  let activePath = ''
  let generation = 0
  const pending = []
  const events = []
  const gate = {
    get generation() { return generation },
    begin(path) {
      activePath = path
      generation += 1
      return { caseKey: path, generation }
    },
    capture(path) {
      return { caseKey: path, generation }
    },
    accepts(token, path) {
      return token.caseKey === activePath && token.caseKey === path && token.generation === generation
    },
  }
  const api = {
    post: (url, payload) => new Promise(resolve => pending.push({
      path: payload.case_path,
      resolve: () => resolve({
        data: {
          case_name: payload.case_path.split('/').pop(),
          workflow_patch: { geometry: { case_path: payload.case_path } },
          has_mesh: false,
          bytes_on_disk: 10,
          metadata_source: 'test',
          schema_version: 1,
          compatibility: 'current',
          has_results: false,
          n_time_dirs: 0,
        },
      }),
    })),
  }
  const loader = createCaseLoader({
    api,
    workflow,
    caseGate: gate,
    caseSession: {
      captureCaseLoadEvidence: token => token,
      onCaseLoadEvidence: data => events.push(['evidence', data.case_name]),
    },
    ...refs,
    connectionRef: { value: { selectCase: async path => events.push(['select', path]) } },
    cancelPendingWorkflowCheckpoint: () => events.push(['cancel']),
    beginCaseTransition: path => gate.begin(path),
    finishCaseTransition: token => {
      refs.caseLoading.value = false
      return gate.accepts(token, token.caseKey)
    },
    canonicalCasePath: value => value,
    emptyWorkflow: caseName => ({ caseName, geometry: null }),
    restoreWorkflowSnapshot: snapshot => {
      for (const key of Object.keys(workflow)) delete workflow[key]
      Object.assign(workflow, snapshot)
    },
    clearWorkflowState: () => events.push(['clear']),
    initialNodeForWorkflow: () => 'geom_params',
    invalidateCaseAssets: path => events.push(['invalidate', path]),
  })
  return { loader, pending, workflow, refs, events, gate }
}

test('case loader ignores a slower previous Case response', async () => {
  const { loader, pending, workflow, refs } = makeLoader()
  const first = loader.loadServerCase('/cases/first')
  await new Promise(resolve => setImmediate(resolve))
  const second = loader.loadServerCase('/cases/second')
  await new Promise(resolve => setImmediate(resolve))
  pending.find(item => item.path === '/cases/first').resolve()
  assert.equal(await first, null)
  pending.find(item => item.path === '/cases/second').resolve()
  const loaded = await second
  assert.equal(loaded.case_name, 'second')
  assert.equal(workflow.geometry.case_path, '/cases/second')
  assert.equal(refs.currentNode.value, 'geom_params')
  assert.equal(refs.workflowDirty.value, false)
})

test('case loader preserves selection and refreshes details on preserveUi load', async () => {
  const { loader, pending, workflow, refs, events, gate } = makeLoader()
  refs.currentNode.value = 'run_execution'
  gate.begin('/cases/demo')
  const task = loader.loadServerCase('/cases/demo', { preserveUi: true })
  await new Promise(resolve => setImmediate(resolve))
  pending[0].resolve()
  await task
  assert.equal(refs.currentNode.value, 'run_execution')
  assert.equal(refs.caseDetails.value.metadata_source, 'test')
  assert.equal(workflow.geometry.case_path, '/cases/demo')
  assert.ok(events.some(event => event[0] === 'evidence'))
})

test('case loader activates the requested workspace directly on a deep link', async () => {
  const { loader, pending, refs } = makeLoader()
  const task = loader.loadServerCase('/cases/demo', { initialNode: 'mesh_overview' })
  await new Promise(resolve => setImmediate(resolve))
  pending[0].resolve()
  await task
  assert.equal(refs.currentNode.value, 'mesh_overview')
})

test('background reload cannot replace edits made while the Case snapshot was loading', async () => {
  const { loader, pending, workflow, refs, events, gate } = makeLoader()
  workflow.caseName = 'local draft'
  gate.begin('/cases/demo')
  let clean = true
  const task = loader.loadServerCase('/cases/demo', { preserveUi: true, canApply: () => clean })
  await new Promise(resolve => setImmediate(resolve))
  clean = false; pending[0].resolve()
  assert.equal(await task, null)
  assert.equal(workflow.caseName, 'local draft')
  assert.equal(refs.workflowDirty.value, true)
  assert.equal(refs.caseDetails.value, null)
  assert.ok(!events.some(event => event[0] === 'evidence'))
})

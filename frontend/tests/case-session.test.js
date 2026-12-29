import test from 'node:test'
import assert from 'node:assert/strict'
import { effectScope, nextTick } from 'vue'
import { useCaseSession } from '../src/lib/caseSession.js'
import { caseSessionView } from '../src/utils/caseSessionView.js'
import { boxConfiguration, starterBoxForm } from '../src/utils/nativeBoxSetup.js'
import { makeWorkflowDraft, workflowDraftKey, workflowDraftValues } from '../src/utils/workflowDraft.js'

const copy = value => JSON.parse(JSON.stringify(value))
const deferred = () => { let resolve; const promise = new Promise(done => { resolve = done }); return { promise, resolve } }
const revision = 'a'.repeat(64), savedRevision = 'b'.repeat(64)
function fixture() {
  const storage = new Map(), calls = [], rows = new Map(), hooks = {}
  let message = ''
  const api = {
    async get(url) { calls.push(['get', url]); return { data: copy(rows.get(url.split('/').at(-1))) } },
    async post(url, body) {
      calls.push(['post', url, copy(body)])
      if (body.preview) { if (hooks.preview) await hooks.preview(body); return { data: { preview_id: 'preview', changes: [] } } }
      if (hooks.apply) await hooks.apply(body)
      const row = rows.get(body.case_id)
      const configuration = copy(body.action.configuration)
      row.revision = savedRevision
      row.configuration.configuration = configuration
      row.configuration.preparation = { status: 'not_prepared' }
      if (configuration.field_output) row.workflow.snapshots = { enabled: configuration.field_output.enabled, interval: configuration.field_output.interval_steps }
      row.workflow.runExecution = configuration.run_execution || copy(session.workflow.runExecution)
      return { data: { status: 'applied', revision: savedRevision } }
    },
  }
  const scope = effectScope()
  const session = scope.run(() => useCaseSession({ api,
    storage: { getItem: key => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value), removeItem: key => storage.delete(key) },
    checkpointWorkflow: async () => ({ status: 'failed' }), pickError: error => error.message,
    get message() { return message }, set message(value) { message = value },
  }))
  function select(id = 'A') {
    const path = '/synthetic/' + id
    const token = session.beginCaseTransition(path)
    session.workflow.geometry = { case_path: path }
    session.workflow.configurationDraft = boxConfiguration({ ...starterBoxForm(), profile: 'pimpleFoam-v2206' })
    session.workflow.snapshots = { enabled: false, interval: 100 }
    session.workflow.solverConfig = null
    session.finishCaseTransition(token, path)
    const row = { case_id: id, case_path: path, workspace_id: 'synthetic-workspace', revision,
      configuration: { configuration: copy(session.workflow.configurationDraft), preparation: { status: 'not_prepared' } },
      workflow: copy(session.workflowSnapshot()), case_status: { has_mesh: true, inspection_status: 'current' } }
    rows.set(id, row); session.onCaseEvidence(copy(row), token)
    return token
  }
  function edit(interval = 2) {
    session.workflow.snapshots = { enabled: true, interval }
    session.workflowDirty.value = true; session.workflowDirtyKeys.value = ['snapshots']; session.persistWorkflowRecovery()
  }
  return { session, scope, storage, calls, rows, hooks, select, edit, message: () => message }
}

test('external geometry keeps draft values, invalidates mesh evidence and blocks stale Case save', async () => {
  const f = fixture(); f.select(); f.edit(7)
  f.session.workflow.geometry.params = { studio_revision: 'r000001' }
  f.session.noteGeometryRevision({ casePath: '/synthetic/A', revision: 'r000002' })
  assert.equal(f.session.workflow.snapshots.interval, 7)
  assert.equal(f.session.sessionView.value.draft.conflict, true)
  assert.equal(f.session.sessionView.value.evidence.inspectionStatus, 'stale')
  assert.equal(f.session.sessionView.value.evidence.caseStatus.has_mesh, true)
  assert.equal(f.session.sessionView.value.evidence.caseStatus.mesh_synchronization, 'stale')
  await f.session.saveCase()
  assert.match(f.session.saveError.value, /Geometry changed/)
  assert.equal(f.calls.length, 0)
  f.session.acknowledgeGeometryRevision({ casePath: '/synthetic/A', revision: 'r000002' })
  assert.ok(f.session.geometryRevisionReview.value)
  f.session.workflow.geometry.params.studio_revision = 'r000002'
  f.session.acknowledgeGeometryRevision({ casePath: '/synthetic/A', revision: 'r000002' })
  assert.equal(f.session.geometryRevisionReview.value, null)
  f.scope.stop()
})

test('session projection separates saved/native evidence from local drafts and Check never checks drafts', () => {
  const f = fixture(); f.select(); f.edit()
  const view = f.session.sessionView.value
  assert.equal(view.identity.caseId, 'A'); assert.equal(view.evidence.revision, revision)
  assert.equal(view.draft.dirty, true); assert.equal(view.evidence.draftChecked, false); assert.equal(view.evidence.qualifiedToRun, false)
  assert.equal(view.saved.workflow.snapshots.interval, 100); assert.equal(f.session.workflow.snapshots.interval, 2)
  assert.equal(view.evidence.caseStatus.has_mesh, true)
  const unmatched = caseSessionView({ workflow: f.session.workflow, saved: { case_path: '/synthetic/B' }, generation: 9 })
  assert.equal(unmatched.saved, null); assert.equal(unmatched.identity.caseId, '')
  assert.equal(unmatched.evidence.source, 'unverified-workflow-observation')
  f.scope.stop()
})

test('same-Case snapshot hydration keeps saved identity, generation and dirty/conflict evidence', () => {
  const f = fixture(); const token = f.select(); f.edit()
  f.session.sourceDraft.value = true; f.session.configurationDirty.value = true; f.session.configurationConflict.value = true
  const snapshot = copy(f.session.workflow)
  for (const key of Object.keys(f.session.workflow)) delete f.session.workflow[key]
  Object.assign(f.session.workflow, snapshot)
  assert.equal(f.session.caseGate.accepts(token), true)
  assert.equal(f.session.savedCaseEvidence.value.case_id, 'A')
  assert.equal(f.session.sourceDraft.value, true); assert.equal(f.session.configurationDirty.value, true)
  assert.equal(f.session.configurationConflict.value, true); assert.equal(f.session.workflow.snapshots.interval, 2)
  assert.equal(f.session.sessionView.value.draft.dirty, true)
  f.scope.stop()
})

test('A→B→A generation rejects stale saved and inspection callbacks even with the same path/id', () => {
  const f = fixture(), old = f.select(), obsolete = copy(f.rows.get('A'))
  f.select('B'); f.select('A'); obsolete.revision = 'c'.repeat(64)
  assert.equal(f.session.onCaseEvidence(obsolete, old), false)
  assert.equal(f.session.onStaticCheck({ case_id: 'A', input_revision: obsolete.revision }, old), false)
  assert.equal(f.session.savedCaseEvidence.value.revision, revision)
  f.scope.stop()
})

test('missing mappings and conflicting saves fail visibly and preserve editable draft and saved native baseline', async () => {
  const f = fixture(); f.select(); f.edit(); const canonical = copy(f.rows.get('A'))
  f.session.workflowDirtyKeys.value = ['sources']
  await f.session.saveCase()
  assert.match(f.session.saveError.value, /No versioned save mapping/); assert.equal(f.calls.length, 0)
  assert.equal(f.session.workflowDirty.value, true)
  f.session.workflowDirtyKeys.value = ['snapshots']
  f.hooks.preview = () => { throw Error('native_input_conflict') }
  await f.session.saveCase()
  assert.equal(f.session.saveError.value, 'native_input_conflict'); assert.equal(f.session.workflow.snapshots.interval, 2)
  assert.deepEqual(f.rows.get('A'), canonical); assert.equal(f.session.saveBusy.value, false)
  f.scope.stop()
})

test('edits made during save remain unsaved and recovery rebases only the acknowledged earlier values', async () => {
  const f = fixture(); f.select(); f.edit(); const pending = deferred(), started = deferred()
  f.hooks.apply = async () => { started.resolve(); await pending.promise }
  const save = f.session.saveCase(); await started.promise; f.edit(3); pending.resolve(); await save
  assert.equal(f.session.savedCaseEvidence.value.revision, savedRevision)
  assert.equal(f.session.savedCaseEvidence.value.workflow.snapshots.interval, 2)
  assert.equal(f.session.workflow.snapshots.interval, 3); assert.equal(f.session.workflowDirty.value, true)
  assert.equal(f.session.saveStatus.value, 'Unsaved changes')
  const stored = JSON.parse(f.storage.get(workflowDraftKey(f.session.savedCaseEvidence.value)))
  assert.equal(stored.changes[0].base.interval, 2); assert.equal(stored.changes[0].value.interval, 3)
  f.scope.stop()
})

test('configuration edits made during a workflow save are retained instead of overwritten by readback', async () => {
  const f = fixture(); f.select(); f.edit(); const pending = deferred(), started = deferred()
  f.hooks.apply = async () => { started.resolve(); await pending.promise }
  const save = f.session.saveCase(); await started.promise
  f.session.workflow.configurationDraft.parameters.mesh_cells.value = [48, 24, 4]
  f.session.configurationDirty.value = true; pending.resolve(); await save
  assert.deepEqual(f.session.workflow.configurationDraft.parameters.mesh_cells.value, [48, 24, 4])
  assert.equal(f.session.configurationDirty.value, true); assert.equal(f.session.saveStatus.value, 'Unsaved changes')
  assert.notDeepEqual(f.rows.get('A').configuration.configuration.parameters.mesh_cells.value, [48, 24, 4])
  f.scope.stop()
})

test('old save completion cannot clear busy/message or saved evidence for a newer Case save', async () => {
  const f = fixture(); f.select(); f.edit(); const older = deferred(), newer = deferred(), aStarted = deferred(), bStarted = deferred()
  f.hooks.apply = async body => { if (body.case_id === 'A') { aStarted.resolve(); await older.promise } else { bStarted.resolve(); await newer.promise } }
  const a = f.session.saveCase(); await aStarted.promise
  f.select('B'); f.edit(4); const b = f.session.saveCase(); await bStarted.promise
  older.resolve(); await a
  assert.equal(f.session.saveBusy.value, true); assert.equal(f.session.savedCaseEvidence.value.case_id, 'B')
  assert.equal(f.session.savedCaseEvidence.value.revision, revision); assert.equal(f.message(), '')
  newer.resolve(); await b; assert.equal(f.session.saveBusy.value, false)
  f.scope.stop()
})

test('stored workflow recovery requires review, honors restore/discard and never overwrites current edits', async () => {
  const f = fixture(); f.select(); const saved = copy(f.rows.get('A')), base = workflowDraftValues(f.session.workflow)
  const changed = { ...base, snapshots: { enabled: true, interval: 7 } }
  f.storage.set(workflowDraftKey(saved), JSON.stringify(makeWorkflowDraft(saved, revision, base, changed)))
  f.select('B'); f.select('A')
  assert.equal(f.session.draftRecoveryReview.value, true); assert.equal(f.session.workflow.snapshots.interval, 100)
  await f.session.saveCase(); assert.match(f.session.saveError.value, /Review the stored workflow draft/)
  f.session.workflowDirty.value = true; f.session.restoreLocalWorkflowDraft()
  assert.equal(f.session.workflow.snapshots.interval, 100)
  f.session.workflowDirty.value = false; f.session.restoreLocalWorkflowDraft()
  assert.equal(f.session.workflow.snapshots.interval, 7); assert.equal(f.session.workflowDirty.value, true)
  assert.equal(f.session.restoredWorkflowDraft, true)
  f.select('B'); f.select('A'); assert.ok(f.session.workflowRecovery.value)
  f.session.discardStoredWorkflowDraft(); assert.equal(f.session.workflowRecovery.value, null)
  assert.equal(f.session.draftRecoveryReview.value, false); assert.equal(f.session.workflow.snapshots.interval, 100)
  f.scope.stop()
})

test('scope disposal invalidates pending saves and stops draft persistence subscriptions', async () => {
  const f = fixture(); f.select(); f.edit(); const pending = deferred(), started = deferred()
  f.hooks.preview = async () => { started.resolve(); await pending.promise }
  const save = f.session.saveCase(); await started.promise; f.scope.stop(); pending.resolve(); await save
  assert.equal(f.calls.filter(call => call[2] && !call[2].preview).length, 0)
  const keys = [...f.storage.keys()]; f.session.sourceDraft.value = true; await nextTick()
  assert.deepEqual([...f.storage.keys()], keys)
})


function serverNativeLoad(path = '/synthetic/A') {
  return { case_path: path, workflow_patch: { geometry: { case_path: path }, caseStatus: {
    has_mesh: true, mesh_boundary_patches: [{ name: 'inlet', mesh_patch_type: 'patch' }, { name: 'wall', mesh_patch_type: 'wall' }],
    native_boundary_conditions: { inlet: { U: { type: 'timeVaryingMappedFixedValue', source: '0/U' }, p: { type: 'zeroGradient', source: '0/p' } } },
  } } }
}
test('server native load survives partial binding independently of arbitrary workflow drafts and canonical evidence', () => {
  const f = fixture(); f.select(); const canonical = copy(f.session.savedCaseEvidence.value)
  const load = serverNativeLoad(), token = f.session.captureCaseLoadEvidence()
  assert.equal(f.session.onCaseLoadEvidence(load, token), true)
  f.session.onCaseEvidence(copy(canonical))
  f.session.workflow.caseStatus = { mesh_freshness: 'current', native_boundary_conditions: { inlet: { U: { type: 'fakeDraftType' } } } }
  f.edit(); f.session.configurationDirty.value = true
  const view = f.session.sessionView.value
  assert.deepEqual(view.evidence.caseStatus.native_boundary_conditions, load.workflow_patch.caseStatus.native_boundary_conditions)
  assert.deepEqual(view.evidence.caseStatus.mesh_boundary_patches.map(row => row.mesh_patch_type), ['patch', 'wall'])
  assert.equal(view.evidence.caseStatus.mesh_freshness, undefined)
  assert.deepEqual(view.saved, canonical)
  assert.equal(view.evidence.observation.source, 'server-case-load'); assert.equal(view.evidence.observation.inputRevision, null)
  assert.equal(view.evidence.observation.freshness, 'observed-on-load'); assert.equal(view.evidence.qualifiedToRun, false)
  assert.equal(view.draft.dirty, true)
  load.workflow_patch.caseStatus.native_boundary_conditions.inlet.U.type = 'mutatedResponse'
  assert.equal(f.session.sessionView.value.evidence.caseStatus.native_boundary_conditions.inlet.U.type, 'timeVaryingMappedFixedValue')
  f.scope.stop()
})
test('Case load observations reject other Cases, obsolete A→B→A generations and disposal', () => {
  const f = fixture(); f.select(); const old = f.session.captureCaseLoadEvidence(), load = serverNativeLoad()
  assert.equal(f.session.onCaseLoadEvidence(load, old), true)
  f.select('B')
  assert.equal(f.session.sessionView.value.evidence.observation, null)
  assert.equal(f.session.onCaseLoadEvidence(load, old), false)
  assert.equal(f.session.sessionView.value.evidence.caseStatus.native_boundary_conditions, undefined)
  f.select('A'); assert.equal(f.session.onCaseLoadEvidence(load, old), false)
  assert.equal(f.session.sessionView.value.evidence.caseStatus.mesh_boundary_patches, undefined)
  const current = f.session.captureCaseLoadEvidence()
  assert.equal(f.session.onCaseLoadEvidence(serverNativeLoad('/synthetic/B'), current), false)
  f.scope.stop(); assert.equal(f.session.onCaseLoadEvidence(load, current), false)
})
test('changed saved revisions invalidate native observations and prevent old load responses resurrecting freshness', () => {
  const f = fixture(); f.select(); const old = f.session.captureCaseLoadEvidence(), load = serverNativeLoad()
  load.workflow_patch.caseStatus.mesh_freshness = 'current'
  f.session.onCaseLoadEvidence(load, old); f.edit()
  const changed = copy(f.session.savedCaseEvidence.value); changed.revision = savedRevision
  f.session.onCaseEvidence(changed)
  assert.equal(f.session.sessionView.value.evidence.observation, null)
  assert.equal(f.session.sessionView.value.evidence.caseStatus.mesh_freshness, undefined)
  assert.equal(f.session.sessionView.value.evidence.caseStatus.native_boundary_conditions, undefined)
  assert.equal(f.session.onCaseLoadEvidence(load, old), false)
  f.session.onCaseEvidence(copy(changed))
  assert.equal(f.session.sessionView.value.evidence.caseStatus.mesh_freshness, undefined)
  assert.equal(f.session.workflow.snapshots.interval, 2); assert.equal(f.session.workflowDirty.value, true)
  assert.equal(f.session.onCaseLoadEvidence(serverNativeLoad(), f.session.captureCaseLoadEvidence()), true)
  assert.equal(f.session.sessionView.value.evidence.caseStatus.mesh_freshness, undefined)
  f.scope.stop()
})
test('explicit empty binding catalogs and missing mesh supersede loaded native catalogs', () => {
  const f = fixture(); f.select(); const token = f.session.captureCaseLoadEvidence(), loaded = serverNativeLoad()
  loaded.workflow_patch.caseStatus.mesh_freshness = 'current'
  f.session.onCaseLoadEvidence(loaded, token)
  const empty = copy(f.session.savedCaseEvidence.value)
  empty.case_status.native_boundary_conditions = {}; empty.case_status.mesh_boundary_patches = []
  f.session.onCaseEvidence(empty)
  assert.deepEqual(f.session.sessionView.value.evidence.caseStatus.native_boundary_conditions, {})
  assert.deepEqual(f.session.sessionView.value.evidence.caseStatus.mesh_boundary_patches, [])
  const removed = copy(f.session.savedCaseEvidence.value); removed.case_status = { has_mesh: false }
  f.session.onCaseEvidence(removed)
  assert.equal(f.session.sessionView.value.evidence.caseStatus.native_boundary_conditions, undefined)
  assert.equal(f.session.sessionView.value.evidence.caseStatus.mesh_boundary_patches, undefined)
  f.scope.stop()
})


test('later same-Case native read supersedes an older in-flight load without inventing freshness', () => {
  const f = fixture(); f.select()
  const old = f.session.captureCaseLoadEvidence(), current = f.session.captureCaseLoadEvidence()
  const latest = serverNativeLoad(); latest.workflow_patch.caseStatus.native_boundary_conditions.inlet.U.type = 'fixedValue'
  assert.equal(f.session.onCaseLoadEvidence(latest, current), true)
  const obsolete = serverNativeLoad(); obsolete.workflow_patch.caseStatus.mesh_freshness = 'current'
  assert.equal(f.session.onCaseLoadEvidence(obsolete, old), false)
  assert.equal(f.session.sessionView.value.evidence.caseStatus.native_boundary_conditions.inlet.U.type, 'fixedValue')
  assert.equal(f.session.sessionView.value.evidence.caseStatus.mesh_freshness, undefined)
  f.scope.stop()
})


test('resource save acknowledges exact values and retains newer edits made during preview/apply', async () => {
  const f = fixture(); f.select()
  function edit(cpu) {
    f.session.workflow.runExecution.cpu_processes = cpu
    f.session.workflowDirty.value = true; f.session.workflowDirtyKeys.value = ['runExecution']; f.session.persistWorkflowRecovery()
  }
  edit(2)
  const pending = deferred(), started = deferred()
  f.hooks.apply = async () => { started.resolve(); await pending.promise }
  const saving = f.session.saveCase(); await started.promise; edit(3); pending.resolve(); await saving
  assert.equal(f.session.savedCaseEvidence.value.workflow.runExecution.cpu_processes, 2)
  assert.equal(f.session.workflow.runExecution.cpu_processes, 3)
  assert.equal(f.session.workflowDirty.value, true)
  const stored = JSON.parse(f.storage.get(workflowDraftKey(f.session.savedCaseEvidence.value)))
  assert.equal(stored.changes[0].base.cpu_processes, 2)
  assert.equal(stored.changes[0].value.cpu_processes, 3)
  f.hooks.apply = null
  await f.session.saveCase()
  assert.equal(f.session.saveError.value, '')
  assert.equal(f.rows.get('A').configuration.configuration.run_execution.cpu_processes, 3)
  assert.equal(f.session.workflowDirty.value, false)
  f.scope.stop()
})

test('explicit resource recovery retains the current geometry and saves against its newer Case revision', async () => {
  const f = fixture(); f.select()
  const saved = f.rows.get('A')
  const base = workflowDraftValues(f.session.workflow)
  const draft = makeWorkflowDraft(saved, revision, base, { ...base, runExecution: { ...base.runExecution, cpu_processes: 2 } })
  f.scope.stop()
  const reopened = fixture()
  reopened.storage.set(workflowDraftKey(saved), JSON.stringify(draft))
  const currentToken = reopened.select()
  const current = reopened.rows.get('A')
  current.revision = savedRevision
  current.workflow.geometry.params = { studio_revision: 'r000002' }
  reopened.session.workflow.geometry.params = copy(current.workflow.geometry.params)
  reopened.session.onCaseEvidence(copy(current), currentToken)
  assert.equal(reopened.session.workflowRecoveryBlock.value, '')
  reopened.session.restoreLocalWorkflowDraft()
  assert.equal(reopened.session.workflow.geometry.params.studio_revision, 'r000002')
  assert.equal(reopened.session.workflow.runExecution.cpu_processes, 2)
  assert.equal(reopened.session.workflowDirty.value, true)
  assert.equal(reopened.calls.length, 0)
  await reopened.session.saveCase()
  assert.equal(reopened.session.saveError.value, '')
  assert.equal(reopened.calls.find(call => call[0] === 'post')[2].expected_revision, savedRevision)
  reopened.scope.stop()
})

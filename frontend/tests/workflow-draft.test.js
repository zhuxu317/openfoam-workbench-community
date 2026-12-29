import test from 'node:test'
import assert from 'node:assert/strict'
import { workflowDraftValues, workflowDraftKey, makeWorkflowDraft, readWorkflowDraft, writeWorkflowDraft, workflowRestoreBlock, workflowDraftRows, shortDraftRevision, draftTimestamp } from '../src/utils/workflowDraft.js'
import { savePresentation } from '../src/utils/savePresentation.js'
const id = { workspace_id: 'w', case_id: 'a', case_path: '/cases/a', revision: 'r1' }
const base = workflowDraftValues({ solverConfig: { profile: 'fm-firefoam-v2306' }, snapshots: { enabled: false, interval: 100 } })
const current = { ...base, solverConfig: { ...base.solverConfig, capability_bundle: 'fm-charring-rack', fire_phase: 'startup' } }
const draft = () => makeWorkflowDraft(id, 'r1', base, current)
function storage() { const values = new Map(); return { getItem: k => values.get(k) ?? null, setItem: (k, v) => values.set(k, v), removeItem: k => values.delete(k) } }
test('bounded workflow projection excludes render, geometry, source and reference contents', () => {
  assert.deepEqual(workflowDraftValues({ ...base, geometry: { vertices: [1,2,3] }, jobId: 'job', configurationDraft: { secret: 'x' }, references: ['file'], solverConfig: { profile: 'fm', token: 'secret', result: [1] } }), { solverConfig: { profile: 'fm' }, snapshots: base.snapshots, runExecution: null })
})
test('identity, schema, changed fields, base and time round trip without cross Case/workspace leakage', () => {
  const store = storage(), value = draft()
  assert.equal(writeWorkflowDraft(store, id, value), true)
  assert.deepEqual(readWorkflowDraft(store, id).draft, value)
  assert.deepEqual(value.changes, [{ field: 'solverConfig', base: base.solverConfig, value: current.solverConfig }])
  for (const other of [{ ...id, case_id: 'b' }, { ...id, workspace_id: 'other' }, { ...id, case_path: '/elsewhere' }]) assert.equal(readWorkflowDraft(store, other).draft, null)
})
test('stale revision, changed base or local edits block recovery', () => {
  assert.equal(workflowRestoreBlock(draft(), id, base, false), '')
  assert.match(workflowRestoreBlock(draft(), { ...id, revision: 'r2' }, base, false), /revision changed/)
  assert.match(workflowRestoreBlock(draft(), id, current, false), /differ/)
  assert.match(workflowRestoreBlock(draft(), id, base, true), /local edits/)
})
test('compare-and-write cannot remove a newer stored snapshot', () => {
  const store = storage(), first = draft()
  writeWorkflowDraft(store, id, first)
  const newer = makeWorkflowDraft(id, 'r1', base, { ...current, snapshots: { enabled: true, interval: 3 } })
  writeWorkflowDraft(store, id, newer)
  assert.equal(writeWorkflowDraft(store, id, null, JSON.stringify(first)), false)
  assert.deepEqual(readWorkflowDraft(store, id).draft, newer)
})
test('corrupt, oversized, unknown-field and unavailable storage never claim recovery', () => {
  const store = storage()
  for (const value of ['broken', ' '.repeat(64001), JSON.stringify({ ...draft(), changes: [{ field: '__proto__', base: null, value: {} }] }), JSON.stringify({ ...draft(), changes: [{ field: 'snapshots', base: null, value: { enabled: 'false' } }] })]) {
    store.setItem(workflowDraftKey(id), value)
    assert.equal(readWorkflowDraft(store, id).draft, null)
    assert.match(readWorkflowDraft(store, id).error, /unavailable or corrupt/)
  }
  assert.equal(writeWorkflowDraft(null, id, draft()), false)
  assert.match(readWorkflowDraft(null, id).error, /unavailable/)
  assert.equal(writeWorkflowDraft({ setItem() { throw Error('QuotaExceededError') } }, id, draft()), false)
})
test('Save presentation distinguishes settings, pending native files, local edits and external revisions', () => {
  assert.equal(savePresentation({ filesPending: true }).status, 'Settings saved · files pending')
  assert.equal(savePresentation({ savedAt: '12:00' }).status, 'Saved')
  assert.match(savePresentation({ savedAt: '12:00' }).details.join(' '), /do not certify/)
  assert.equal(savePresentation({ unsaved: ['local'], filesPending: true }).status, 'Unsaved changes')
  assert.equal(savePresentation({ external: { message: 'changed' } }).status, 'Saved Case changed')
  assert.equal(savePresentation({ recoveryError: 'quota' }).status, 'Recovery unavailable')
  assert.equal(savePresentation({ busy: true, error: 'error' }).status, 'Saving…')
  assert.equal(savePresentation({ error: 'error', unsaved: ['local'] }).status, 'Save failed')
})


test('recovery rows name changed inputs and provide readable values without exposing raw revisions', () => {
  const rows = workflowDraftRows(draft(), base)
  assert.deepEqual(rows.map(row => row.label), ['Physics package', 'Validation stage'])
  assert.equal(rows[0].base, 'Not set')
  assert.equal(rows[0].draft, 'FM charring rack')
  assert.equal(rows[0].saved, 'Not set')
  assert.equal(workflowDraftRows(draft(), null)[0].saved, 'Unavailable')
  assert.equal(shortDraftRevision('0123456789abcdef'), '01234567')
  assert.ok(draftTimestamp('2026-10-01T08:00:00.000Z').includes('2026'))
})


test('incomplete cadence is recoverable local input, separate from valid saved configuration', () => {
  const store = storage()
  for (const interval of [null, 0, -1, 1.5]) {
    const value = makeWorkflowDraft(id, 'r1', base, { ...base, snapshots: { enabled: true, interval } })
    assert.equal(writeWorkflowDraft(store, id, value), true)
    assert.deepEqual(readWorkflowDraft(store, id).draft.changes, value.changes)
    assert.equal(workflowRestoreBlock(value, id, base, false), '')
  }
})


test('resource draft round trips exact CPU and can restore onto a newer geometry revision only while its base is unchanged', () => {
  const initial = workflowDraftValues({ runExecution: { target: 'local', cpu_processes: 1 } })
  const edited = { ...initial, runExecution: { target: 'local', cpu_processes: 2 } }
  const value = makeWorkflowDraft(id, 'r1', initial, edited), store = storage()
  writeWorkflowDraft(store, id, value)
  assert.deepEqual(readWorkflowDraft(store, id).draft, value)
  assert.equal(workflowRestoreBlock(value, { ...id, revision: 'r2' }, initial, false), '')
  assert.match(workflowRestoreBlock(value, { ...id, revision: 'r2' }, edited, false), /differ/)
  assert.match(workflowRestoreBlock(value, id, initial, true), /local edits/)
  assert.equal(workflowDraftRows(value, initial)[0].label, 'CPU processes')
  assert.equal(workflowDraftRows(value, initial)[0].draft, '2')
  assert.match(workflowRestoreBlock(value, { ...id, case_id: 'b' }, initial, false), /identity/)
})

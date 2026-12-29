import assert from 'node:assert/strict'
import test from 'node:test'
import { interactionReference, referenceKey, referenceText, upsertReference } from '../src/utils/interactionReferences.js'

const workflow = { caseName: 'same-name', geometry: { case_path: '/workspace/a', params: { source: 'openfoam-blockmesh' } } }
const target = { kind: 'dimension', id: 'width', label: 'Width', value: 0, unit: 'm', details: { input_file: 'system/blockMeshDict' } }
test('references retain parameter identity, zero, units, Case and observed revision without mutating setup', () => {
  const before = JSON.stringify(workflow)
  const ref = interactionReference(target, workflow, { case_path: '/workspace/a', case_id: 'case-a', revision: 'r1' }, true)
  assert.equal(ref.value, 0)
  assert.equal(ref.unit, 'm')
  assert.equal(ref.id, 'width')
  assert.equal(ref.input_revision, 'r1')
  assert.equal(ref.state, 'browser_draft')
  assert.match(referenceText(ref), /context only/)
  assert.equal(JSON.stringify(workflow), before)
})
test('same-name Cases cannot borrow a previous binding; absent values and units stay unknown', () => {
  const ref = interactionReference({ kind: 'face', id: 'face-stable', label: 'Bottom' }, workflow,
    { case_path: '/workspace/b', name: 'same-name', case_id: 'case-b', revision: 'r2' })
  assert.equal(ref.case_id, null)
  assert.equal(ref.input_revision, null)
  assert.equal(ref.value, null)
  assert.equal(ref.unit, null)
  assert.notEqual(referenceKey(ref), referenceKey({ ...ref, case_path: '/workspace/b' }))
})
test('re-referencing updates observations, caps context, and never infers an unidentified target', () => {
  const ref = interactionReference(target, workflow, null)
  assert.deepEqual(upsertReference([ref], { ...ref, value: 2 }), [{ ...ref, value: 2 }])
  const full = Array.from({ length: 16 }, (_, i) => ({ ...ref, id: `face-${i}` }))
  assert.throws(() => upsertReference(full, ref), /maximum 16/)
  assert.equal(upsertReference(full, full[0]).length, 16)
  assert.throws(() => interactionReference({}, workflow), /identifiable target/)
  assert.throws(() => interactionReference(target, {}), /Load a Case/)
})

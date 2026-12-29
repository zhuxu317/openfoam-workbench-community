import test from 'node:test'
import assert from 'node:assert/strict'
import { findingAction, findingSummary, findingTitle, inspectionPresentation } from '../src/utils/inspectionPresentation.js'

const report = (overrides = {}) => ({
  overall: { status: 'needs_preparation', errors: 0, warnings: 0, qualified_to_run: false },
  mesh: { exists: true, publication_status: 'current', synchronization: 'recorded_inputs_current', smoke_status: 'current' },
  findings: [{ id: 'configuration-draft-not-prepared', severity: 'info', suggested_action: 'Review native preparation.' }],
  ...overrides,
})

test('recorded mesh and short smoke never become full-run qualification', () => {
  const view = inspectionPresentation(report())
  assert.equal(view.headline, 'No blocking findings in this static check')
  assert.deepEqual(view.facts, ['Mesh matches recorded inputs', 'Short startup test recorded', 'Full simulation not yet validated'])
  assert.equal(view.priority.length, 0)
  assert.equal(view.observations.length, 1)
})

test('errors and warnings lead, info remains an observation', () => {
  const view = inspectionPresentation(report({ findings: [
    { id: 'missing-field', severity: 'error', suggested_action: 'Set T.' },
    { id: 'mesh-quality-not-certified', severity: 'info' },
    { id: 'bounds-mismatch', severity: 'warning', suggested_action: 'Review bounds.' },
  ] }))
  assert.equal(view.headline, 'Saved Case has blocking findings')
  assert.deepEqual(view.priority.map(f => f.severity), ['error', 'warning'])
  assert.equal(view.next, 'Set T.')
  assert.equal(findingTitle(view.observations[0]), 'Mesh quality is not certified by this check')
})

test('missing and stale evidence are not presented as current', () => {
  const missing = inspectionPresentation(report({ mesh: { exists: false } }))
  assert.deepEqual(missing.facts, ['No mesh is recorded', 'Full simulation not yet validated'])
  const stale = inspectionPresentation(report(), true)
  assert.equal(stale.headline, 'This inspection is out of date')
  assert.ok(stale.facts.every(fact => fact.startsWith('At last check:')))
})

test('known inspection codes have readable copy without claiming absent files exist', () => {
  const samples = [
    ['configuration-draft-not-prepared', /saved engineering settings/i],
    ['mesh-published-evidence', /recorded input and mesh hashes match/i],
    ['suppression-disk-inventory', /cannot confirm sprinkler activation/i],
    ['mesh-quality-not-certified', /did not run a new mesh-quality check/i],
  ]
  for (const [id, expected] of samples) {
    assert.match(findingSummary({ id, observed: { internal: true }, basis: 'Opaque backend text' }), expected)
    assert.ok(findingAction({ id, suggested_action: 'Opaque backend action' }).length > 10)
  }
})

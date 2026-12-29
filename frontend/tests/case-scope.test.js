import assert from 'node:assert/strict'
import test from 'node:test'

import {
  canonicalCasePath,
  createCaseRequestGate,
  workflowMeshAvailable,
  workflowMeshPending,
} from '../src/utils/caseScope.js'

test('case paths are canonical and remain case-sensitive', () => {
  assert.equal(canonicalCasePath('/data/cases/CaseA/../CaseB/'), '/data/cases/CaseB')
  assert.equal(canonicalCasePath('C:\\Cases\\Rack\\.'), 'C:/Cases/Rack')
  assert.notEqual(canonicalCasePath('/data/cases/rack'), canonicalCasePath('/data/cases/Rack'))
})

test('late responses cannot cross a case generation boundary', () => {
  const gate = createCaseRequestGate()
  const a = gate.begin('/data/cases/A')
  const b = gate.begin('/data/cases/B')
  assert.equal(gate.accepts(a), false)
  assert.equal(gate.accepts(b), true)
})

test('rapid A to B to A accepts only the final A request', () => {
  const gate = createCaseRequestGate()
  const firstA = gate.begin('/data/cases/A')
  gate.begin('/data/cases/B')
  const finalA = gate.begin('/data/cases/A')
  assert.equal(gate.accepts(firstA), false)
  assert.equal(gate.accepts(finalA), true)
})

test('a completed mesh path overrides stale pre-generation case status', () => {
  assert.equal(workflowMeshAvailable({
    geometry: { mesh_path: '/data/cases/rack/constant/polyMesh' },
    caseStatus: { has_mesh: false },
  }), true)
  assert.equal(workflowMeshAvailable({
    geometry: { mesh_path: '' },
    caseStatus: { has_mesh: false },
  }), false)
})

test('an old mesh_pending flag cannot hide a real saved polyMesh', () => {
  assert.equal(workflowMeshPending({
    geometry: { params: { mesh_pending: true } },
    caseStatus: { has_mesh: true, mesh_freshness: 'current' },
  }), false)
  assert.equal(workflowMeshPending({
    geometry: { params: { mesh_pending: true } },
    caseStatus: { has_mesh: false },
  }), true)
})

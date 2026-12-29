import assert from 'node:assert/strict'
import test from 'node:test'

import { deriveCaseStatus } from '../src/caseStatus'


test('Case Status is a read-only projection of the supplied workflow', () => {
  const workflow = {
    geometry: {
      tets: 12500,
      patches: ['Floor', 'Outlet'],
      params: { source: 'openscad', mesh_pending: false },
    },
    labels: [{ patch: 'Floor' }, { patch: 'Outlet' }],
    initial: { uniform_defaults: [{ field: 'T', value: 300 }], regions: [] },
    caseStatus: {
      has_mesh: true,
      n_initial_fields: 2,
      validation: { status: 'ready' },
      has_results: true,
      n_vtk_snapshots: 3,
    },
  }
  const snapshot = JSON.stringify(workflow)
  const status = deriveCaseStatus(workflow)
  assert.equal(status.find((item) => item.key === 'mesh')?.description, '12,500 cells · ready')
  assert.equal(status.find((item) => item.key === 'boundary')?.description, '2/2 assigned')
  assert.equal(status.find((item) => item.key === 'initial')?.description, '2 fields')
  assert.equal(status.find((item) => item.key === 'initial')?.tone, 'ready')
  assert.equal(status.find((item) => item.key === 'validation')?.tone, 'ready')
  assert.equal(status.find((item) => item.key === 'results')?.description, '3 VTK snapshots')
  assert.equal(JSON.stringify(workflow), snapshot)
})


test('a reconstructed blank case does not report placeholder geometry or patches as ready', () => {
  const status = deriveCaseStatus({
    geometry: { tets: 0, patches: ['Floor', 'Ceiling'], params: {} },
    caseStatus: { has_geometry: false, has_mesh: false, validation: { status: 'not_validated' } },
  })
  assert.equal(status.find((item) => item.key === 'geometry')?.tone, 'missing')
  assert.equal(status.find((item) => item.key === 'boundary')?.description, 'No mesh patches')
  assert.equal(status.find((item) => item.key === 'initial')?.tone, 'missing')
})


test('workflow-only initial conditions are marked configured but not written', () => {
  const status = deriveCaseStatus({
    initial: { uniform_defaults: [{ field: 'T', value: 293.15 }], regions: [] },
    caseStatus: { n_initial_fields: 0 },
  })
  const initial = status.find((item) => item.key === 'initial')
  assert.equal(initial?.description, 'Configured · not written')
  assert.equal(initial?.tone, 'warning')
  assert.equal(initial?.node, 'ic_overview')
})

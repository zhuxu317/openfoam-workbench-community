import test from 'node:test'
import assert from 'node:assert/strict'

import {
  hasWrittenSolverResults,
  resultPresentationDefaults,
  solverResultStateSignature,
} from '../src/utils/resultDefaults.js'


test('active 2D blockMesh results default to an internal temperature contour', () => {
  const workflow = {
    geometry: {
      params: {
        source: 'openfoam-blockmesh',
        dimensionality: { dimensionality: 2, active_plane: 'xy' },
      },
    },
  }

  assert.deepEqual(resultPresentationDefaults(workflow, 'active', ['U', 'T']), {
    showInternalSurface: true,
    preferredField: 'T',
    colormap: 'BlackBody',
  })
})

test('3D and benchmark results retain their existing presentation defaults', () => {
  const workflow = {
    geometry: {
      params: {
        source: 'openfoam-blockmesh',
        dimensionality: { dimensionality: 3 },
      },
    },
  }

  assert.equal(resultPresentationDefaults(workflow, 'active', ['T']).showInternalSurface, false)
  workflow.geometry.params.dimensionality.dimensionality = 2
  assert.equal(resultPresentationDefaults(workflow, 'benchmark', ['T']).preferredField, null)
})

test('live result state distinguishes the initial directory from written solver times', () => {
  const initial = {
    solver_time_count: 1,
    solver_latest_time: 0,
    solver_latest_mtime_ns: 100,
  }
  const written = {
    solver_time_count: 2,
    solver_latest_time: 0.1,
    solver_latest_mtime_ns: 200,
  }

  assert.equal(hasWrittenSolverResults(initial), false)
  assert.equal(hasWrittenSolverResults(written), true)
  assert.equal(solverResultStateSignature(written), '2:0.1:200')
})

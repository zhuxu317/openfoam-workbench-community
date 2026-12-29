import assert from 'node:assert/strict'
import test from 'node:test'

import {
  apiPathAndQuery,
  assertSelectedCaseName,
  assertSelectedCasePath,
  isPathWithin,
  withCasePath,
} from '../src/security'


test('API paths remain inside the prepFOAM API namespace', () => {
  const parsed = apiPathAndQuery('/api/case/load?warm=false')
  assert.equal(parsed.pathname, '/case/load')
  assert.equal(parsed.search, '?warm=false')
  assert.throws(() => apiPathAndQuery('http://example.com/api/case/list'))
  assert.throws(() => apiPathAndQuery('/api/../health'))
  assert.throws(() => apiPathAndQuery('/results/static/case/mesh.vtp'))
})


test('path containment rejects sibling-prefix and traversal paths', () => {
  assert.equal(isPathWithin('/workspace/case', '/workspace/case/system/controlDict'), true)
  assert.equal(isPathWithin('/workspace/case', '/workspace/case-evil/system/controlDict'), false)
  assert.equal(isPathWithin('/workspace/case', '/workspace/other'), false)
})


test('workspace case path is injected without mutating the original body', () => {
  const body = { case_name: 'demo', options: { refinement: 2 } }
  const updated = withCasePath(body, '/workspace/demo') as Record<string, unknown>
  assert.deepEqual(updated, { ...body, case_path: '/workspace/demo' })
  assert.equal('case_path' in body, false)
  assert.equal(withCasePath('raw text', '/workspace/demo'), 'raw text')
})


test('requests cannot override the selected workspace case', () => {
  assert.doesNotThrow(() => assertSelectedCasePath('/workspace/demo', '/workspace/demo'))
  assert.doesNotThrow(() => assertSelectedCasePath(undefined, '/workspace/demo'))
  assert.throws(() => assertSelectedCasePath('/workspace/other', '/workspace/demo'))
  assert.throws(() => assertSelectedCasePath('../other', '/workspace/demo'))
  assert.doesNotThrow(() => assertSelectedCaseName('demo', '/workspace/demo'))
  assert.throws(() => assertSelectedCaseName('other', '/workspace/demo'))
})

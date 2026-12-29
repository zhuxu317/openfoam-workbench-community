import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { fieldTone, groupBoundaryFields } from '../src/utils/boundaryFieldPresentation.js'

const sourceEditor = readFileSync(new URL('../src/components/SourceEditor.vue', import.meta.url), 'utf8')

test('Boundary source editor loads a metadata-driven field navigator', () => {
  assert.match(sourceEditor, /solverClient\.sourceFields/)
  assert.match(sourceEditor, /data-testid="boundary-field-navigator"/)
  assert.match(sourceEditor, /props\.context\?\.startsWith\('bc:'\)/)
  assert.match(sourceEditor, /props\.context !== 'bc_overview'/)
  assert.match(sourceEditor, /selectBoundaryField\(field\)/)
  assert.match(sourceEditor, /field\.patch_type \|\| field\.summary/)
  assert.match(sourceEditor, /fieldTone, groupBoundaryFields/)
  assert.equal(fieldTone({ status: 'present', field: 'U', field_class: 'volVector' }).name, 'text-blue-900')
  assert.equal(fieldTone({ status: 'present', field: 'p', field_class: 'volScalar' }).name, 'text-indigo-900')
  assert.equal(fieldTone({ status: 'present', field: 'epsilon', field_class: 'volScalar' }).name, 'text-violet-900')
  assert.match(sourceEditor, /warnings\.length && dirty/)
  assert.doesNotMatch(sourceEditor, /Boundary patch ·/)
})

test('Boundary field tree keeps unavailable fields non-editable and preserves source actions', () => {
  assert.match(sourceEditor, /field\.status !== 'present'/)
  assert.match(sourceEditor, /@click="reload"/)
  assert.match(sourceEditor, /@click="save"/)
  assert.match(sourceEditor, /@click="close"/)
})


test('Boundary field presentation keeps status groups stable and omits empty groups', () => {
  const groups = groupBoundaryFields([
    { field: 'U', status: 'present' },
    { field: 'p', status: 'present' },
    { field: 'nut', status: 'unsupported' },
  ])
  assert.deepEqual(groups.map(group => group.key), ['present', 'unsupported'])
  assert.deepEqual(groups[0].items.map(field => field.field), ['U', 'p'])
  assert.deepEqual(groups[1].items.map(field => field.field), ['nut'])
})

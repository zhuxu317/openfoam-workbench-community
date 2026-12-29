import assert from 'node:assert/strict'
import test from 'node:test'
import { parameterEvidenceGroups, parameterEvidenceRows, parameterEvidenceState } from '../src/utils/parameterEvidence.js'

test('missing values lead, examples and unsourced values need review, sourced values follow', () => {
  const rows = parameterEvidenceRows({
    paper: { value: 112, status: 'paper', source: 'Ren 2017' },
    unknown: { value: null, status: 'unknown' },
    example: { value: 30, status: 'example', source: 'demo' },
    derived: { value: 0.57, status: 'derived', source: 'equation' },
    unsourced: { value: 3, status: 'paper' },
    user: { value: 0, status: 'user' },
  })
  assert.deepEqual(rows.map(row => [row.name, row.state]), [
    ['unknown', 'required'], ['example', 'review'], ['unsourced', 'review'],
    ['derived', 'sourced'], ['paper', 'sourced'], ['user', 'sourced'],
  ])
  assert.equal(parameterEvidenceState({ value: 0, status: 'user' }), 'sourced')
  assert.equal(parameterEvidenceState({ value: null, status: 'paper', source: 'citation' }), 'required')
})

test('top-level evidence is retained in the same panel without mixing component groups', () => {
  const config = { parameters: { room_width: { value: 4, status: 'paper', source: 'Figure 1' } },
    materials: [{ name: 'Cardboard', object_id: 'material_1', target: 'Cartons', parameters: {
      conductivity: { value: null, status: 'unknown' },
    } }], sprinklers: [{ name: 'Head_1', parameters: { flow: { value: 0.1, status: 'example' } } }] }
  const groups = parameterEvidenceGroups(config)
  assert.deepEqual(groups.map(group => group.name), ['Case parameters', 'Cardboard', 'Head_1'])
  assert.equal(groups[0].rows[0].parameter.source, 'Figure 1')
  assert.equal(groups[1].rows[0].state, 'required')
  assert.deepEqual(groups[1].counts, { required: 1, review: 0, sourced: 0 })
  assert.equal(groups[2].rows[0].state, 'review')
})

import test from 'node:test'
import assert from 'node:assert/strict'
import { assignBodyToRegion } from '../src/utils/regionAssignments.js'

test('assigning a whole body moves its physical ownership while retaining interfaces and other inputs', () => {
  const configuration = { region_model: { regions: [{ name: 'air', body_ids: ['body-a'], geometry_revision: 'r000001' }, { name: 'solid', body_ids: [], geometry_revision: '' }], interfaces: [{ name: 'pair' }] } }
  const before = JSON.stringify(configuration)
  const result = assignBodyToRegion(configuration, { selection: { kind: 'body', id: 'body-a' }, revision: 'r000001' }, 'solid')
  assert.deepEqual(result.regions.map(r => r.body_ids), [[], ['body-a']])
  assert.deepEqual(result.interfaces, configuration.region_model.interfaces)
  assert.equal(JSON.stringify(configuration), before)
})

test('a different geometry revision cannot silently rebind other bodies in a region', () => {
  const configuration = { region_model: { regions: [{ name: 'solid', body_ids: ['older-body'], geometry_revision: 'r000001' }], interfaces: [] } }
  assert.throws(() => assignBodyToRegion(configuration, { selection: { kind: 'body', id: 'new-body' }, revision: 'r000002' }, 'solid'), /Review/)
})

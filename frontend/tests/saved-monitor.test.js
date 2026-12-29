import { describe, it } from 'node:test'
import assert from 'node:assert/strict'
import { monitorLocation, monitorNodeId, selectedSavedMonitor } from '../src/utils/savedMonitor.js'

const parameter = value => ({ value, unit: 'm', status: 'user', source: 'test' })

describe('saved monitor selection and location', () => {
  it('selects by stable ID and clears on unrelated tree selection', () => {
    const monitor = { object_id: 'monitor_1', name: 'Renamed', parameters: {} }
    const workflow = { configurationDraft: { monitors: [monitor] } }
    assert.equal(monitorNodeId(monitor), 'draft_monitor:monitor_1')
    assert.equal(selectedSavedMonitor(workflow, 'draft_monitor:monitor_1'), monitor)
    assert.equal(selectedSavedMonitor(workflow, 'monitor_overview'), null)
  })

  it('keeps valid zero-coordinate probes and does not invent a point for global monitors', () => {
    assert.deepEqual(monitorLocation({ parameters: { positions_m: parameter([[0, 0, 0], [1, 2, 3]]) } }).points,
      [[0, 0, 0], [1, 2, 3]])
    assert.equal(monitorLocation({ parameters: { operation: parameter('solverInfo') } }).kind, 'global')
    assert.equal(monitorLocation({ parameters: { positions_m: parameter(null) } }).kind, 'none')
  })

  it('highlights only an exact existing patch or explicit valid volume bounds', () => {
    const patch = { parameters: { patch_name: parameter('ceiling') } }
    assert.equal(monitorLocation(patch, [{ name: 'ceiling' }]).kind, 'patch')
    assert.equal(monitorLocation(patch, [{ name: 'Ceiling' }]).kind, 'unresolved')
    assert.deepEqual(monitorLocation({ parameters: { bounds_m: parameter({ min: [0, 0, 0], max: [1, 2, 3] }) } }).bounds,
      { min: [0, 0, 0], max: [1, 2, 3] })
    assert.equal(monitorLocation({ parameters: { regions: parameter(['cardboardRegion']) } }).kind, 'region')
  })
})

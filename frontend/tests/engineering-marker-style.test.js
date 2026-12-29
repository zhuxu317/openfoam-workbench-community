import { describe, it } from 'node:test'
import assert from 'node:assert/strict'
import { createEngineeringMarkerGroup, disposeEngineeringMarkerGroup } from '../src/utils/engineeringMarkerThree.js'
import { ENGINEERING_MARKER_DEFAULTS, markerStyle, markerStyleStorageKey, normalizeMarkerStyles } from '../src/utils/engineeringMarkerStyle.js'

describe('engineering marker display preferences', () => {
  it('keeps each category independent and rejects invalid saved values', () => {
    const styles = normalizeMarkerStyles({ sprinklers: { color: '#24B47E', size: 1.8 } })
    assert.deepEqual(styles.sprinklers, { color: '#24b47e', size: 1.8 })
    assert.deepEqual(styles.ignitors, ENGINEERING_MARKER_DEFAULTS.ignitors)
    assert.deepEqual(markerStyle('sprinklers', { color: 'red', size: -1 }), ENGINEERING_MARKER_DEFAULTS.sprinklers)
    assert.deepEqual(markerStyle('ignitors', { color: '#123456', size: 'NaN' }), { color: '#123456', size: 1 })
    assert.equal(markerStyle('ignitors', { size: Infinity }).size, 1)
  })

  it('uses a distinct local preference key for each Case', () => {
    assert.notEqual(markerStyleStorageKey('/cases/A'), markerStyleStorageKey('/cases/B'))
    assert.equal(markerStyleStorageKey(''), '')
  })

  it('applies the same color and size factor to 3D symbols without changing positions', () => {
    const markers = [
      { id: 'sprinkler-1', kind: 'sprinklers', symbol: 'sprinkler', position: [0, 0, 0], direction: [0, 0, -1] },
      { id: 'ignitor-1', kind: 'ignitors', symbol: 'ignitor', position: [1, 0, 0] },
    ]
    const bounds = { min: [0, 0, 0], max: [4, 4, 4] }
    const original = createEngineeringMarkerGroup(markers, bounds)
    const styled = createEngineeringMarkerGroup(markers, bounds, '', false, { sprinklers: { color: '#24b47e', size: 2 } })
    const originalSymbol = original.children[0].children[0]
    const styledSymbol = styled.children[0].children[0]
    assert.equal(styledSymbol.material.color.getHexString(), '24b47e')
    assert.equal(styledSymbol.geometry.parameters.radius / originalSymbol.geometry.parameters.radius, 2)
    assert.deepEqual(styledSymbol.position.toArray(), [0, 0, 0])
    assert.equal(styled.children[1].children[0].material.color.getHexString(), 'e11d48')
    disposeEngineeringMarkerGroup(original)
    disposeEngineeringMarkerGroup(styled)
  })
})

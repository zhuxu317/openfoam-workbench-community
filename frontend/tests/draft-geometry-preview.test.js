import assert from 'node:assert/strict'
import test from 'node:test'
import { savedBoxPreviewModules } from '../src/utils/draftGeometryPreview.js'
import { buildGeometryBrowser } from '../src/utils/geometryBrowser.js'

const box = { name: 'Rack_A_01', purpose: 'visual', position_m: [0, 2, 0], size_m: [1, 1, 2] }

test('saved boxes can be shown as provisional primitives without mesh or compiler output', () => {
  const modules = savedBoxPreviewModules({ geometry: { case_path: '/tmp/case', params: { source: 'openscad' } },
    configurationDraft: { geometry: { boxes: [box] } } })
  assert.equal(modules.length, 1)
  assert.deepEqual(modules[0].bbox_min, [0, 2, 0])
  assert.deepEqual(modules[0].bbox_max, [1, 3, 2])
  assert.deepEqual(modules[0].primitives[0].matrix, [1, 0, 0, 0, 0, 1, 0, 2, 0, 0, 1, 0, 0, 0, 0, 1])
  assert.equal(buildGeometryBrowser({ geometry: { case_path: '/tmp/case', params: { source: 'openscad' } },
    configurationDraft: { geometry: { boxes: [box] } } })[0].bodies[0].stableId, box.name)
})

test('compiler-owned modules remain authoritative and invalid or unrelated drafts are not rendered', () => {
  const workflow = { geometry: { case_path: '/tmp/case', params: { source: 'openscad', modules: [{ name: 'Saved' }] } },
    configurationDraft: { geometry: { boxes: [box] } } }
  assert.deepEqual(savedBoxPreviewModules(workflow), [])
  workflow.geometry.params.modules = []
  workflow.geometry.params.source = 'freecad'
  assert.deepEqual(savedBoxPreviewModules(workflow), [])
  workflow.geometry.params.source = 'openscad'
  workflow.configurationDraft.geometry.boxes = [{ ...box, size_m: [0, 1, 1] }]
  assert.deepEqual(savedBoxPreviewModules(workflow), [])
})

import assert from 'node:assert/strict'
import { effectScope, nextTick, ref } from 'vue'
import { test } from 'node:test'
import { useTreeExpansionController } from '../src/lib/treeExpansionController.js'

function makeController() {
  const freeformActive = ref(false)
  const scope = effectScope()
  let controller
  scope.run(() => {
    controller = useTreeExpansionController({
      freeformActive: () => freeformActive.value,
    })
  })
  return { controller, freeformActive, scope }
}

test('tree expansion controller toggles every section and reveals a section', () => {
  const { controller, scope } = makeController()
  assert.equal(controller.allExpanded.value, true)
  controller.toggleAllSections()
  assert.equal(controller.allExpanded.value, false)
  controller.revealSection('solver')
  assert.equal(controller.expanded.solver, true)
  assert.equal(controller.expanded.geometry, false)
  controller.toggleAllSections()
  assert.equal(controller.allExpanded.value, true)
  scope.stop()
})

test('freeform mode focuses the tree on geometry without changing device state', async () => {
  const { controller, freeformActive, scope } = makeController()
  controller.expandedDevices.sprinklers = true
  freeformActive.value = true
  await nextTick()
  assert.equal(controller.expanded.geometry, true)
  assert.equal(controller.expanded.geometryStudio, true)
  assert.equal(controller.expanded.mesh, false)
  assert.equal(controller.expanded.solver, false)
  assert.equal(controller.expandedDevices.sprinklers, true)
  scope.stop()
})

test('global expansion covers visible registry sections and retains collapsed state for late navigation', async () => {
  const sections = ref(['geometryStudio', 'geometry', 'results', 'scenes'])
  const scope = effectScope()
  const controller = scope.run(() => useTreeExpansionController({ freeformActive: () => false, sections: () => sections.value }))
  controller.toggleAllSections()
  assert.equal(controller.expanded.geometryStudio, false)
  assert.equal(controller.expanded.scenes, false)
  sections.value = [...sections.value, 'automation']
  await nextTick()
  assert.equal(controller.expanded.automation, false)
  controller.revealSection('scenes')
  assert.equal(controller.allExpanded.value, false)
  controller.toggleAllSections()
  assert.equal(controller.allExpanded.value, true)
  assert.ok(sections.value.every(id => controller.expanded[id]))
  controller.expanded.mesh = false
  assert.equal(controller.allExpanded.value, true, 'absent sections do not affect the global control')
  scope.stop()
})

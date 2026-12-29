import assert from 'node:assert/strict'
import { effectScope, nextTick, reactive, ref } from 'vue'
import { test } from 'node:test'
import { useTreeNodeActionsController } from '../src/lib/treeNodeActionsController.js'

function makeController() {
  const workflow = reactive({ geometry: { case_path: '/cases/one' }, configurationDraft: null })
  const geometrySources = ref([{ sourceId: 'source-a' }])
  const expandedDevices = reactive({ sprinklers: true, ignitors: true, monitors: true })
  const studioAddOpen = ref(true)
  const geometryAddOpen = ref(true)
  const solverAddOpen = ref(true)
  const icAddOpen = ref(true)
  const monitorAddOpen = ref(true)
  const optionalGeometryNodes = reactive({ sprinklers: true, ignitors: true, materials: true })
  const optionalSolverNodes = reactive({ solidPyrolysis: true })
  const optionalIcNodes = reactive({ regions: true })
  const optionalMonitorNodes = reactive({
    xsections: true, patches: true, probes: true, volumes: true,
    clouds: true, isos: true, snapshots: true,
  })
  const expandedGeometrySources = reactive({ stale: true })
  const expandedGeometryGroups = reactive({ stale: true })
  const expandedGeometryBodies = reactive({ stale: true })
  const expandedSurfaceGroups = reactive({ stale: true })
  const geometryBoundaryContext = ref({ kind: 'face' })
  const settingsContext = ref({ kind: 'mesh' })
  const emitted = []
  const picked = []
  const added = []
  const scope = effectScope()
  let controller
  scope.run(() => {
    controller = useTreeNodeActionsController({
      workflow,
      geometrySources,
      expandedDevices,
      studioAddOpen,
      geometryAddOpen,
      solverAddOpen,
      icAddOpen,
      monitorAddOpen,
      optionalGeometryNodes,
      optionalSolverNodes,
      optionalIcNodes,
      optionalMonitorNodes,
      expandedGeometrySources,
      expandedGeometryGroups,
      expandedGeometryBodies,
      expandedSurfaceGroups,
      geometryBoundaryContext,
      settingsContext,
      pick: id => picked.push(id),
      add: section => added.push(section),
      emit: (...args) => emitted.push(args),
      bindWindowEvents: false,
    })
  })
  return {
    controller, workflow, geometrySources, expandedDevices, studioAddOpen, geometryAddOpen,
    solverAddOpen, icAddOpen, monitorAddOpen, optionalGeometryNodes,
    optionalSolverNodes, optionalIcNodes, optionalMonitorNodes,
    expandedGeometrySources, expandedGeometryGroups, expandedGeometryBodies,
    expandedSurfaceGroups, geometryBoundaryContext, settingsContext,
    emitted, picked, added, scope,
  }
}

test('tree node actions expose progressive add routes', () => {
  const state = makeController()
  state.controller.addGeometryNode('sprinklers')
  state.controller.addSolverNode('solid-pyrolysis')
  state.controller.addIcNode('regions')
  state.controller.addMonitorNode('probes')
  assert.deepEqual(state.picked, ['geom_sprinklers', 'solver_physics', 'ic_regions', 'monitor_probes'])
  assert.equal(state.optionalMonitorNodes.probes, true)
  state.controller.addGeometryNode('cad')
  assert.equal(state.emitted.at(-1)[0], 'import-cad')
  state.controller.addGeometryNode('unknown')
  assert.deepEqual(state.added, ['geometry'])
  state.scope.stop()
})

test('tree node actions reset optional nodes and expansions on Case change', async () => {
  const state = makeController()
  state.workflow.geometry.case_path = '/cases/two'
  await nextTick()
  assert.equal(state.geometryAddOpen.value, false)
  assert.equal(state.studioAddOpen.value, false)
  assert.equal(state.optionalGeometryNodes.sprinklers, false)
  assert.equal(state.optionalMonitorNodes.probes, false)
  assert.equal(state.expandedDevices.sprinklers, false)
  assert.equal(state.expandedGeometrySources['source-a'], true)
  assert.equal(state.expandedGeometryGroups.stale, undefined)
  assert.equal(state.geometryBoundaryContext.value, null)
  assert.equal(state.settingsContext.value, null)
  state.scope.stop()
})

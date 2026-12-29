import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

/**
 * Owns optional-tree-node visibility and add-menu actions.
 *
 * Geometry face selection and Boundary field navigation stay in TreeNav;
 * this controller only manages the progressive-disclosure shell around them.
 */
export function useTreeNodeActionsController({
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
  pick,
  add,
  emit,
  bindWindowEvents = true,
}) {
  const addMenus = { studio: studioAddOpen, geometry: geometryAddOpen, solver: solverAddOpen, ics: icAddOpen, monitor: monitorAddOpen }
  const addMenuPosition = ref({})
  let addMenuTrigger = null
  let addMenuBounds = null

  function dismissAddMenus() {
    studioAddOpen.value = false
    geometryAddOpen.value = false
    solverAddOpen.value = false
    icAddOpen.value = false
    monitorAddOpen.value = false
    geometryBoundaryContext.value = null
    settingsContext.value = null
  }

  function dismissAddMenusOnKey(event) {
    if (event.key !== 'Escape') return
    const wasOpen = Object.values(addMenus).some(menu => menu.value)
    dismissAddMenus()
    if (wasOpen && addMenuTrigger?.isConnected) addMenuTrigger.focus()
  }

  async function toggleAddMenu(kind, event) {
    const open = !addMenus[kind].value
    dismissAddMenus()
    if (!open) return
    const trigger = event.currentTarget
    addMenuTrigger = trigger
    const rect = trigger.getBoundingClientRect()
    addMenuBounds = rect
    addMenuPosition.value = { left: `${Math.max(8, Math.min(rect.left, window.innerWidth - 200))}px`, top: `${rect.bottom + 4}px` }
    addMenus[kind].value = true
    await nextTick()
    if (!addMenus[kind].value) return
    const menu = document.querySelector(`[data-tree-add-menu="${kind}"]`)
    const height = menu.getBoundingClientRect().height
    addMenuPosition.value.top = `${Math.max(8, Math.min(rect.bottom + 4, window.innerHeight - height - 8))}px`
    await nextTick()
    if (addMenus[kind].value && menu.isConnected) menu.querySelector('button')?.focus({ preventScroll: true })
  }

  function navigateAddMenu(event) {
    const buttons = [...event.currentTarget.querySelectorAll('button:not(:disabled)')]
    const index = buttons.indexOf(document.activeElement)
    const target = { ArrowDown: (index + 1) % buttons.length, ArrowUp: (index - 1 + buttons.length) % buttons.length,
      Home: 0, End: buttons.length - 1 }[event.key]
    if (target === undefined) return
    event.preventDefault()
    buttons[target]?.focus()
  }

  function dismissAddMenuOnFocusOut(event) {
    if (event.relatedTarget?.closest('.tree-add-button')) return
    if (!event.currentTarget.contains(event.relatedTarget)) dismissAddMenus()
  }

  function dismissOnScroll(event) {
    if (event.target?.closest?.('[data-tree-add-menu]') || !Object.values(addMenus).some(menu => menu.value)) return
    const rect = addMenuTrigger.getBoundingClientRect()
    // A queued scroll event from revealing the trigger must not close its new menu.
    if (rect.top !== addMenuBounds.top || rect.left !== addMenuBounds.left) dismissAddMenus()
  }

  function resetForCase() {
    studioAddOpen.value = false
    geometryBoundaryContext.value = null
    settingsContext.value = null
    geometryAddOpen.value = false
    solverAddOpen.value = false
    icAddOpen.value = false
    monitorAddOpen.value = false
    optionalGeometryNodes.sprinklers = false
    optionalGeometryNodes.ignitors = false
    optionalGeometryNodes.materials = false
    optionalSolverNodes.solidPyrolysis = false
    optionalIcNodes.regions = false
    for (const key of Object.keys(optionalMonitorNodes)) optionalMonitorNodes[key] = false
    for (const key of Object.keys(expandedGeometrySources)) delete expandedGeometrySources[key]
    for (const key of Object.keys(expandedGeometryGroups)) delete expandedGeometryGroups[key]
    for (const key of Object.keys(expandedGeometryBodies)) delete expandedGeometryBodies[key]
    for (const key of Object.keys(expandedSurfaceGroups)) delete expandedSurfaceGroups[key]
    expandedDevices.sprinklers = false
    expandedDevices.ignitors = false
    expandedDevices.monitors = false
    for (const source of geometrySources.value) {
      expandedGeometrySources[source.sourceId] = !workflow.configurationDraft
    }
  }

  watch(() => workflow.geometry?.case_path, resetForCase, { immediate: true })
  watch(() => Boolean(workflow.configurationDraft), managed => {
    if (managed) {
      for (const source of geometrySources.value) expandedGeometrySources[source.sourceId] = false
    }
  })

  if (bindWindowEvents) {
    onMounted(() => {
      window.addEventListener('pointerdown', dismissAddMenus)
      window.addEventListener('keydown', dismissAddMenusOnKey)
      window.addEventListener('resize', dismissAddMenus)
      document.addEventListener('scroll', dismissOnScroll, true)
    })
    onBeforeUnmount(() => {
      window.removeEventListener('pointerdown', dismissAddMenus)
      window.removeEventListener('keydown', dismissAddMenusOnKey)
      window.removeEventListener('resize', dismissAddMenus)
      document.removeEventListener('scroll', dismissOnScroll, true)
    })
  }

  function addGeometryNode(kind) {
    studioAddOpen.value = false
    geometryAddOpen.value = false
    if (kind === 'cad') {
      emit('import-cad')
      return
    }
    if (kind === 'sprinklers') {
      if (workflow.configurationDraft) {
        emit('edit-configuration', 'sprinklers')
        return
      }
      optionalGeometryNodes.sprinklers = true
      pick('geom_sprinklers')
      return
    }
    if (kind === 'ignitors') {
      if (workflow.configurationDraft) {
        emit('edit-configuration', 'ignitors')
        return
      }
      optionalGeometryNodes.ignitors = true
      pick('geom_ignitors')
      return
    }
    if (kind === 'materials') {
      if (workflow.configurationDraft) {
        emit('edit-configuration', 'materials')
        return
      }
      optionalGeometryNodes.materials = true
      pick('geom_materials')
      return
    }
    add('geometry')
  }

  function addSolverNode(kind) {
    solverAddOpen.value = false
    if (kind === 'solid-pyrolysis') {
      optionalSolverNodes.solidPyrolysis = true
      pick('solver_physics')
      return
    }
    add('solver')
  }

  function addIcNode(kind) {
    icAddOpen.value = false
    if (kind === 'regions') {
      optionalIcNodes.regions = true
      pick('ic_regions')
      return
    }
    add('ics')
  }

  function addMonitorNode(kind) {
    monitorAddOpen.value = false
    const nodeByKind = {
      xsections: 'monitor_xsections',
      patches: 'monitor_patches',
      probes: 'monitor_probes',
      volumes: 'monitor_volumes',
      clouds: 'monitor_clouds',
      isos: 'monitor_isos',
      snapshots: 'monitor_snapshots',
    }
    if (!nodeByKind[kind]) return
    optionalMonitorNodes[kind] = true
    pick(nodeByKind[kind])
  }

  return {
    dismissAddMenus,
    dismissAddMenusOnKey,
    toggleAddMenu,
    navigateAddMenu,
    dismissAddMenuOnFocusOut,
    addMenuPosition,
    addGeometryNode,
    addSolverNode,
    addIcNode,
    addMonitorNode,
  }
}

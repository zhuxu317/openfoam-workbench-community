import { computed, reactive, watch } from 'vue'

/**
 * Own persistent Simulation Tree expansion state separately from node markup.
 * The controller intentionally contains no Case or navigation semantics.
 */
export function useTreeExpansionController({ freeformActive, sections = () => [
  'geometryStudio', 'geometry', 'mesh', 'physics', 'ics', 'solver', 'monitor', 'results', 'run',
] }) {
  const expanded = reactive({
    geometry: true,
    geometryStudio: true,
    mesh: true,
    physics: true,
    ics: true,
    solver: true,
    monitor: true,
    results: true,
    run: true,
  })
  const expandedDevices = reactive({
    sprinklers: false,
    ignitors: false,
    monitors: false,
  })
  let defaultExpanded = true
  watch(sections, ids => {
    for (const id of ids) {
      if (!Object.hasOwn(expanded, id)) expanded[id] = defaultExpanded
    }
  }, { immediate: true })
  const allExpanded = computed(() => sections().every(id => expanded[id] !== false))

  function revealSection(section) {
    if (Object.hasOwn(expanded, section)) expanded[section] = true
  }

  function toggleAllSections() {
    const next = !allExpanded.value
    defaultExpanded = next
    for (const section of sections()) expanded[section] = next
  }

  watch(freeformActive, active => {
    if (!active) return
    for (const section of Object.keys(expanded)) {
      expanded[section] = section === 'geometry' || section === 'geometryStudio'
    }
  })

  return {
    expanded,
    expandedDevices,
    allExpanded,
    revealSection,
    toggleAllSections,
  }
}

import { computed, ref, watch } from 'vue'

/**
 * Load the server-backed Simulation Tree registry for the active Case.
 * Sequence guarding keeps a slower response from a previous Case from
 * replacing the current navigation model.
 */
export function useCaseNavigation({ api, solverApi, casePath, caseRevision = () => '' }) {
  const http = solverApi || api
  const navigation = ref(null)
  const regionAdvice = ref(null)
  let requestSequence = 0

  function read(path, config = {}) {
    return solverApi ? http.navigation(path, config) :
      http.get('/api/solver/navigation', { ...config, params: { ...config.params, case_path: path } })
  }

  async function loadCaseNavigation(path = casePath()) {
    const request = ++requestSequence
    if (!path) {
      navigation.value = null
      return null
    }
    try {
      const { data } = await read(path)
      const payload = data && typeof data === 'object' ? data : {}
      const nodes = Array.isArray(payload.nodes) ? payload.nodes : []
      if (request === requestSequence) navigation.value = { ...payload, nodes }
      return navigation.value
    } catch (error) {
      if (request === requestSequence) navigation.value = null
      throw error
    }
  }

  watch([casePath, caseRevision], ([path], previous) => {
    if (path !== previous?.[0]) navigation.value = null
    void loadCaseNavigation(path).catch(() => {})
  }, { immediate: true })

  const adviceScope = computed(() => {
    const path = casePath()
    if (!path || path !== navigation.value?.casePath) return ''
    const evidence = navigation.value.nodes.find(node => node.id === 'regions_interfaces')?.sectionEvidence
    return evidence?.advisorAvailable && !evidence.required ? JSON.stringify([path, evidence.facts]) : ''
  })
  watch(adviceScope, async (scope, _, cleanup) => {
    regionAdvice.value = null
    if (!scope) return
    const controller = new AbortController()
    cleanup(() => controller.abort())
    regionAdvice.value = { status: 'pending' }
    const [path, facts] = JSON.parse(scope)
    try {
      const { data } = await read(path, {
        params: { advise_sections: true },
        headers: { 'X-Workbench-UI': '1' },
        signal: controller.signal, timeout: 42000,
      })
      if (controller.signal.aborted) return
      const node = data.nodes?.find(node => node.id === 'regions_interfaces')
      if (data.casePath === path && JSON.stringify(node?.sectionEvidence?.facts) === JSON.stringify(facts))
        regionAdvice.value = node.codexAdvice || null
      else regionAdvice.value = null
    } catch {
      if (!controller.signal.aborted) regionAdvice.value = null
    }
  }, { immediate: true })

  return {
    navigation,
    regionAdvice,
    loadCaseNavigation,
  }
}

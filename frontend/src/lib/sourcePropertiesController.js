import { reactive, watch, onScopeDispose } from 'vue'

/**
 * Own the editable projections of OpenFOAM system dictionaries.
 *
 * The source editor remains a presentation concern in Properties, while this
 * controller owns API writes, response hydration, warning state, and the
 * single in-flight Apply guard.
 */
export function useSourcePropertiesController({
  workflow,
  solverClient,
  solverProfile,
  controlDict,
  caseGeneration = () => 0,
  emit,
  pickError = error => error?.message || String(error),
}) {
  const schemes = reactive({
    ddt: 'Euler',
    grad: 'Gauss linear',
    div_default: 'none',
    div_phi_U: 'Gauss LUST grad(U)',
    div_phi_k: 'Gauss limitedLinear 1',
    laplacian: 'Gauss linear corrected',
    interp: 'linear',
    snGrad: 'corrected',
  })
  const solution = reactive({
    solver_p_rgh: 'GAMG',
    tol_p_rgh: 1e-7,
    solver_U: 'PBiCGStab',
    tol_U: 1e-8,
    solver_h: 'PBiCGStab',
    tol_h: 1e-7,
    nNonOrthoCorr: 0,
    nCorrectors: 2,
  })
  const sourceWarnings = reactive({ controlDict: [], fvSchemes: [], fvSolution: [] })
  const sourceApplyState = reactive({ busy: '', message: '', error: '', target: '' })
  let generation = 0
  watch([() => workflow.geometry?.case_path, caseGeneration], () => {
    generation++
    Object.assign(sourceApplyState, { busy: '', message: '', error: '', target: '' })
  }, { flush: 'sync' })
  onScopeDispose(() => { generation++ })

  function applySourceProperties(payload) {
    const target = payload?.name === 'controlDict'
      ? controlDict
      : payload?.name === 'fvSchemes'
        ? schemes
        : payload?.name === 'fvSolution'
          ? solution
          : null
    if (target) Object.assign(target, payload.properties || {})
    if (payload?.name === 'controlDict' && payload.properties?.application) {
      emit('update', {
        solverConfig: {
          ...(workflow.solverConfig || {}),
          application: payload.properties.application,
        },
      })
    }
    if (payload?.name in sourceWarnings) sourceWarnings[payload.name] = payload.warnings || []
  }

  async function applyPropertiesToSource(name, values) {
    const casePath = workflow.geometry?.case_path
    if (!casePath || sourceApplyState.busy) return
    const stamp = generation
    const expectedRevision = workflow.pluginRevision || null
    const submitted = { ...values }
    const current = () => generation === stamp && workflow.geometry?.case_path === casePath
    sourceApplyState.target = name
    sourceApplyState.busy = name
    sourceApplyState.message = ''
    sourceApplyState.error = ''
    try {
      const { data } = await solverClient.sourceProperties({
        case_path: casePath,
        name,
        application: controlDict.application,
        solver_profile: solverProfile.value,
        properties: submitted,
        expected_revision: expectedRevision,
      })
      if (!current()) return
      if (workflow.pluginRevision && ![expectedRevision, data.saved_revision].includes(workflow.pluginRevision)) {
        sourceApplyState.message = 'Earlier source revision saved; reload the current inputs.'
        return
      }
      const unchanged = JSON.stringify(values) === JSON.stringify(submitted)
      emit('saved-input', { case_path: casePath, revision: data.saved_revision })
      if (unchanged) applySourceProperties(data)
      sourceApplyState.message = `system/${name} updated and validated`
      if (unchanged) emit('draft-change', false)
      else sourceApplyState.message += '; newer edits remain unsaved'
    } catch (error) {
      if (current()) sourceApplyState.error = pickError(error)
    } finally {
      if (current()) sourceApplyState.busy = ''
    }
  }

  return {
    schemes,
    solution,
    sourceWarnings,
    sourceApplyState,
    applySourceProperties,
    applyPropertiesToSource,
  }
}

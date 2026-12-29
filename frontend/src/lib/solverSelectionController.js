import { computed, reactive, ref, watch } from 'vue'
import { inferSolverWizardState, resolveSolverWizard } from '../utils/solverPhysicsWizard.js'
import { resolvePhysicsNodes } from '../utils/openfoamWorkflowRegistry.js'

/**
 * Own the solver selection/physical-decision draft and its capability audit.
 *
 * Properties still owns the form layout, while this controller owns the
 * selected profile, draft wizard state, backend capability request, and the
 * workflow-context commit.  No OpenFOAM dictionaries are written here.
 */
export function useSolverSelectionController({
  workflow,
  solverClient,
  emit,
  controlDict,
  pickError = error => error?.message || String(error),
}) {
  const availableSolvers = ref([])
  const solverProfile = ref(workflow.solverConfig?.profile || 'fm-firefoam-v2306')
  const capabilityBundle = ref(workflow.solverConfig?.capability_bundle || '')
  const firePhase = ref(workflow.solverConfig?.fire_phase || 'free_burn')
  const capabilityStatus = ref(null)
  const capabilityBusy = ref(false)
  const capabilityError = ref('')
  const solverWizardOpen = ref(false)
  const solverWizardDraft = reactive(inferSolverWizardState(workflow))
  const solverWizardNotice = ref('')
  const selectedCandidateId = ref('')
  let auditGeneration = 0

  const solverWizardResult = computed(() => resolveSolverWizard(
    solverWizardDraft,
    workflow,
    availableSolvers.value,
    selectedCandidateId.value,
  ))
  const currentSolverContext = computed(() => {
    const solver = workflow.solver || workflow.solverConfig || {}
    const models = resolvePhysicsNodes(workflow)
    return {
      application: solver.application || 'not selected',
      profile: solver.profile || 'legacy / unresolved',
      models: models.length,
    }
  })
  const selectedWizardProfile = computed(() => availableSolvers.value.find(
    item => item.key === solverWizardDraft.profile,
  ) || null)
  const currentCapabilityProfile = computed(() => availableSolvers.value.find(item => item.key === solverProfile.value))

  function onCapabilityBundleChange() {
    const profile = currentCapabilityProfile.value
    if (!profile?.atomic_bundles?.length) return
    if (capabilityBundle.value && !profile.atomic_bundles.includes(capabilityBundle.value)) return
    if (!['startup', 'free_burn', 'suppression', 'regression'].includes(firePhase.value)) return
    clearAudit()
    emit('update', { solverConfig: {
      ...(workflow.solverConfig || {}),
      application: profile.application,
      profile: profile.key,
      openfoam_version: profile.openfoam_version,
      capability_bundle: capabilityBundle.value || null,
      fire_phase: capabilityBundle.value ? firePhase.value : null,
    } })
  }

  function syncSolverConfig(value) {
    const config = value || {}
    solverProfile.value = Object.hasOwn(config, 'profile') ? config.profile || ''
      : workflow.configurationDraft?.solver_profile || availableSolvers.value[0]?.key || ''
    capabilityBundle.value = config.capability_bundle || ''
    firePhase.value = config.fire_phase || 'free_burn'
    if (config.application && controlDict) controlDict.application = config.application
  }

  watch(() => workflow.solverConfig, syncSolverConfig, { immediate: true, deep: true })
  watch(() => workflow.geometry?.case_path, () => {
    syncSolverConfig(workflow.solverConfig)
    solverWizardOpen.value = false
    clearAudit()
  })

  function openSolverWizard() {
    clearAudit()
    Object.assign(solverWizardDraft, inferSolverWizardState(workflow))
    selectedCandidateId.value = availableSolvers.value.some(item => item.key === solverWizardDraft.profile)
      ? `profile:${solverWizardDraft.profile}` : ''
    solverWizardNotice.value = ''
    solverWizardOpen.value = true
  }

  function cancelSolverWizard() {
    selectedCandidateId.value = ''
    clearAudit()
    Object.assign(solverWizardDraft, inferSolverWizardState(workflow))
    solverWizardOpen.value = false
    solverWizardNotice.value = ''
  }

  function onSolverWizardKeydown(event) {
    if (solverWizardOpen.value && event.key === 'Escape') {
      event.preventDefault()
      cancelSolverWizard()
    }
  }

  function setWizardValue(key, value) {
    selectedCandidateId.value = ''
    clearAudit()
    solverWizardDraft[key] = value
    if (key === 'combustion' || key === 'radiation') {
      solverWizardDraft.energy = solverWizardDraft.energy || value
    }
  }

  function toggleWizardModel(key) {
    setWizardValue(key, !solverWizardDraft[key])
  }

  function selectSolverCandidate(id) {
    if (!solverWizardResult.value.candidates.some(item => item.id === id)) return
    selectedCandidateId.value = id
    clearAudit()
  }

  function clearAudit() {
    auditGeneration++
    capabilityStatus.value = null
    capabilityError.value = ''
    capabilityBusy.value = false
  }

  function applySolverWizard() {
    const result = solverWizardResult.value
    const selected = result.candidate
    const existing = workflow.solverConfig || {}
    const keepBundle = Boolean(selected.key) && (selected.key === existing.profile || selected.atomic_bundles?.includes(existing.capability_bundle))
    solverProfile.value = result.solver.profile || ''
    if (selected?.application && !workflow.configurationDraft && controlDict) {
      controlDict.application = selected.application
    }
    emit('update', {
      solver: result.solver,
      physics: result.physics,
      resolvedPhysicsContext: result.resolvedPhysicsContext,
      solverConfig: {
        ...existing,
        application: result.solver.application,
        profile: result.solver.profile,
        openfoam_version: result.solver.version,
        distribution: result.solver.distribution,
        transient: solverWizardDraft.flowMode === 'transient',
        description: selected?.description || existing.description || '',
        capability_bundle: keepBundle ? existing.capability_bundle || null : null,
        fire_phase: keepBundle ? existing.fire_phase || null : null,
      },
    })
    solverWizardNotice.value = result.uncertain.length
      ? 'Context applied with review flags. No OpenFOAM files were written.'
      : 'Context applied. No OpenFOAM files were written.'
    solverWizardOpen.value = false
  }

  async function loadSolvers() {
    try {
      const res = await solverClient.list()
      availableSolvers.value = res.data.solvers ?? []
      if (!availableSolvers.value.some(item => item.key === solverProfile.value)) {
        solverProfile.value = res.data.default_fire_profile || availableSolvers.value[0]?.key || ''
      }
    } catch {
      // The wizard can still infer a candidate and surface capability review.
    }
  }

  async function refreshCapabilityStatus() {
    const casePath = workflow.geometry?.case_path
    const profile = solverWizardOpen.value ? solverWizardResult.value.candidate.key : solverProfile.value
    if (!casePath || !profile || capabilityBusy.value) return
    const generation = ++auditGeneration
    capabilityBusy.value = true
    capabilityError.value = ''
    try {
      const { data } = await solverClient.capabilityStatus(
        casePath,
        profile,
        profile === solverProfile.value ? capabilityBundle.value || undefined : undefined,
      )
      if (generation === auditGeneration && workflow.geometry?.case_path === casePath) capabilityStatus.value = data
    } catch (error) {
      if (generation === auditGeneration) {
        capabilityStatus.value = null
        capabilityError.value = pickError(error)
      }
    } finally {
      if (generation === auditGeneration) capabilityBusy.value = false
    }
  }

  return {
    availableSolvers,
    solverProfile,
    capabilityBundle,
    firePhase,
    capabilityStatus,
    capabilityBusy,
    capabilityError,
    solverWizardOpen,
    solverWizardDraft,
    solverWizardNotice,
    solverWizardResult,
    currentSolverContext,
    selectedWizardProfile,
    currentCapabilityProfile,
    onCapabilityBundleChange,
    openSolverWizard,
    cancelSolverWizard,
    onSolverWizardKeydown,
    setWizardValue,
    toggleWizardModel,
    selectSolverCandidate,
    applySolverWizard,
    loadSolvers,
    refreshCapabilityStatus,
    syncSolverConfig,
  }
}

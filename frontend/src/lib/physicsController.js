import { computed, reactive, ref, watch } from 'vue'

/**
 * Owns physical-model status and validation-case actions.
 *
 * The controller keeps the solver service boundary and transient request state
 * out of Properties while exposing the derived solid-region targets used by
 * initial-condition editing.
 */
export function usePhysicsController({ workflow, selected, solverClient, emit, pickError }) {
  const physicsStatus = ref(null)
  const physicsBusy = ref(false)
  const physicsError = ref('')
  let statusRead = null

  const initialTargetRegions = computed(() => {
    const targets = new Map([['region0', 'Fluid · region0']])
    for (const source of [physicsStatus.value, workflow.physicalModel]) {
      for (const zone of source?.pyrolysis?.zones || []) {
        if (zone.region) targets.set(zone.region, `Solid · ${zone.region}`)
      }
      for (const material of source?.materials || []) {
        if (material.region) targets.set(material.region, `Solid · ${material.region}`)
      }
    }
    return [...targets].map(([value, label]) => ({ value, label }))
  })

  const solidInitialTargetRegions = computed(() =>
    initialTargetRegions.value.filter(target => target.value !== 'region0')
  )

  const pyrolysisValidation = reactive({
    case_name: 'pyrolysis_pmma_validation',
    end_time: 120,
    delta_t: 0.5,
    write_interval: 10,
    material: {
      name: 'PMMA',
      rho: 1114.7,
      cp: 1462,
      kappa: 0.135,
      pre_exponential_factor: 1.2e6,
      activation_temperature: 11300.57,
      critical_temperature: 400,
      thickness: 0.0234,
      layers: 8,
      incident_heat_flux: 60000,
    },
  })

  async function refreshPhysicsStatus() {
    const casePath = workflow.geometry?.case_path
    if (!casePath || physicsBusy.value) return
    const controller = new AbortController()
    statusRead = controller
    physicsBusy.value = true
    physicsError.value = ''
    try {
      const { data } = await solverClient.physicalModelStatus(casePath, { signal: controller.signal })
      if (statusRead !== controller) return
      physicsStatus.value = data
      emit('physical-model-status', { casePath, status: data })
    } catch (error) {
      if (statusRead === controller) physicsError.value = pickError(error)
    } finally {
      if (statusRead === controller) {
        statusRead = null
        physicsBusy.value = false
      }
    }
  }

  async function createPyrolysisValidationCase() {
    if (physicsBusy.value) return
    physicsBusy.value = true
    physicsError.value = ''
    try {
      const { data } = await solverClient.createPyrolysisValidationCase({
        case_name: pyrolysisValidation.case_name,
        end_time: Number(pyrolysisValidation.end_time),
        delta_t: Number(pyrolysisValidation.delta_t),
        write_interval: Number(pyrolysisValidation.write_interval),
        material: Object.fromEntries(
          Object.entries(pyrolysisValidation.material).map(([key, value]) => [
            key, key === 'name' ? value : Number(value),
          ]),
        ),
        overwrite: false,
      })
      physicsStatus.value = data.physical_model
      emit('update', {
        caseName: 'ui_case',
        geometry: null,
        labels: null,
        labelsViewUrl: null,
        jobId: null,
        solverConfig: workflow.solverConfig,
        bcOverrides: [],
        monitors: {
          cross_sections: [], patch_monitors: [], volume_monitors: [],
          cloud_monitors: [], derived_fields: [], probes: [], iso_surfaces: [],
        },
        initial: { uniform_defaults: [], regions: [] },
        suppression: { enabled: true, sprinklers: [] },
        snapshots: { enabled: false, interval: 100 },
        ...data.workflow_patch,
      })
    } catch (error) {
      physicsError.value = pickError(error)
    } finally {
      physicsBusy.value = false
    }
  }

  watch(() => workflow.geometry?.case_path, () => {
    physicsStatus.value = null
    physicsError.value = ''
    if (statusRead) {
      statusRead.abort()
      statusRead = null
      physicsBusy.value = false
    }
  }, { flush: 'sync' })

  watch(
    [selected, () => workflow.geometry?.case_path],
    ([currentSelected, casePath], previous) => {
      if (currentSelected === 'solver_physics' && casePath &&
          (previous?.[0] !== currentSelected || previous?.[1] !== casePath)) {
        refreshPhysicsStatus()
      }
    },
    { immediate: true },
  )

  return {
    physicsStatus,
    physicsBusy,
    physicsError,
    initialTargetRegions,
    solidInitialTargetRegions,
    pyrolysisValidation,
    refreshPhysicsStatus,
    createPyrolysisValidationCase,
  }
}

import { computed, ref } from 'vue'

/**
 * Owns the material-library boundary and solid-region assignments.
 *
 * The controller keeps library lookup, assignment defaults and material
 * service actions together while Properties remains a view-level adapter.
 */
export function useMaterialController({ workflow, emit, axios, pickError, openScadModules }) {
  const materialLibrary = ref([])
  const materialsBusy = ref(false)
  const materialsMessage = ref('')
  const materialTargets = computed(() => {
    const moduleNames = openScadModules.value
      .map(module => typeof module === 'string' ? module : (module.name || module.module || module.id))
      .filter(Boolean)
    if (moduleNames.length) return moduleNames
    return (workflow.geometry?.patches || []).filter(Boolean)
  })

  async function loadMaterialLibrary() {
    if (materialLibrary.value.length) return
    try {
      const res = await axios.get('/api/materials/library')
      materialLibrary.value = res.data.materials || []
    } catch (e) {
      materialsMessage.value = `Material library unavailable: ${pickError(e)}`
    }
  }

  function suggestedMaterialRecord(target) {
    const name = String(target || '').toLocaleLowerCase()
    const matches = materialLibrary.value.flatMap(material => (
      (material.target_hints || [])
        .map(hint => String(hint).toLocaleLowerCase())
        .filter(hint => hint && name.includes(hint))
        .map(hint => ({ material, score: hint.length }))
    ))
    return matches.sort((left, right) => right.score - left.score)[0]?.material
      || materialLibrary.value[0]
      || null
  }

  function suggestMaterial(target) {
    return suggestedMaterialRecord(target)?.id || ''
  }

  function suggestRegion(target) {
    return suggestedMaterialRecord(target)?.default_region || ''
  }

  function patchMaterials(assignments) {
    emit('update', {
      materials: {
        ...(workflow.materials || {}),
        assignments,
        library_schema: 4,
      },
    })
  }

  function addMaterialAssignment() {
    const assignments = [...(workflow.materials?.assignments || [])]
    const used = new Set(assignments.map(row => row.target))
    const target = materialTargets.value.find(name => !used.has(name)) || `geometry_${assignments.length + 1}`
    const materialId = suggestMaterial(target)
    const material = materialLibrary.value.find(row => row.id === materialId)
    assignments.push({
      target,
      material_id: materialId,
      region: suggestRegion(target),
      thickness: material?.pyrolysis?.default_thickness ?? null,
      layers: material?.pyrolysis?.default_layers ?? null,
      rho: material?.thermal?.rho ?? null,
      cp: material?.thermal?.cp ?? null,
      kappa: material?.thermal?.kappa ?? null,
      char_rho: material?.pyrolysis?.char_rho ?? null,
      char_cp: material?.pyrolysis?.char_cp ?? null,
      char_kappa: material?.pyrolysis?.char_kappa ?? null,
      pre_exponential_factor: material?.pyrolysis?.pre_exponential_factor ?? null,
      activation_temperature: material?.pyrolysis?.activation_temperature ?? null,
      critical_temperature: material?.pyrolysis?.critical_temperature ?? null,
      absorptivity: material?.thermal?.absorptivity ?? null,
      emissivity: material?.thermal?.emissivity ?? null,
      gas_species: material?.pyrolysis?.gas_species || material?.pyrolysis?.gas_surrogate || 'CH4',
      reaction_equation: material?.pyrolysis?.reaction_equation || '',
      calibration_note: '',
    })
    patchMaterials(assignments)
  }

  function updateMaterialAssignment(index, patch) {
    const assignments = (workflow.materials?.assignments || []).map(
      (row, rowIndex) => rowIndex === index ? { ...row, ...patch } : row,
    )
    patchMaterials(assignments)
  }

  function removeMaterialAssignment(index) {
    patchMaterials((workflow.materials?.assignments || []).filter((_, rowIndex) => rowIndex !== index))
  }

  async function applyMaterialAssignments() {
    const casePath = workflow.geometry?.case_path
    if (!casePath || materialsBusy.value) return
    materialsBusy.value = true
    materialsMessage.value = ''
    try {
      const assignments = materialAssignmentsPayload()
      const res = await axios.post('/api/materials/apply', {
        case_path: casePath,
        assignments,
      })
      patchMaterials(res.data.assignments || assignments)
      materialsMessage.value = res.data.warnings?.length
        ? `Saved with ${res.data.warnings.length} region-mesh warning(s).`
        : 'Material assignments saved; all referenced solid regions are present.'
    } catch (e) {
      materialsMessage.value = `Material assignment failed: ${pickError(e)}`
    } finally {
      materialsBusy.value = false
    }
  }

  function materialAssignmentsPayload() {
    return (workflow.materials?.assignments || []).map(row => ({
      ...row,
      region: row.region || null,
      thickness: row.thickness || null,
      layers: row.layers || null,
    }))
  }

  async function buildMaterialRegions() {
    const casePath = workflow.geometry?.case_path
    if (!casePath || materialsBusy.value) return
    materialsBusy.value = true
    materialsMessage.value = ''
    try {
      const res = await axios.post('/api/materials/build-regions', {
        case_path: casePath,
        assignments: materialAssignmentsPayload(),
        overwrite_regions: false,
      }, { timeout: 900_000 })
      patchMaterials(res.data.assignments || materialAssignmentsPayload())
      materialsMessage.value = `Built/applied ${res.data.regions?.length || 0} solid region(s).`
    } catch (e) {
      materialsMessage.value = `Solid-region build failed: ${pickError(e)}`
    } finally {
      materialsBusy.value = false
    }
  }

  return {
    materialLibrary,
    materialsBusy,
    materialsMessage,
    materialTargets,
    loadMaterialLibrary,
    suggestedMaterialRecord,
    suggestMaterial,
    suggestRegion,
    addMaterialAssignment,
    updateMaterialAssignment,
    removeMaterialAssignment,
    applyMaterialAssignments,
    buildMaterialRegions,
  }
}

export function reviewedPatches(workflow = {}) {
  const review = workflow.caseStatus?.boundary_review
  if (!review?.patches?.length || ['manual_box_v1', 'backward_step_v1'].includes(workflow.configurationDraft?.editor_origin)) return []
  if (review.planned && workflow.caseStatus.has_mesh) return []
  if (review.regions?.length || review.planned) return review.patches
  if (workflow.caseStatus.has_mesh || workflow.geometry?.params?.source === 'geometry-studio') return []
  return review.patches
}

export function twoLayerConfiguration(config) {
  const model = config?.region_model
  return config?.solver_profile === 'chtMultiRegionSimpleFoam-v2306'
    && model?.regions?.length === 2 && model.interfaces?.length === 1
    && model.regions.some(r => r.name === 'air' && r.kind === 'fluid')
    && model.regions.some(r => r.name === 'plate' && r.kind === 'solid')
    && model.interfaces[0].kind === 'thermal'
    && ['side_a', 'side_b'].every(side => {
      const end = model.interfaces[0][side]
      return end?.patch === ({ air: 'air_to_plate', plate: 'plate_to_air' })[end?.region] && Boolean(end?.patch)
    })
}

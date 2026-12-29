import { normalizeWorkflowState } from '../utils/workflowState.js'

/**
 * Normalize a child component workflow patch before App applies history and
 * persistence side effects. This function is pure with respect to the input
 * workflow and returns the optional focus target separately.
 */
export function prepareWorkflowPatch(patch = {}, workflow = {}) {
  const focusNode = patch?._focusNode || ''
  let nextPatch = { ...(patch || {}) }
  delete nextPatch._focusNode

  if (Object.hasOwn(nextPatch, 'suppression')) {
    nextPatch = {
      ...nextPatch,
      suppression: normalizeWorkflowState({ suppression: nextPatch.suppression }).suppression,
    }
  }
  if (Object.hasOwn(nextPatch, 'materials')) {
    nextPatch = {
      ...nextPatch,
      materials: normalizeWorkflowState({ materials: nextPatch.materials }).materials,
    }
  }

  const geometry = nextPatch.geometry ?? workflow.geometry
  if (
    ['openscad', 'room_capture', 'freecad'].includes(geometry?.params?.source)
    && (nextPatch.suppression || nextPatch.initial || nextPatch.monitors)
  ) {
    const sceneSettings = geometry.params.scene_settings || {}
    const suppression = nextPatch.suppression ?? workflow.suppression
    const initial = nextPatch.initial ?? workflow.initial
    const monitors = nextPatch.monitors ?? workflow.monitors
    nextPatch = {
      ...nextPatch,
      geometry: {
        ...geometry,
        params: {
          ...geometry.params,
          scene_settings: {
            ...sceneSettings,
            sprinklers: suppression?.sprinklers || [],
            initial_regions: (initial?.regions || []).filter(region => region.role === 'ignition'),
            probes: monitors?.probes || [],
          },
        },
      },
    }
  }

  const changedPatch = Object.fromEntries(Object.entries(nextPatch).filter(([key, value]) =>
    JSON.stringify(workflow[key]) !== JSON.stringify(value),
  ))
  return { patch: changedPatch, focusNode }
}
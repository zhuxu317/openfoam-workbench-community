import { ref } from 'vue'
import { activeResultIdentity, invalidateResultAssets } from '../stores/caseAssets.js'

/**
 * Owns result conversion requests and VTK export state for the Results panel.
 */
export function useResultsController({ workflow, axios, pickError }) {
  const vtkMeta = ref(null)
  const vtkBusy = ref(false)
  const vtkError = ref('')

  async function convertVtk(force = false) {
    if (!workflow.geometry) return
    vtkBusy.value = true
    vtkError.value = ''
    try {
      const casePath = workflow.geometry.case_path
      const res = await axios.post('/api/results/vtk', {
        case_path: casePath,
        force,
      })
      if (force && casePath) invalidateResultAssets(activeResultIdentity(casePath))
      vtkMeta.value = res.data
    } catch (error) {
      vtkError.value = pickError(error)
    } finally {
      vtkBusy.value = false
    }
  }

  return {
    vtkMeta,
    vtkBusy,
    vtkError,
    convertVtk,
  }
}

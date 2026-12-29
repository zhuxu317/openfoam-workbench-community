import axios from 'axios'

export async function meshPartitionedSurface(workflow, signal, progress = () => {}) {
  const casePath = workflow.geometry.case_path
  const params = workflow.geometry.params
  const controls = Object.fromEntries([
    'pad_xy', 'pad_z_bottom', 'pad_z_top', 'cell_size', 'surf_lo', 'surf_hi', 'nproc',
    'mesh_strategy', 'min_refinement_cells', 'n_cells_between_levels', 'check_mesh_mode',
    'surface_snap', 'surface_levels', 'refinement_boxes', 'location_in_mesh', 'harness_id',
    'use_harness_defaults', 'solver_profile', 'surface_film_profile_id',
  ].filter(key => params[key] !== undefined).map(key => [key, params[key]]))
  const { data: job } = await axios.post('/api/openscad/mesh/start', {
    ...controls, case_path: casePath, case_name: casePath.split('/').filter(Boolean).at(-1),
    expected_revision: workflow.pluginRevision || null,
    mesh_backend: 'snappy', surface_film: workflow.suppression?.surface_film === true,
  }, { signal, timeout: 30_000 })
  for (;;) {
    const { data } = await axios.get(`/api/openscad/mesh/status/${job.job_id}`, { signal, timeout: 15_000 })
    progress(data.stage)
    if (data.status === 'done') {
      if (!data.result) throw new Error('Mesh completed without workflow result; reload the Case')
      return data.result
    }
    if (['failed', 'not_found'].includes(data.status)) throw new Error(data.error || 'Mesh job is unavailable')
    await new Promise(resolve => setTimeout(resolve, 1500))
  }
}

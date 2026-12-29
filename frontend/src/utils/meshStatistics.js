const count = value => Number.isInteger(value) && value >= 0 ? value : null
export function meshStatistics(workflow) {
  const geometry = workflow?.geometry || {}, metrics = geometry.params?.mesh_quality?.metrics || {}
  const kind = String(geometry.mesh_kind || '').toLowerCase()
  const finiteVolume = ['blockmesh', 'snappyhexmesh', 'snappy', 'cartesian'].includes(kind)
  const gmsh = kind === 'gmsh'
  const hasMesh = workflow?.caseStatus?.has_mesh === true || Boolean(geometry.mesh_path)
  const observed = workflow?.caseStatus?.mesh_evidence
  const cells = count(observed?.cells) ?? count(metrics.n_cells) ?? count(workflow?.caseStatus?.mesh_cells)
    ?? (finiteVolume || gmsh ? count(geometry.tets) : null)
  const nodes = count(observed?.points) ?? count(metrics.n_points) ?? count(workflow?.caseStatus?.mesh_points)
    ?? (hasMesh && geometry.nodes > 0 ? count(geometry.nodes) : null)
  const modules = geometry.params?.modules
  const triangles = Array.isArray(modules) && modules.length && modules.every(m => count(m.n_triangles) !== null)
    ? modules.reduce((sum, m) => sum + m.n_triangles, 0) : null
  return { cells, nodes, triangles, cellLabel: gmsh ? 'Tetrahedra' : 'Cells',
    cellsSource: observed?.cells != null ? 'Saved checkMesh evidence' : metrics.n_cells != null ? 'checkMesh metrics' : workflow?.caseStatus?.mesh_cells != null ? 'Saved Case mesh count'
      : finiteVolume || gmsh ? 'Mesher response (legacy tets field)' : 'Unavailable',
    rows: [
      ...(nodes !== null ? [{ label: 'Mesh points', value: nodes }] : []),
      ...(hasMesh && cells !== null ? [{ label: gmsh ? 'Tetrahedra' : 'Cells', value: cells }] : []),
      ...(triangles !== null ? [{ label: 'Preview triangles', value: triangles }] : []),
    ],
  }
}

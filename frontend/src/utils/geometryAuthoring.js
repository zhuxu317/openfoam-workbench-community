export function geometryAuthoring(workflow = {}, navigation = null) {
  const params = workflow.geometry?.params || {}
  const nodes = Array.isArray(navigation) ? navigation : navigation?.nodes || []
  const refs = nodes.flatMap(node => node.refs || [])
  const declared = params.source_file || params.sourceFile || ''
  const block = refs.find(ref => /(?:^|\/)blockMeshDict$/.test(ref.path || ref.relative_path || '') && ref.role === 'geometry-source')
  const native = ['blockmesh', 'openfoam-blockmesh'].includes(params.source) || /(?:^|\/)blockMeshDict$/.test(declared)
  const external = Boolean(params.source && !['unknown','native','mesh-only','blockmesh','openfoam-blockmesh'].includes(params.source))
  if (native || !external && block && ['present', 'generated'].includes(block.status)) {
    const path = declared && /(?:^|\/)blockMeshDict$/.test(declared) ? declared : block?.path || block?.relative_path || 'system/blockMeshDict'
    const file = block && (block.path || block.relative_path) === path ? block : { path, role: 'geometry-source', editable: true }
    const pending=workflow.caseStatus?.has_blockmesh===false ||
      (workflow.caseStatus?.has_blockmesh==null && refs.some(ref=>(ref.path || ref.relative_path)===path && ref.status==='missing'))
    return { kind: 'blockmesh', label: 'blockMeshDict', path, pending,
      request: { context: 'geometry', initialPath: path, title: 'Geometry › blockMeshDict',
        fileRefs: [file] } }
  }
  return { kind: 'external-cad', label: 'External CAD' }
}

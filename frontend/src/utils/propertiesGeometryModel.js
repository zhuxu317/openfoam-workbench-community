import { importedGeometryParameters } from './geometryParameterHints.js'

const SCAD_MESH_SOURCES = new Set([
  'openscad',
  'room_capture',
  'freecad',
  'hybrid_imported_cad_openscad',
])

export function hasOnlyRegionalMeshes(workflow) {
  return Boolean(workflow?.caseStatus?.regional_mesh_only &&
    !workflow.caseStatus.mesh_evidence?.preview &&
    !workflow.geometry?.params?.temporary_mesh_preview &&
    !workflow.caseStatus.geometry_studio_revision)
}

export function geometryPresentationState(workflow = {}) {
  const geometry = workflow?.geometry || {}
  const params = geometry.params || {}
  const source = params.source || (hasOnlyRegionalMeshes(workflow) ? 'regional-mesh' : 'parametric_rack')
  return {
    source,
    isOpenFoamTutorial: source === 'openfoam_tutorial',
    isBlockMeshGeometry: source === 'openfoam-blockmesh',
    isOpenScadGeometry: source === 'openscad',
    isFreeCadGeometry: source === 'freecad',
    isHybridGeometry: source === 'hybrid_imported_cad_openscad',
    isGeometryStudio: source === 'geometry-studio',
    isScadMeshGeometry: SCAD_MESH_SOURCES.has(source),
    importedParameters: importedGeometryParameters(geometry),
    blockMeshDimensions: params.blockmesh_summary?.editable_dimensions || [],
    openScadParams: params,
  }
}

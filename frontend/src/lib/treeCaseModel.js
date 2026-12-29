import { formatCount } from '../i18n/index.js'
import { buildGeometryBrowser, draftSurfaceGroups, semanticBodyGroups } from '../utils/geometryBrowser.js'
import { meshStatistics } from '../utils/meshStatistics.js'


const LIVE_MONITOR_EQUATIONS = [
  ['Ux', '#2563eb'],
  ['p_rgh', '#dc2626'],
  ['h', '#f59e0b'],
  ['CH4', '#a855f7'],
]

export function liveMonitorProjection(residuals = [], endTime = 1) {
  const rows = Array.isArray(residuals) ? residuals : []
  const series = []
  for (const [equation, color] of LIVE_MONITOR_EQUATIONS) {
    const points = []
    for (const sample of rows) {
      const residual = sample?.residuals?.[equation]
      if (residual && Number.isFinite(residual.initial) && residual.initial > 0) {
        points.push({ t: sample.time, v: residual.initial })
      }
    }
    if (points.length) series.push({ label: equation, color, points })
  }
  const latest = rows[rows.length - 1] || null
  const time = latest?.time ?? 0
  const progressPct = Math.min(100, Math.max(0, (time / (endTime || 1)) * 100))
  return { series, latest, progressPct }
}


export function caseStepEnabled(workflow = {}) {
  return Boolean(workflow.configurationDraft?.backward_step)
}

export function caseBoxEnabled(workflow = {}) {
  return !workflow.configurationDraft?.backward_step
    && ['pimpleFoam-v2206', 'buoyantPimpleFoam-v2206'].includes(workflow.configurationDraft?.solver_profile)
    && Boolean(workflow.configurationDraft?.geometry)
}

export function configuredBoxBoundaryNames(workflow = {}) {
  if (!caseBoxEnabled(workflow) || workflow.caseStatus?.mesh_boundary_patches?.length) return []
  return (workflow.configurationDraft.boundaries || []).map(row => row.name)
}

export function initialConditionCounts(workflow = {}, stepGeometry = caseStepEnabled(workflow)) {
  return {
    defaults: stepGeometry ? 4 : caseBoxEnabled(workflow)
      ? workflow.configurationDraft.solver_profile === 'buoyantPimpleFoam-v2206' ? 3 : 2
      : workflow.initial?.uniform_defaults?.length ?? 0,
    regions: workflow.initial?.regions?.length ?? 0,
  }
}

export function deviceCounts(workflow = {}) {
  const draft = workflow.configurationDraft
  return {
    ignitors: draft
      ? (draft.ignitors || []).length
      : (workflow.sources || []).filter(source => source.enabled !== false).length,
    sprinklers: draft
      ? (draft.sprinklers || []).length
      : (workflow.suppression?.sprinklers || []).filter(head => head.enabled !== false).length,
    materials: draft
      ? (draft.materials || []).length
      : workflow.materials?.assignments?.length || 0,
  }
}

export function hasSolidPyrolysis(workflow = {}) {
  const physical = workflow.physicalModel || {}
  const legacy = workflow.firePhysicalModel || {}
  return Boolean(
    physical.pyrolysis?.enabled
    || physical.pyrolysis?.zones?.length
    || physical.conjugate_solids?.enabled
    || physical.conjugate_solids?.zones?.length
    || physical.materials?.length
    || legacy.pyrolysis?.enabled
    || legacy.solid_regions?.length
    || legacy.materials?.length,
  )
}

export function geometrySourcesFor(workflow = {}) {
  return (buildGeometryBrowser(workflow) || [])
    .filter(source => source && typeof source === 'object')
    .map(source => ({
      ...source,
      bodies: (Array.isArray(source.bodies) ? source.bodies : [])
        .filter(body => body && typeof body === 'object')
        .map(body => ({ ...body, faces: Array.isArray(body.faces) ? body.faces : [] })),
    }))
    .filter(source => source.bodies.length)
}

export function semanticGroupsFor(workflow = {}) {
  return (semanticBodyGroups(workflow) || [])
    .filter(group => group && typeof group === 'object')
    .map(group => ({
      ...group,
      member_ids: Array.isArray(group.member_ids) ? group.member_ids : [],
      bodies: Array.isArray(group.bodies) ? group.bodies : [],
    }))
}

export function surfaceGroupsFor(workflow = {}) {
  return (draftSurfaceGroups(workflow) || [])
    .filter(group => group && typeof group === 'object')
    .map(group => ({
      ...group,
      bodies: Array.isArray(group.bodies) ? group.bodies : [],
      missing_ids: Array.isArray(group.missing_ids) ? group.missing_ids : [],
    }))
}

export function sourceBodyGroupsFor(workflow = {}, source, groups = semanticGroupsFor(workflow)) {
  if (workflow.configurationDraft) {
    return [{ group_id: `source-bodies:${source.sourceId}`, flat: true, bodies: source.bodies }]
  }
  const normalizedGroups = groups
    .map(group => ({
      ...group,
      bodies: source.bodies.filter(body => group.member_ids.includes(body.stableId)),
    }))
    .filter(group => group.bodies.length)
  const grouped = new Set(normalizedGroups.flatMap(group => group.bodies.map(body => body.stableId)))
  const ungrouped = source.bodies.filter(body => !grouped.has(body.stableId))
  return ungrouped.length
    ? [...normalizedGroups, { group_id: 'ungrouped', name: 'Ungrouped', bodies: ungrouped }]
    : normalizedGroups
}

export function geometrySummaryFor(workflow = {}, geometrySources = geometrySourcesFor(workflow), meshStats = meshStatistics(workflow)) {
  if (caseStepEnabled(workflow)) return 'Configured 2D step'
  const params = workflow.geometry?.params
  if (params?.source === 'openfoam-blockmesh' && params?.dimensionality?.dimensionality === 2) {
    return '2D blockMesh'
  }
  if (!workflow.geometry) return ''
  if (workflow.configurationDraft) {
    const count = geometrySources.reduce((total, source) => total + source.bodies.length, 0)
    return `${count} visual ${count === 1 ? 'body' : 'bodies'}`
  }
  if (meshStats.triangles !== null) return `${formatCount(meshStats.triangles)} preview triangles`
  return `${workflow.geometry.patches?.length || 0} surfaces`
}

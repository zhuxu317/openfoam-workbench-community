export function resultPresentationDefaults(workflow, resultSourceKind, fields = []) {
  const isTwoDimensional = resultSourceKind === 'active'
    && workflow?.geometry?.params?.source === 'openfoam-blockmesh'
    && workflow?.geometry?.params?.dimensionality?.dimensionality === 2
  return {
    showInternalSurface: isTwoDimensional,
    preferredField: isTwoDimensional && fields.includes('T') ? 'T' : null,
    colormap: isTwoDimensional && fields.includes('T') ? 'BlackBody' : null,
  }
}

export function solverResultStateSignature(state) {
  return `${state?.solver_time_count ?? 0}:${state?.solver_latest_time ?? ''}:${state?.solver_latest_mtime_ns ?? 0}`
}

export function hasWrittenSolverResults(state) {
  const latestTime = Number(state?.solver_latest_time)
  return Number.isFinite(latestTime) && latestTime > 0
}

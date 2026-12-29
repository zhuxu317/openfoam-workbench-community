const RESULT_ARTIFACT_ACTIONS = new Set(['report_patch_temperature'])


export function hasCompletedResultArtifact(actions = []) {
  return actions.some(action => RESULT_ARTIFACT_ACTIONS.has(action?.kind))
}

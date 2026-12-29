import axios from 'axios'

function caseParams(casePath, config = {}) {
  return {
    ...config,
    params: { ...(config.params || {}), case_path: casePath },
  }
}

/** HTTP boundary for Workbench service and Codex bridge observations. */
export function createWorkbenchClient(http = axios) {
  return Object.freeze({
    binding: (casePath, config = {}) =>
      http.get('/api/codex-bridge/binding', caseParams(casePath, config)),
    cancelJob: (jobId, config = {}) =>
      http.post('/api/codex-bridge/jobs/' + encodeURIComponent(jobId) + '/cancel', {}, config),
    execute: (payload, config = {}) =>
      http.post('/api/codex-bridge/execute', payload, config),
    caseById: (caseId, config = {}) =>
      http.get('/api/codex-bridge/cases/' + caseId, config),
    editor: (casePath, config = {}) =>
      http.get('/api/codex-bridge/editor', {
        ...config,
        params: { ...(config.params || {}), case_path: casePath },
      }),
    health: (config = {}) => http.get('/api/health', config),
    bridgeInfo: (config = {}) => http.get('/api/codex-bridge/info', config),
  })
}

export const workbenchClient = createWorkbenchClient()

import axios from 'axios'

function caseParams(casePath, config = {}) {
  return {
    ...config,
    params: { ...(config.params || {}), case_path: casePath },
  }
}

/**
 * HTTP boundary for Solver, Physics and Run lifecycle endpoints.
 * The client returns Axios responses unchanged so existing callers keep
 * access to response.data while URL construction stays in one module.
 */
export function createSolverClient(http = axios) {
  return Object.freeze({
    list: (config = {}) => http.get('/api/solver/list', config),
    physicsModels: (config = {}) => http.get('/api/solver/physics-models', config),
    navigation: (casePath, config = {}) =>
      http.get('/api/solver/navigation', caseParams(casePath, config)),
    physicalModelStatus: (casePath, config = {}) =>
      http.get('/api/solver/physical-model-status', caseParams(casePath, { timeout: 30_000, ...config })),
    createPyrolysisValidationCase: (payload, config = {}) =>
      http.post('/api/solver/pyrolysis/validation-case', payload, { timeout: 300_000, ...config }),
    sourceRead: (payload, config = {}) =>
      http.post('/api/solver/source/read', payload, config),
    sourceFields: (payload, config = {}) =>
      http.post('/api/solver/source/fields', payload, config),
    changeBoundaryType: (payload, config = {}) =>
      http.post('/api/solver/source/fields/change', payload, { timeout: 30_000, headers: { 'X-Workbench-UI': '1' }, ...config }),
    sourceCatalog: (payload, config = {}) =>
      http.post('/api/solver/source/catalog', payload, config),
    sourceFileRead: (payload, config = {}) =>
      http.post('/api/solver/source/file/read', payload, config),
    sourceFileWrite: (payload, config = {}) =>
      http.post('/api/solver/source/file/write', payload, { timeout: 30_000, ...config }),
    sourceProperties: (payload, config = {}) =>
      http.post('/api/solver/source/properties', payload, { timeout: 30_000, ...config }),
    validationStatus: (casePath, config = {}) =>
      http.get('/api/solver/validation-status', caseParams(casePath, config)),
    capabilityStatus: (casePath, solverProfile, capabilityBundle, config = {}) =>
      http.get('/api/solver/capability-status', caseParams(casePath, {
        ...config,
        params: {
          ...(config.params || {}),
          solver_profile: solverProfile,
          capability_bundle: capabilityBundle,
        },
      })),
    run: (payload, config = {}) => http.post('/api/solver/run', payload, config),
    prepare: (payload, config = {}) => http.post('/api/solver/prepare', payload, config),
    applyExternalHeatFlux: (payload, config = {}) =>
      http.post('/api/materials/external-heat-flux/apply', payload, config),
    applyAirflow: (payload, config = {}) =>
      http.post('/api/airflow/apply', payload, config),
    applyMonitors: (payload, config = {}) =>
      http.post('/api/monitor/apply', payload, config),
    status: (jobId, config = {}) => http.get('/api/solver/status/' + jobId, config),
    residuals: (jobId, maxPoints = 2000, config = {}) =>
      http.get('/api/solver/residuals/' + jobId, {
        ...config,
        params: { ...(config.params || {}), max_points: maxPoints },
      }),
    residualsByCase: (casePath, maxPoints = 2000, config = {}) =>
      http.get('/api/solver/residuals_by_case', caseParams(casePath, {
        ...config,
        params: { ...(config.params || {}), max_points: maxPoints },
      })),
    pause: (payload, config = {}) => http.post('/api/solver/pause', payload, config),
  })
}

export const solverClient = createSolverClient()

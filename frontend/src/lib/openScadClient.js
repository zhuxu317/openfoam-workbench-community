import axios from 'axios'

/**
 * HTTP boundary for OpenSCAD geometry preparation and mesh jobs.
 *
 * Properties owns OpenSCAD state and presentation; this client owns endpoint
 * paths and operation-specific timeouts so geometry workflows can be tested
 * without importing the component.
 */
export function createOpenScadClient(http = axios) {
  return Object.freeze({
    meshStatus: (jobId, config = {}) =>
      http.get(`/api/openscad/mesh/status/${jobId}`, { timeout: 10_000, ...config }),
    meshLog: (jobId, config = {}) =>
      http.get(`/api/openscad/mesh/log/${jobId}`, { timeout: 10_000, ...config }),
    applyParameters: (payload, config = {}) =>
      http.post('/api/openscad/parameters', payload, { timeout: 60_000, ...config }),
    parameterize: (payload, config = {}) =>
      http.post('/api/openscad/parameterize', payload, { timeout: 300_000, ...config }),
    previewStl: (payload, config = {}) =>
      http.post('/api/openscad/preview_stl', payload, { timeout: 300_000, ...config }),
    startMesh: (payload, config = {}) =>
      http.post('/api/openscad/mesh/start', payload, { timeout: 30_000, ...config }),
    harnesses: (config = {}) =>
      http.get('/api/openscad/harnesses', config),
    selectHarness: (payload, config = {}) =>
      http.post('/api/openscad/harness/select', payload, config),
    devicePresets: (config = {}) =>
      http.get('/api/openscad/device-presets', config),
  })
}

export const openScadClient = createOpenScadClient()

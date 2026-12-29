import axios from 'axios'

/**
 * HTTP boundary for OpenFOAM geometry preparation.
 *
 * Properties owns geometry state and presentation; this client owns endpoint
 * paths and the long-running request timeouts used by geometry operations.
 */
export function createGeometryClient(http = axios) {
  return Object.freeze({
    applyBlockMeshDimensions: (payload, config = {}) =>
      http.post('/api/blockmesh/dimensions', payload, { timeout: 120_000, ...config }),
    meshPreview: (payload, config = {}) =>
      http.post('/api/blockmesh/mesh-preview', payload, { timeout: 300_000, ...config }),
    applyTutorialGeometry: (payload, config = {}) =>
      http.post('/api/geometry/tutorial/apply_geometry', payload, { timeout: 600_000, ...config }),
    generate: (payload, config = {}) =>
      http.post('/api/geometry/generate', payload, { timeout: 600_000, ...config }),
  })
}

export const geometryClient = createGeometryClient()

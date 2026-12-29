import axios from 'axios'

/** HTTP boundary for sprinkler and surface-film preparation. */
export function createSuppressionClient(http = axios) {
  return Object.freeze({
    capabilities: (casePath, config = {}) => http.get('/api/solver/suppression/capabilities', {
      ...config,
      params: { ...(config.params || {}), case_path: casePath },
    }),
    prepareSurfaceFilm: (payload, config = {}) =>
      http.post('/api/solver/suppression/surface-film/prepare', payload, { timeout: 480_000, ...config }),
    predictRti: (payload, config = {}) =>
      http.post('/api/solver/suppression/rti-predict', payload, config),
  })
}

export const suppressionClient = createSuppressionClient()

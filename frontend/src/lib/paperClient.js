import axios from 'axios'

/** HTTP boundary for quantitative paper validation and specification extraction. */
export function createPaperClient(http = axios) {
  return Object.freeze({
    validationProfiles: (config = {}) => http.get('/api/paper/validation-profiles', config),
    prepareQuantitativeProfile: (payload, config = {}) =>
      http.post('/api/paper/prepare-quantitative-profile', payload, config),
    compare: (payload, config = {}) => http.post('/api/paper/compare', payload, config),
    specification: (casePath, config = {}) => http.get('/api/paper/specification', {
      ...config,
      params: { ...(config.params || {}), case_path: casePath },
    }),
    extract: (payload, config = {}) =>
      http.post('/api/paper/extract', payload, { timeout: 480_000, ...config }),
  })
}

export const paperClient = createPaperClient()

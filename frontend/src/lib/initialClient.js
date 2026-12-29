import axios from 'axios'

/** HTTP boundary for initial-condition defaults. */
export function createInitialClient(http = axios) {
  return Object.freeze({
    defaults: (solver, config = {}) =>
      http.get('/api/initial/defaults', {
        ...config,
        params: { ...(config.params || {}), solver },
      }),
  })
}

export const initialClient = createInitialClient()

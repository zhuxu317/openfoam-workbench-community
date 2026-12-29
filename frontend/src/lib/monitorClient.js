import axios from 'axios'

/** HTTP boundary for monitor collection used by validation/reporting flows. */
export function createMonitorClient(http = axios) {
  return Object.freeze({
    collect: (payload, config = {}) => http.post('/api/monitor/collect', payload, config),
  })
}

export const monitorClient = createMonitorClient()

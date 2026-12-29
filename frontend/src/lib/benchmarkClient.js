import axios from 'axios'

/** HTTP boundary for source-backed Benchmark registry and imports. */
export function createBenchmarkClient(http = axios) {
  return Object.freeze({
    list: (config = {}) => http.get('/api/case/benchmark-seeds', config),
    import: (payload, config = {}) => http.post('/api/case/benchmark-seed/import', payload, config),
  })
}

export const benchmarkClient = createBenchmarkClient()

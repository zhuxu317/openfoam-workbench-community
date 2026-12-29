import axios from 'axios'

export function createGeometryStudioClient(http = axios) {
  return Object.freeze({
    capabilities: () => http.get('/api/geometry-studio/capabilities'),
    current: (casePath) => http.get('/api/geometry-studio/current', { params: { case_path: casePath } }),
    examples: () => http.get('/api/geometry-studio/examples'),
    legacySources: casePath => http.get('/api/geometry-studio/legacy-sources', { params: { case_path: casePath } }),
    migrate: payload => http.post('/api/geometry-studio/sessions/migrate', payload, { timeout: 300_000 }),
    sessions: casePath => http.get('/api/geometry-studio/sessions', { params: { case_path: casePath } }),
    open: payload => http.post('/api/geometry-studio/sessions/open', payload, { timeout: 30_000 }),
    get: (casePath, sessionId) => http.get(`/api/geometry-studio/sessions/${encodeURIComponent(sessionId)}`, { params: { case_path: casePath } }),
    operation: payload => http.post('/api/geometry-studio/sessions/operation', payload, { timeout: 300_000 }),
    settings: payload => http.post('/api/geometry-studio/sessions/settings', payload, { timeout: 300_000 }),
    source: payload => http.post('/api/geometry-studio/sessions/source', payload, { timeout: 300_000 }),
    load: payload => http.post('/api/geometry-studio/sessions/load', payload, { timeout: 300_000 }),
    importAsset: form => http.post('/api/geometry-studio/sessions/import', form, { timeout: 300_000 }),
    undo: payload => http.post('/api/geometry-studio/sessions/undo', payload),
    redo: payload => http.post('/api/geometry-studio/sessions/redo', payload),
    validate: payload => http.post('/api/geometry-studio/sessions/validate', payload),
    export: payload => http.post('/api/geometry-studio/sessions/export', payload),
    commit: payload => http.post('/api/geometry-studio/sessions/commit', payload, { timeout: 300_000 }),
    importRevision: payload => http.post('/api/geometry-studio/revisions/import', payload, { timeout: 30_000 }),
    close: payload => http.post('/api/geometry-studio/sessions/close', payload),
    saveAnnotation: payload => http.post('/api/geometry-studio/sessions/annotations', payload, { timeout: 30_000 }),
  })
}

export const geometryStudioClient = createGeometryStudioClient()

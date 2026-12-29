import axios from 'axios'

function caseParams(casePath, config = {}) {
  return {
    ...config,
    params: { ...(config.params || {}), case_path: casePath },
  }
}

function multipartConfig(config = {}, timeout = 600_000) {
  const { headers, ...rest } = config
  return {
    ...rest,
    headers: { 'Content-Type': 'multipart/form-data', ...(headers || {}) },
    timeout: config.timeout ?? timeout,
  }
}

/** HTTP boundary for Case revisions, checkpoints and imports. */
export function createCaseClient(http = axios) {
  return Object.freeze({
    load: (casePath, config = {}) =>
      http.post('/api/case/load', { case_path: casePath }, { timeout: 30_000, ...config }),
    checkpoint: (payload, config = {}) =>
      http.post('/api/case/checkpoint', payload, { timeout: 30_000, ...config }),
    saveServer: (payload, config = {}) =>
      http.post('/api/case/save_server', payload, { timeout: 600_000, ...config }),
    exportArchive: (payload, config = {}) =>
      http.post('/api/case/export', payload, { timeout: 600_000, ...config }),
    openFolder: (payload, config = {}) =>
      http.post('/api/case/open_folder', payload, { timeout: 30_000, ...config }),
    revisions: (casePath, config = {}) =>
      http.get('/api/case/revisions', caseParams(casePath, config)),
    restoreRevision: (casePath, revisionId, config = {}) =>
      http.post('/api/case/restore_revision', null, {
        ...config,
        params: {
          ...(config.params || {}),
          case_path: casePath,
          revision_id: revisionId,
        },
      }),
    importCase: (form, config = {}) =>
      http.post('/api/case/import', form, multipartConfig(config)),
  })
}

export const caseClient = createCaseClient()

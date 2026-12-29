import axios from 'axios'

/** HTTP boundary for vision-assisted boundary labeling. */
export function createVisionClient(http = axios) {
  return Object.freeze({
    autoLabel: (payload, config = {}) =>
      http.post('/api/vision/auto-label', payload, { timeout: 720_000, ...config }),
    cancelAutoLabel: (casePath, config = {}) =>
      http.post('/api/vision/cancel_auto_label', null, {
        params: { case_path: casePath },
        timeout: 5_000,
        ...config,
      }),
  })
}

export const visionClient = createVisionClient()

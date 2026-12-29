const DEFAULT_YACV_VIEWER_URL = '/yacv/index.html'

export function createYacvViewerUrl({ sessionId, casePath, revision, geometryRevision, units = 'm', origin, viewerBase = DEFAULT_YACV_VIEWER_URL }) {
  if (!sessionId || !casePath) return ''
  const baseOrigin = origin || (typeof window !== 'undefined' ? window.location.origin : 'http://127.0.0.1:5177')
  const artifact = new URL('/api/geometry-studio/sessions/' + encodeURIComponent(sessionId) + '/artifact/model.glb', baseOrigin)
  if(geometryRevision){
    if(!/^r\d{6}$/.test(geometryRevision))throw new RangeError('Invalid saved geometry revision')
    artifact.pathname='/api/geometry-studio/revisions/'+geometryRevision+'/artifact/model.glb'
  }
  artifact.searchParams.set('case_path', casePath)
  artifact.searchParams.set('revision', String(revision || 0))
  const viewer = new URL(viewerBase, baseOrigin)
  const lengthScale = { m: 1, cm: 100, mm: 1000 }[units]
  if (!lengthScale) throw new RangeError('Unsupported geometry display unit')
  viewer.searchParams.set('preload', artifact.toString())
  viewer.searchParams.set('loadHelpers', 'false')
  viewer.searchParams.set('environment', 'neutral')
  viewer.searchParams.set('skybox', '')
  viewer.searchParams.set('autoplay', 'false')
  viewer.searchParams.set('lengthUnit', units)
  viewer.searchParams.set('lengthScale', String(lengthScale))
  viewer.searchParams.set('workbench', 'true')
  viewer.searchParams.set('ofw_session', sessionId)
  viewer.searchParams.set('ofw_revision', String(revision))
  return viewer.toString()
}

export { DEFAULT_YACV_VIEWER_URL }


export const YACV_SELECTION_MESSAGE = 'openfoam-workbench/yacv-selection'

export function createYacvSelectionMessage({ sessionId, revision, faceId, bodyId, kind = 'face' }) {
  return {
    type: YACV_SELECTION_MESSAGE,
    session_id: sessionId,
    revision: Number(revision || 0),
    kind,
    face_id: faceId || null,
    ...(kind === 'body' ? { body_id: bodyId || null } : {}),
  }
}

export const YACV_VIEWER_MESSAGE = 'openfoam-workbench/yacv-viewer'

export function parseYacvViewerMessage(event, { origin, source, sessionId, revision } = {}) {
  if (!source || event?.source !== source || event.origin !== origin) return null
  const data = event.data
  if (data?.type !== YACV_VIEWER_MESSAGE || data.session_id !== sessionId || data.revision !== revision) return null
  return data
}

export function parseYacvSelectionMessage(event, { origin, sessionId, revision, faceIds = [] } = {}) {
  if (!event || (origin && event.origin !== origin)) return null
  const data = event.data
  if (!data || data.type !== YACV_SELECTION_MESSAGE) return null
  if (sessionId && data.session_id !== sessionId) return null
  if (revision !== undefined && Number(data.revision) !== Number(revision)) return null
  if (data.kind !== 'face' || !data.face_id || !faceIds.includes(data.face_id)) return null
  return data
}

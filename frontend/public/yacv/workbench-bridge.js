// Workbench owns this adapter; the vendored YACV bundle remains unchanged.
const query = new URLSearchParams(location.search)
const sessionId = query.get('ofw_session')
const revision = Number(query.get('ofw_revision'))
const selectionType = 'openfoam-workbench/yacv-selection'
const viewerType = 'openfoam-workbench/yacv-viewer'
const installed = new WeakSet()
let viewer, pointer, source, selected = []

const scoped = data => data?.session_id === sessionId && data?.revision === revision
const send = data => parent.postMessage({ type: viewerType, session_id: sessionId, revision, ...data }, location.origin)
const faceMaterial = material => /^[A-Za-z][A-Za-z0-9_]*:face:\d+$/.test(material.name)
const materials = () => (viewer?.model?.materials || []).filter(faceMaterial)

function highlight(data) {
  for (const { material, color } of selected) material.pbrMetallicRoughness.setBaseColorFactor(color)
  selected = []
  for (const material of materials()) {
    const matches = data.kind === 'body' ? material.name.startsWith(data.body_id + ':face:') : material.name === data.face_id
    if (!matches) continue
    selected.push({ material, color: Array.from(material.pbrMetallicRoughness.baseColorFactor) })
    material.pbrMetallicRoughness.setBaseColorFactor([1, .42, .04, 1])
  }
}

function ready(element) {
  if (element !== viewer || !element.loaded) return
  source ||= element.src
  if (element.src !== source) { send({ event: 'error', message: 'This model was opened directly in YACV. Import it through Geometry Studio to establish its editing context.' }); return }
  element.dismissPoster()
  send({ event: 'ready', capabilities: { selection: typeof element.materialFromPoint === 'function', capture: typeof element.toDataURL === 'function' }, face_ids: materials().map(material => material.name) })
}

function install() {
  if (viewer?.isConnected) return
  const element = document.querySelector('model-viewer')
  if (!element || installed.has(element)) return
  viewer = element
  installed.add(element)
  element.addEventListener('load', () => ready(element))
  element.addEventListener('error', event => send({ event: 'error', message: `The geometry display artifact could not be loaded: ${event.detail?.sourceError?.message || event.detail?.type || 'viewer error'}` }))
  element.addEventListener('pointerdown', event => { pointer = event.button === 0 ? { x: event.clientX, y: event.clientY } : null }, true)
  element.addEventListener('pointerup', event => {
    const start = pointer; pointer = null
    if (!start || Math.hypot(event.clientX - start.x, event.clientY - start.y) > 5 || !element.loaded || element.src !== source) return
    const material = element.materialFromPoint(event.clientX, event.clientY)
    if (!material || !faceMaterial(material)) return
    const data = { type: selectionType, session_id: sessionId, revision, kind: 'face', face_id: material.name }
    highlight(data)
    parent.postMessage(data, location.origin)
  }, true)
  customElements.whenDefined('model-viewer').then(() => ready(element))
}

if (sessionId && Number.isInteger(revision) && revision > 0 && parent !== window) {
  window.addEventListener('message', async event => {
    if (event.source !== parent || event.origin !== location.origin || !scoped(event.data)) return
    const data = event.data
    if (data.type === selectionType) { if (viewer?.loaded) highlight(data); return }
    if (data.type !== viewerType) return
    if (data.command === 'status') { if (viewer) ready(viewer); return }
    if (data.command !== 'capture' || typeof data.request_id !== 'string') return
    if (!viewer?.loaded || viewer.src !== source) { send({ event: 'capture', request_id: data.request_id, error: 'The scoped geometry is not ready' }); return }
    try {
      const target = viewer, expectedSource = source
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
      if (viewer !== target || viewer.src !== expectedSource || !viewer.loaded) throw new Error('Geometry changed during capture')
      const { theta, phi, radius } = viewer.getCameraOrbit()
      const { x, y, z } = viewer.getCameraTarget()
      send({ event: 'capture', request_id: data.request_id, image: viewer.toDataURL('image/png'),
        camera: { orbit: { theta, phi, radius }, target: { x, y, z }, field_of_view: viewer.getFieldOfView(), coordinate_system: 'glTF Y-up, metres' },
        selected_face_ids: selected.map(item => item.material.name) })
    } catch (error) { send({ event: 'capture', request_id: data.request_id, error: error.message }) }
  })
  const observer = new MutationObserver(install)
  observer.observe(document.documentElement, { childList: true, subtree: true })
  window.addEventListener('pagehide', () => observer.disconnect(), { once: true })
  install()
}

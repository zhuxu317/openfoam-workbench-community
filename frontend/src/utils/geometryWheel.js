import { Vector3 } from 'three'

export function isPanWheel(event) {
  if (event.ctrlKey || event.metaKey) return false
  if (event.shiftKey) return true
  // WheelEvent has no device identity. Keep coarse mouse notches as zoom;
  // horizontal or fine pixel scrolling is normally a trackpad gesture.
  return event.deltaMode === 0 && (event.deltaX !== 0 || Math.abs(event.deltaY) < 50)
}

export function panGeometry(controls, element, dx, dy) {
  const camera = controls.object
  camera.updateMatrixWorld()
  const height = Math.max(1, element.clientHeight)
  const unitsPerPixel = camera.isOrthographicCamera
    ? (camera.top - camera.bottom) / camera.zoom / height
    : 2 * camera.position.distanceTo(controls.target)
      * Math.tan(camera.fov * Math.PI / 360) / height
  const scale = unitsPerPixel * controls.panSpeed
  const offset = new Vector3().setFromMatrixColumn(camera.matrixWorld, 0)
    .multiplyScalar(-dx * scale)
    .addScaledVector(new Vector3().setFromMatrixColumn(camera.matrixWorld, 1), dy * scale)
  camera.position.add(offset)
  controls.target.add(offset)
  controls.update()
}

export function installGeometryWheel(controls, element) {
  const onWheel = event => {
    if (!controls.enabled || !controls.enablePan || !isPanWheel(event)) return
    event.preventDefault()
    event.stopImmediatePropagation()
    controls.dispatchEvent({ type: 'start' })
    const deltaScale = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? element.clientHeight : 1
    panGeometry(controls, element, event.deltaX * deltaScale, event.deltaY * deltaScale)
    controls.dispatchEvent({ type: 'end' })
  }
  // Capture before the zoom listener so pan cannot also zoom.
  element.addEventListener('wheel', onWheel, { capture: true, passive: false })
  return () => element.removeEventListener('wheel', onWheel, true)
}

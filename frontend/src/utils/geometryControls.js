import { EventDispatcher, Quaternion, Vector3 } from 'three'
import { installGeometryWheel, panGeometry } from './geometryWheel.js'

// Rotate about screen axes, including across world Z. Keep zoom, pan and click
// detection on the same captured pointers in both geometry renderers.
export class GeometryControls extends EventDispatcher {
  target = new Vector3()
  enabled = true
  enablePan = true
  panSpeed = 1
  zoomSpeed = 1
  dragged = false

  constructor(camera, element, allowRightPan) {
    super()
    this.object = camera
    const pointers = new Map()
    const previousTouchAction = element.style.touchAction
    element.style.touchAction = 'none'
    const removeWheel = installGeometryWheel(this, element)
    const wheel = event => {
      if (!this.enabled) return
      event.preventDefault()
      this.dispatchEvent({type:'start'})
      const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? element.clientHeight : 1
      this.zoom(Math.pow(.95, -event.deltaY * unit * this.zoomSpeed / 100))
      this.update()
      this.dispatchEvent({type:'end'})
    }
    const down = event => {
      if (!this.enabled || pointers.size >= 2 || (event.button === 2 && !allowRightPan())) return
      const pan = event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey
      element.setPointerCapture(event.pointerId)
      pointers.set(event.pointerId, {x:event.clientX, y:event.clientY, pan})
      this.dragged = pointers.size > 1
      this.dispatchEvent({type:'start'})
    }
    const move = event => {
      const current = pointers.get(event.pointerId)
      if (!current || !this.enabled) return
      const x = event.clientX, y = event.clientY
      const dx = x - current.x, dy = y - current.y
      if ((!dx && !dy) || (!this.dragged && Math.hypot(dx, dy) <= 4)) return
      this.dragged = true
      if (pointers.size === 2) {
        const other = [...pointers.values()].find(point => point !== current)
        const before = Math.hypot(current.x - other.x, current.y - other.y)
        const after = Math.hypot(x - other.x, y - other.y)
        if (before && after) this.zoom(before / after)
        panGeometry(this, element, dx / 2, dy / 2)
      } else if (current.pan) {
        panGeometry(this, element, dx, dy)
      } else {
        this.rotate(dx, dy)
      }
      current.x = x
      current.y = y
    }
    const end = event => {
      if (event.type === 'pointerup') move(event)
      if (pointers.delete(event.pointerId) && !pointers.size) this.dispatchEvent({type:'end'})
    }
    const handlers = {wheel, pointerdown:down, pointermove:move, pointerup:end, pointercancel:end, lostpointercapture:end}
    for (const [type, handler] of Object.entries(handlers)) element.addEventListener(type, handler, {passive:false})
    this.dispose = () => {
      removeWheel()
      for (const [type, handler] of Object.entries(handlers)) element.removeEventListener(type, handler)
      element.style.touchAction = previousTouchAction
    }
  }

  update() {
    this.object.lookAt(this.target)
    this.dispatchEvent({type:'change'})
  }

  rotate(dx, dy) {
    const camera = this.object
    const axis = new Vector3(-dy, -dx, 0).normalize().applyQuaternion(camera.quaternion)
    const turn = new Quaternion().setFromAxisAngle(axis, Math.hypot(dx, dy) * .009)
    camera.position.sub(this.target).applyQuaternion(turn).add(this.target)
    camera.up.set(0, 1, 0).applyQuaternion(camera.quaternion).applyQuaternion(turn)
    this.update()
  }

  zoom(factor) {
    const camera = this.object
    if (camera.isOrthographicCamera) {
      camera.zoom = Math.max(1e-6, Math.min(1e9, camera.zoom / factor))
      camera.updateProjectionMatrix()
    } else {
      camera.position.sub(this.target)
      camera.position.setLength(Math.max(1e-6, Math.min(1e9, camera.position.length() * factor)))
      camera.position.add(this.target)
    }
  }
}

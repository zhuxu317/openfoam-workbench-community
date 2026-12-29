import test from 'node:test'
import assert from 'node:assert/strict'
import { PerspectiveCamera, OrthographicCamera, Vector3 } from 'three'
import { GeometryControls } from '../src/utils/geometryControls.js'
import { isPanWheel } from '../src/utils/geometryWheel.js'

const wheel = (extra = {}) => ({ deltaX: 0, deltaY: 12, deltaMode: 0, ...extra })

test('fine scrolling pans, coarse mouse wheel and pinch keep zoom', () => {
  for (const event of [wheel(), wheel({ deltaX: 80, deltaY: 90 }), wheel({ shiftKey: true, deltaMode: 1 })]) {
    assert.equal(isPanWheel(event), true)
  }
  for (const event of [wheel({ ctrlKey: true }), wheel({ metaKey: true }), wheel({ deltaY: 100 }), wheel({ deltaMode: 1 }), wheel({ deltaMode: 2 })]) {
    assert.equal(isPanWheel(event), false)
  }
})

for (const camera of [new PerspectiveCamera(45, 1, .01, 1000), new OrthographicCamera(-5, 5, 5, -5, .01, 1000)]) {
  test(`${camera.type}: trackpad translates camera and target without rotating or zooming; cleanup removes listener`, () => {
    const listeners = []
    const element = {
      clientHeight: 600, clientWidth: 600, style: {},
      addEventListener: (...args) => listeners.push(args),
      removeEventListener: (type, handler) => { const i = listeners.findIndex(e => e[0] === type && e[1] === handler); if (i >= 0) listeners.splice(i, 1) },
    }
    camera.position.set(8, 9, 10)
    const controls = new GeometryControls(camera, element, () => true)
    controls.update()
    const initialOffset = camera.position.clone().sub(controls.target)
    const orientation = camera.quaternion.clone()
    const zoom = camera.zoom
    let started = 0, changed = 0, stopped = 0
    controls.addEventListener('start', () => started++)
    controls.addEventListener('change', () => changed++)
    const handler = listeners.find(([type, , options]) => type === 'wheel' && options.capture)[1]
    const event = wheel({ deltaX: 18, preventDefault() {}, stopImmediatePropagation() { stopped++ } })
    handler(event)
    assert.ok(controls.target.distanceTo(new Vector3()) > 0)
    assert.ok(camera.position.clone().sub(controls.target).distanceTo(initialOffset) < 1e-10)
    assert.ok(1 - Math.abs(camera.quaternion.dot(orientation)) < 1e-10)
    assert.equal(camera.zoom, zoom)
    assert.equal(started, 1)
    assert.equal(changed, 1)
    assert.equal(stopped, 1)
    controls.enabled = false
    handler(event)
    assert.equal(stopped, 1)
    controls.dispose()
    assert.equal(listeners.some(([type, , options]) => type === 'wheel' && options?.capture), false)
    assert.equal(listeners.length,0)
  })
}

for (const camera of [new PerspectiveCamera(45, 1, .01, 1000), new OrthographicCamera(-5, 5, 5, -5, .01, 1000)]) {
  test(camera.type + ': free rotation crosses Z, retraces exactly and stops at release', () => {
    const element = Object.assign(new EventTarget(), {clientHeight:600, style:{}, setPointerCapture() {}})
    const send = (type,x,y,extra={}) => element.dispatchEvent(Object.assign(new Event(type),
      {pointerId:1, button:0, clientX:x, clientY:y, ...extra}))
    let rightPan = true
    const controls = new GeometryControls(camera, element, () => rightPan)
    controls.target.set(7, 4, 3)
    camera.position.copy(controls.target).add(new Vector3(0, -5, 0))
    camera.up.set(0,0,1)
    controls.update()
    const start = camera.position.clone()
    const orientation = camera.quaternion.clone()
    send('pointerdown',10,10)
    send('pointermove',12,11)
    assert.equal(controls.dragged,false)
    assert.deepEqual(camera.position,start)
    send('pointermove',10,220)
    assert.ok(camera.position.y>controls.target.y)
    assert.ok(camera.up.z<0)
    assert.ok(Math.abs(camera.position.distanceTo(controls.target)-5)<1e-10)
    send('pointermove',78,240)
    send('pointermove',10,220)
    send('pointerup',10,10)
    assert.equal(controls.dragged,true)
    send('pointermove',20,90)
    assert.ok(camera.position.distanceTo(start)<1e-10)
    assert.ok(1-Math.abs(camera.quaternion.dot(orientation))<1e-10)
    send('pointerdown',10,10,{button:1})
    send('pointermove',70,50)
    send('pointercancel',70,50)
    assert.ok(controls.target.distanceTo(new Vector3(7,4,3))>0)
    assert.ok(1-Math.abs(camera.quaternion.dot(orientation))<1e-10)
    const panned = camera.position.clone()
    rightPan = false
    send('pointerdown',10,10,{button:2})
    send('pointerup',40,70)
    assert.deepEqual(camera.position,panned)
    send('pointerdown',0,0)
    send('pointerdown',100,0,{pointerId:2})
    send('pointermove',200,0,{pointerId:2})
    send('pointerup',200,0,{pointerId:2})
    send('pointerup',0,0)
    assert.equal(controls.dragged,true)
    if(camera.isOrthographicCamera) assert.equal(camera.zoom,2)
    else assert.ok(Math.abs(camera.position.distanceTo(controls.target)-2.5)<1e-10)
    controls.dispose()
  })
}

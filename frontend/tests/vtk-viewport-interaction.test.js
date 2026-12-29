import test from 'node:test'
import assert from 'node:assert/strict'
import vtkCamera from '@kitware/vtk.js/Rendering/Core/Camera.js'
import vtkInteractorStyleManipulator from '@kitware/vtk.js/Interaction/Style/InteractorStyleManipulator.js'
import vtkInteractorStyleManipulatorPresets from '@kitware/vtk.js/Interaction/Style/InteractorStyleManipulator/Presets.js'
import { applyViewportInteractionStyle, installVtkWheelPan } from '../src/utils/vtkViewportInteraction.js'

function makeHarness() {
  let handler, removed = false, active = true, rendered = 0, started = 0, stopped = 0
  const camera = vtkCamera.newInstance({ parallelProjection: true })
  camera.setPosition(0, 0, 10)
  camera.setFocalPoint(0, 0, 0)
  camera.setParallelScale(5)
  const element = {
    addEventListener(type, callback, options) {
      assert.equal(type, 'wheel')
      assert.equal(options.capture, true)
      assert.equal(options.passive, false)
      handler = callback
    },
    removeEventListener(type, callback, capture) { removed = type === 'wheel' && callback === handler && capture },
  }
  const dispose = installVtkWheelPan(element, {
    getInteractor: () => ({ getEnabled: () => true, getView: () => ({ getViewportSize: () => [1200, 1200] }), getLightFollowCamera: () => false }),
    getRenderer: () => ({ getActiveCamera: () => camera, resetCameraClippingRange() {} }),
    isActive: () => active, render: () => rendered++, onStart: () => started++,
  })
  const wheel = (extra = {}) => handler({
    target: { tagName: 'CANVAS', clientHeight: 600 }, deltaMode: 0, deltaX: 12, deltaY: 18,
    preventDefault() {}, stopImmediatePropagation() { stopped++ }, ...extra,
  })
  return { camera, wheel, dispose, state: () => ({ removed, rendered, started, stopped }) }
}

test('VTK wheel pans the camera without zoom, ignores pinch and UI input, and cleans up', () => {
  const { camera, wheel, dispose, state } = makeHarness()
  wheel()
  assert.ok(Math.abs(camera.getPosition()[0] + .2) < 1e-10)
  assert.ok(Math.abs(camera.getPosition()[1] - .3) < 1e-10)
  assert.deepEqual(camera.getFocalPoint(), [-.2, .3, 0])
  assert.equal(camera.getDistance(), 10)
  assert.equal(camera.getParallelScale(), 5)
  assert.equal(state().rendered, 1)
  assert.equal(state().started, 1)
  wheel({ ctrlKey: true })
  wheel({ metaKey: true })
  wheel({ deltaX: 0, deltaY: 100 })
  wheel({ target: { tagName: 'INPUT' } })
  assert.equal(state().stopped, 1)
  dispose()
  assert.equal(state().removed, true)
  camera.delete()
})

test('a fast trackpad flick stays a pan, and a pinch breaks straight back out of it', () => {
  const { camera, wheel, state } = makeHarness()
  wheel({ deltaX: 0, deltaY: 12 })
  const beforeFlick = [...camera.getPosition()]
  wheel({ deltaX: 0, deltaY: 140 })          // on its own this reads as a coarse mouse notch
  assert.notDeepEqual([...camera.getPosition()], beforeFlick, 'a flick must still pan')
  assert.equal(camera.getDistance(), 10)
  assert.equal(camera.getParallelScale(), 5, 'a flick must not zoom either')
  const afterFlick = [...camera.getPosition()]
  wheel({ deltaY: -20, ctrlKey: true })      // pinch straight after the flick
  assert.deepEqual([...camera.getPosition()], afterFlick)
  assert.equal(state().stopped, 2, 'only the two pan-classified events are consumed')
  camera.delete()
})

test('a coarse wheel zooms again once the pan gesture has gone quiet', async () => {
  const { camera, wheel, state } = makeHarness()
  wheel()
  await new Promise(resolve => setTimeout(resolve, 200))
  wheel({ deltaX: 0, deltaY: 100 })
  assert.equal(state().stopped, 1)
  camera.delete()
})

test('the shared style keeps the 3D preset and adds exactly the pinch zoom and middle pan', () => {
  const preset = vtkInteractorStyleManipulator.newInstance()
  vtkInteractorStyleManipulatorPresets.applyPreset('3D', preset)
  const interactor = { installed: [], setInteractorStyle(style) { this.installed.push(style) } }
  const style = applyViewportInteractionStyle(interactor)
  assert.equal(interactor.installed.at(-1), style)
  assert.equal(style.getNumberOfMouseManipulators(), preset.getNumberOfMouseManipulators() + 2)
  assert.equal(style.getNumberOfGestureManipulators(), preset.getNumberOfGestureManipulators(),
    'the 3D preset already supplies pinch/pan/roll touch gestures')
  style.delete()
  preset.delete()
})

test('line-mode mouse wheel is not captured by a preceding trackpad pan', () => {
  const { camera, wheel, dispose, state } = makeHarness()
  wheel()
  wheel({ deltaMode: 1, deltaX: 0, deltaY: 3 })
  assert.equal(state().stopped, 1)
  dispose()
  camera.delete()
})

test('an inert viewport never consumes a wheel event', () => {
  const { camera, wheel, state } = makeHarness()
  const element = { addEventListener() {}, removeEventListener() {} }
  let guarded = 0
  installVtkWheelPan(element, {
    getInteractor: () => ({ getEnabled: () => { guarded++; return false } }),
    getRenderer: () => ({ getActiveCamera: () => camera }),
    isActive: () => false, render: () => {},
  })
  assert.equal(guarded, 0)
  assert.equal(state().stopped, 0)
  camera.delete()
})

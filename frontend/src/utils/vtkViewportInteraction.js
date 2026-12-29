import vtkMouseCameraTrackballPanManipulator from '@kitware/vtk.js/Interaction/Manipulators/MouseCameraTrackballPanManipulator.js'
import vtkMouseCameraTrackballZoomManipulator from '@kitware/vtk.js/Interaction/Manipulators/MouseCameraTrackballZoomManipulator.js'
import vtkInteractorStyleManipulator from '@kitware/vtk.js/Interaction/Style/InteractorStyleManipulator.js'
import vtkInteractorStyleManipulatorPresets from '@kitware/vtk.js/Interaction/Style/InteractorStyleManipulator/Presets.js'
import { isPanWheel } from './geometryWheel.js'

// A trackpad flick emits several large-delta events, so one event past the
// pixel threshold is not proof of a mouse notch. Once a gesture reads as a
// pan it keeps reading as one until the gesture goes quiet, which is what a
// pinch (ctrl/meta) is always allowed to break out of.
const PAN_GESTURE_MS = 160

export function applyViewportInteractionStyle(interactor) {
  const style = vtkInteractorStyleManipulator.newInstance()
  vtkInteractorStyleManipulatorPresets.applyPreset('3D', style)
  // vtk resolves a scroll manipulator by exact match on shift/control/alt plus
  // scrollEnabled. The 3D preset binds plain scroll zoom with ctrl off and
  // binds ctrl only to a drag zoom, so a trackpad pinch (ctrl+wheel) matches
  // nothing and the camera silently stays put. Reuse vtk's own zoom
  // manipulator so clipping range, light follow and render stay vtk's job.
  style.addMouseManipulator(
    vtkMouseCameraTrackballZoomManipulator.newInstance({
      control: true, dragEnabled: false, scrollEnabled: true,
    }),
  )
  style.addMouseManipulator(
    vtkMouseCameraTrackballPanManipulator.newInstance({ button: 2 }),
  )
  interactor.setInteractorStyle(style)
  return style
}

export function installVtkWheelPan(element, { getInteractor, getRenderer, isActive, render, onStart = () => {} }) {
  const pan = vtkMouseCameraTrackballPanManipulator.newInstance()
  let panGestureUntil = 0
  const onWheel = event => {
    if (!isActive() || event.target?.tagName !== 'CANVAS') return
    const now = Date.now()
    const pinch = event.ctrlKey || event.metaKey
    const isPan = !pinch && (isPanWheel(event) || (event.deltaMode === 0 && now < panGestureUntil))
    if (!isPan) {
      panGestureUntil = 0
      return
    }
    panGestureUntil = now + PAN_GESTURE_MS
    const interactor = getInteractor()
    if (!interactor?.getEnabled()) return
    const renderer = getRenderer()
    const camera = renderer.getActiveCamera()
    const [width, height] = interactor.getView().getViewportSize(renderer)
    const cssHeight = Math.max(1, event.target.clientHeight)
    const units = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? cssHeight : 1
    const scale = height / cssHeight * units
    event.preventDefault()
    event.stopImmediatePropagation()
    onStart()
    pan.setCenter(...camera.getFocalPoint())
    pan.onButtonDown(interactor, renderer, { x: width / 2, y: height / 2 })
    pan.onMouseMove(interactor, renderer, {
      x: width / 2 + event.deltaX * scale,
      y: height / 2 - event.deltaY * scale,
    })
    render()
  }
  element.addEventListener('wheel', onWheel, { capture: true, passive: false })
  return () => {
    element.removeEventListener('wheel', onWheel, true)
    pan.delete()
  }
}

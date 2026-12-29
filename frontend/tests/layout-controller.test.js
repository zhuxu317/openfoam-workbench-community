import assert from 'node:assert/strict'
import { nextTick } from 'vue'
import { test } from 'node:test'
import { useLayoutController } from '../src/lib/layoutController.js'

function fakeWindow() {
  return {
    innerWidth: 1200,
    innerHeight: 800,
    addEventListener() {},
    removeEventListener() {},
  }
}

function fakeStorage(value = null) {
  let current = value
  return {
    getItem() { return current },
    setItem(_key, next) { current = next },
    read() { return current },
  }
}

test('layout controller restores, clamps and persists panel dimensions', async () => {
  const windowRef = fakeWindow()
  const storage = fakeStorage(JSON.stringify({
    leftWidth: 500,
    rightWidth: 400,
    leftTopHeight: 420,
    leftCollapsed: false,
  }))
  const controller = useLayoutController({ windowRef, storage })
  assert.equal(controller.layout.leftWidth, 500)
  assert.equal(controller.layout.leftTopHeight, 420)
  controller.dragLeft(100)
  controller.dragLeftTop(100)
  await nextTick()
  const saved = JSON.parse(storage.read())
  assert.equal(saved.leftWidth, 600)
  assert.equal(saved.leftTopHeight, 520)
})

test('layout controller applies compact viewport constraints and can reopen the tree', () => {
  const windowRef = fakeWindow()
  const controller = useLayoutController({ windowRef, storage: fakeStorage() })
  windowRef.innerWidth = 500
  windowRef.innerHeight = 400
  controller.onResize()
  assert.equal(controller.layout.leftCollapsed, true)
  assert.equal(controller.layout.leftWidth, 180)
  assert.equal(controller.layout.leftTopHeight, 184)
  controller.openSimulationTree()
  assert.equal(controller.layout.leftCollapsed, false)
})

test('tree separator reserves inspector space and resets against the visible column', async () => {
  const storage = fakeStorage()
  const controller = useLayoutController({ windowRef: fakeWindow(), storage })
  controller.sidebarColumn.value = { clientHeight: 640 }
  controller.onResize()
  controller.dragLeftTop(1000)
  assert.equal(controller.layout.leftTopHeight + controller.splitterHeight + 160, 640)
  controller.dragLeftTop(-1000)
  assert.equal(controller.layout.leftTopHeight, controller.minTreeHeight)
  controller.resetLeftTop()
  await nextTick()
  assert.equal(JSON.parse(storage.read()).leftTopHeight + controller.splitterHeight + 220, 640)
})

test('tree and settings widths preserve the viewport and survive stacked mode', async () => {
  const windowRef = fakeWindow()
  const storage = fakeStorage()
  const ui = useLayoutController({ windowRef, storage })
  assert.equal(ui.columns.value, true)
  ui.resizeTree(20)
  ui.resizeSettings(40)
  const widths = [ui.treeWidth.value, ui.settingsWidth.value]
  const y = ui.layout.leftTopHeight
  windowRef.innerWidth = 860
  ui.onResize()
  assert.ok(ui.sidebarWidth.value + 4 <= 500)
  windowRef.innerWidth = 780
  ui.onResize()
  assert.equal(ui.columns.value, false)
  ui.resizeTree(-10)
  assert.equal(ui.layout.leftTopHeight, y - 10)
  assert.equal(ui.sidebarWidth.value, ui.layout.leftWidth)
  windowRef.innerWidth = 1200
  ui.onResize()
  await nextTick()
  const reopened = useLayoutController({ windowRef, storage })
  assert.deepEqual([reopened.treeWidth.value, reopened.settingsWidth.value], widths)
  reopened.resizeSettings(1000)
  assert.equal(reopened.sidebarWidth.value + 4, windowRef.innerWidth - 360)
  reopened.resetSplit()
  assert.equal(reopened.layout.leftTopHeight, y - 10)
  assert.equal(reopened.layout.treeWidth, null)
})

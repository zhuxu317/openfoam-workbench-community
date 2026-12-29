import { computed, getCurrentInstance, onMounted, onUnmounted, reactive, ref, watch } from 'vue'

const LAYOUT_KEY = 'visioncfd:layout:v3'
const MIN = { left: 180, right: 240, leftTop: 120, properties: 160 }
const DEFAULT_PROPERTIES_HEIGHT = 220
const SPLITTER_HEIGHT = 12

export function useLayoutController({
  windowRef = globalThis.window,
  storage = globalThis.localStorage,
} = {}) {
  const viewportWidth = ref(windowRef.innerWidth)
  const sidebarColumn = ref(null)
  const columnHeight = ref(windowRef.innerHeight - 44)
  const maxTreeHeight = computed(() => Math.max(MIN.leftTop, columnHeight.value - SPLITTER_HEIGHT - MIN.properties))
  const defaultLeftTopHeight = () => clampLeftTop(columnHeight.value - SPLITTER_HEIGHT - DEFAULT_PROPERTIES_HEIGHT)

  const layout = reactive({
    leftWidth: 248,
    treeWidth: null,
    settingsWidth: null,
    rightWidth: 360,
    leftTopHeight: defaultLeftTopHeight(),
    leftCollapsed: false,
  })

  // Keep the stacked split independent so resizing across the breakpoint is reversible.
  const columns = computed(() => viewportWidth.value >= 860)
  const paneBudget = computed(() => viewportWidth.value - 360 - 8)
  const maxTreeWidth = computed(() => Math.max(210, paneBudget.value - 250))
  const treeWidth = computed(() => columns.value
    ? Math.min(maxTreeWidth.value, Math.max(210, layout.treeWidth ?? Math.min(268, Math.round(viewportWidth.value * .213))))
    : layout.leftWidth)
  const maxSettingsWidth = computed(() => Math.max(250, paneBudget.value - treeWidth.value))
  const settingsWidth = computed(() => Math.min(maxSettingsWidth.value,
    Math.max(250, layout.settingsWidth ?? Math.min(348, Math.round(viewportWidth.value * .268)))))
  const sidebarWidth = computed(() => treeWidth.value + (columns.value ? settingsWidth.value + 4 : 0))

  function resizeTree(delta) {
    if (!columns.value) return dragLeftTop(delta)
    layout.treeWidth = Math.min(maxTreeWidth.value, Math.max(210, treeWidth.value + delta))
  }

  function resizeSettings(delta) {
    if (!columns.value) return dragLeft(delta)
    layout.settingsWidth = Math.min(maxSettingsWidth.value, Math.max(250, settingsWidth.value + delta))
  }

  function resetSplit() {
    if (!columns.value) return resetLeftTop()
    layout.treeWidth = layout.settingsWidth = null
  }

  function load() {
    try {
      const saved = JSON.parse(storage?.getItem(LAYOUT_KEY) || 'null')
      if (saved && typeof saved === 'object') Object.assign(layout, saved)
    } catch {}
  }

  function save() {
    try { storage?.setItem(LAYOUT_KEY, JSON.stringify(layout)) } catch {}
  }

  function clampLeft(value) {
    const minimum = windowRef.innerWidth >= 760 ? 224 : MIN.left
    return Math.max(minimum, Math.min(value, windowRef.innerWidth - 360))
  }

  function clampRight(value) {
    const leftSpace = layout.leftCollapsed ? 36 : layout.leftWidth
    return Math.max(MIN.right, Math.min(value, windowRef.innerWidth - leftSpace - 360))
  }

  function clampLeftTop(value) {
    return Math.max(MIN.leftTop, Math.min(value, maxTreeHeight.value))
  }

  function dragLeft(delta) {
    layout.leftWidth = clampLeft(layout.leftWidth + delta)
  }

  function dragRight(delta) {
    layout.rightWidth = clampRight(layout.rightWidth - delta)
  }

  function dragLeftTop(delta) {
    layout.leftTopHeight = clampLeftTop(layout.leftTopHeight + delta)
  }

  function resetLeftTop() {
    layout.leftTopHeight = defaultLeftTopHeight()
  }

  function openSimulationTree() {
    layout.leftCollapsed = false
  }

  function measureColumn() {
    columnHeight.value = sidebarColumn.value?.clientHeight || windowRef.innerHeight - 44
    layout.leftTopHeight = clampLeftTop(layout.leftTopHeight)
  }

  function onResize() {
    viewportWidth.value = windowRef.innerWidth
    measureColumn()
    if (windowRef.innerWidth < 540) layout.leftCollapsed = true
    layout.leftWidth = clampLeft(layout.leftWidth)
    layout.rightWidth = clampRight(layout.rightWidth)
  }

  load()
  watch(layout, save, { deep: true })

  if (getCurrentInstance()) {
    // The toolbar can wrap and project notices can consume additional height.
    watch(sidebarColumn, (column, _, onCleanup) => {
      if (!column) return
      const observer = new ResizeObserver(measureColumn)
      observer.observe(column)
      onCleanup(() => observer.disconnect())
    }, { flush: 'post' })
    onMounted(() => {
      onResize()
      windowRef.addEventListener('resize', onResize)
    })
    onUnmounted(() => windowRef.removeEventListener('resize', onResize))
  }

  return {
    layout,
    columns, treeWidth, maxTreeWidth, settingsWidth, maxSettingsWidth, sidebarWidth,
    resizeTree, resizeSettings, resetSplit,
    sidebarColumn,
    minTreeHeight: MIN.leftTop,
    maxTreeHeight,
    splitterHeight: SPLITTER_HEIGHT,
    resetLeftTop,
    dragLeft,
    dragRight,
    dragLeftTop,
    openSimulationTree,
    onResize,
    clampLeft,
    clampRight,
    clampLeftTop,
  }
}

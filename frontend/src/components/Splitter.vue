<script setup>
import { onBeforeUnmount } from 'vue'
const props = defineProps({
  direction: { type: String, default: 'vertical' }, // 'vertical' splits columns, 'horizontal' splits rows
  doubleClickTitle: { type: String, default: '' },
  position: Number,
})
const emit = defineEmits(['drag', 'drag-end', 'double-click'])

let last = 0
let dragging = false
onBeforeUnmount(up)

function down(e) {
  if (e.button !== 0) return
  dragging = true
  e.preventDefault()
  last = props.direction === 'vertical' ? e.clientX : e.clientY
  document.addEventListener('pointermove', move)
  document.addEventListener('pointerup', up)
  document.addEventListener('pointercancel', up)
  document.body.style.userSelect = 'none'
  document.body.style.cursor = props.direction === 'vertical' ? 'col-resize' : 'row-resize'
}

function move(e) {
  const pos = props.direction === 'vertical' ? e.clientX : e.clientY
  const delta = pos - last
  last = pos
  if (delta !== 0) emit('drag', delta)
}

function up() {
  if (!dragging) return
  dragging = false
  document.removeEventListener('pointercancel', up)
  document.removeEventListener('pointermove', move)
  document.removeEventListener('pointerup', up)
  document.body.style.userSelect = ''
  document.body.style.cursor = ''
  emit('drag-end')
}

function resizeByKey(event) {
  if (props.position == null) return
  const [decrease, increase] = props.direction === 'horizontal' ? ['ArrowUp','ArrowDown'] : ['ArrowLeft','ArrowRight']
  if (event.key === 'Home') emit('double-click')
  else if (event.key === decrease || event.key === increase) {
    emit('drag', event.key === decrease ? -10 : 10)
  } else return
  event.preventDefault()
}
</script>

<template>
  <div
    @pointerdown="down"
    @dblclick.stop="emit('double-click')"
    @keydown="resizeByKey"
    :role="position != null ? 'separator' : undefined"
    :aria-orientation="position != null ? direction : undefined"
    :aria-label="doubleClickTitle || undefined"
    :aria-valuenow="position"
    :tabindex="position != null ? 0 : undefined"
    :title="props.doubleClickTitle"
    class="bg-slate-200 hover:bg-blue-400 active:bg-blue-500 transition-colors flex-none relative group"
    :class="direction === 'vertical'
      ? 'w-1 cursor-col-resize touch-none z-10 focus-visible:bg-blue-500'
      : 'properties-splitter cursor-row-resize'"
  >
    <!-- Wider hit area so the user doesn't have to land exactly on 1 px. -->
    <div v-if="direction === 'vertical'" class="absolute inset-y-0 -left-1 -right-1" />
    <span v-else aria-hidden="true" />
  </div>
</template>

<style scoped>
.properties-splitter {
  display: grid;
  place-items: center;
  touch-action: none;
  border-block: 1px solid #a6b6cd;
  border-bottom-color: #dce4ef;
  background: #edf2f8;
}
.properties-splitter span { width: 38px; height: 4px; border-radius: 3px; background: #71839b; }
.properties-splitter:is(:hover, :focus-visible, :active) { background: #edf5ff; border-color: #2563eb; }
.properties-splitter:is(:hover, :focus-visible, :active) span { background: #2563eb; }
</style>

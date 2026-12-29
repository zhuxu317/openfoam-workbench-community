<script setup>
import { ref, onMounted, onBeforeUnmount, watch } from 'vue'
import ReferenceActions from './ReferenceActions.vue'
const props = defineProps({ reference: { type: Object, required: true }, selected: Boolean })
const emit = defineEmits(['reference', 'select'])
const menu = ref(null)
function close() { menu.value = null }
function choose(target, element = menu.value?.element) { emit('select'); emit('reference', { reference: props.reference, target: 'suggestion', sourceElement: element }); close() }
function open(event) {
  emit('select')
  menu.value = { element: event.currentTarget, x: Math.max(4, Math.min(event.clientX, innerWidth - 224)), y: Math.max(4, Math.min(event.clientY, innerHeight - 90)) }
}
function key(event) { if (event.key === 'Escape') close() }
watch(() => props.reference.id, close)
onMounted(() => {
  document.addEventListener('pointerdown', close)
  document.addEventListener('keydown', key)
  window.addEventListener('wheel', close, true)
  window.addEventListener('resize', close)
})
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', close)
  document.removeEventListener('keydown', key)
  window.removeEventListener('wheel', close, true)
  window.removeEventListener('resize', close)
})
</script>
<template>
  <button type="button" class="block h-full w-full truncate text-inherit"
    :aria-label="`Reference ${reference.label || reference.id}`"
    :aria-pressed="selected"
    title="Click to highlight; double-click to reference; right-click for AI suggestion"
    @pointerdown.stop @click.stop="emit('select')" @dblclick.stop="choose('suggestion', $event.currentTarget)" @keydown.enter.prevent="choose('suggestion', $event.currentTarget)" @keydown.shift.f10.prevent="open"
    @contextmenu.prevent.stop="open"><slot /></button>
  <Teleport to="body">
    <div v-if="menu" role="menu" aria-label="Dimension reference" class="fixed z-[150] w-56 rounded border border-slate-300 bg-white text-slate-800 shadow-lg"
      :style="{ left: `${menu.x}px`, top: `${menu.y}px` }" @pointerdown.stop @contextmenu.prevent.stop>
      <ReferenceActions @choose="choose" />
    </div>
  </Teleport>
</template>

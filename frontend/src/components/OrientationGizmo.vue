<script setup>
import { computed } from 'vue'
import { orientationAxes } from '../utils/cameraViewState'

const props = defineProps({ cameraState: { type: Object, default: null } })
const emit = defineEmits(['view'])
const axes = computed(() => orientationAxes(props.cameraState).map(axis => ({
  ...axis,
  x2: 36 + axis.x * 24,
  y2: 36 + axis.y * 24,
})).sort((a, b) => a.depth - b.depth))
const directions = ['+X', '-X', '+Y', '-Y', '+Z', '-Z']
</script>

<template>
  <div data-testid="orientation-gizmo"
       :data-camera-position="cameraState?.position?.join(',') || ''"
       :data-camera-target="cameraState?.focalPoint?.join(',') || ''"
       :data-camera-up="cameraState?.viewUp?.join(',') || ''"
       :data-camera-projection="cameraState?.parallelProjection ? 'parallel' : 'perspective'"
       :data-camera-parallel-scale="cameraState?.parallelScale ?? ''"
       :data-camera-view-angle="cameraState?.viewAngle ?? ''"
       class="absolute bottom-3 left-3 z-40 w-[86px] rounded-lg border border-slate-300 bg-white/95 p-1.5 shadow-md backdrop-blur select-none"
       @pointerdown.stop @click.stop @dblclick.stop @contextmenu.stop.prevent>
    <svg viewBox="0 0 72 72" class="block h-[66px] w-full" aria-label="XYZ orientation axes">
      <circle cx="36" cy="36" r="3" fill="#475569" />
      <g v-for="axis in axes" :key="axis.axis">
        <line x1="36" y1="36" :x2="axis.x2" :y2="axis.y2"
              :stroke="axis.color" stroke-width="3" stroke-linecap="round" />
        <g role="button" tabindex="0" class="cursor-pointer"
           :aria-label="`View from +${axis.axis}`"
           @click="emit('view', `+${axis.axis}`)"
           @keydown.enter.prevent="emit('view', `+${axis.axis}`)"
           @keydown.space.prevent="emit('view', `+${axis.axis}`)">
          <circle :cx="axis.x2" :cy="axis.y2" r="9" :fill="axis.color" />
          <text :x="axis.x2" :y="axis.y2 + 3.5" text-anchor="middle" fill="white"
                font-size="9" font-family="ui-monospace, monospace" font-weight="700">{{ axis.axis }}</text>
        </g>
      </g>
    </svg>
    <div class="grid grid-cols-3 gap-0.5">
      <button v-for="direction in directions" :key="direction" type="button"
              :aria-label="`View from ${direction}`"
              class="rounded border border-slate-200 bg-white px-0.5 py-0.5 font-mono text-[8px] leading-none text-slate-600 hover:border-blue-400 hover:bg-blue-50 hover:text-blue-700"
              @click="emit('view', direction)">{{ direction }}</button>
    </div>
  </div>
</template>

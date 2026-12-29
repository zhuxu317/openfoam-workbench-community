<script setup>
import { computed, ref } from 'vue'

const props = defineProps({
  // Per-equation series: [{label, color, points: [{t, v}]}]
  series: { type: Array, default: () => [] },
  // chart dimensions
  width: { type: Number, default: 320 },
  height: { type: Number, default: 160 },
  // Y axis label
  yLabel: { type: String, default: 'log₁₀(residual)' },
})

const M = { left: 38, right: 6, top: 6, bottom: 18 }

const plotW = computed(() => props.width - M.left - M.right)
const plotH = computed(() => props.height - M.top - M.bottom)

// Aggregate axis range across all series.
const xRange = computed(() => {
  let lo = Infinity, hi = -Infinity
  for (const s of props.series) {
    for (const p of s.points) {
      if (p.t < lo) lo = p.t
      if (p.t > hi) hi = p.t
    }
  }
  if (!isFinite(lo)) return [0, 1]
  if (lo === hi) hi = lo + 1
  return [lo, hi]
})

const yLogRange = computed(() => {
  let lo = Infinity, hi = -Infinity
  for (const s of props.series) {
    for (const p of s.points) {
      const v = Math.log10(Math.max(p.v, 1e-20))
      if (v < lo) lo = v
      if (v > hi) hi = v
    }
  }
  if (!isFinite(lo)) return [-10, 0]
  if (lo === hi) hi = lo + 1
  // Pad so points don't touch the frame.
  return [Math.floor(lo) - 0.2, Math.ceil(hi) + 0.2]
})

function sx(t) {
  const [lo, hi] = xRange.value
  return M.left + ((t - lo) / (hi - lo)) * plotW.value
}
function sy(v) {
  const [lo, hi] = yLogRange.value
  const logV = Math.log10(Math.max(v, 1e-20))
  return M.top + (1 - (logV - lo) / (hi - lo)) * plotH.value
}

const paths = computed(() =>
  props.series.map(s => ({
    label: s.label,
    color: s.color,
    d: s.points.length < 2
      ? ''
      : s.points.map((p, i) => `${i ? 'L' : 'M'}${sx(p.t).toFixed(1)} ${sy(p.v).toFixed(1)}`).join(' '),
    last: s.points.length ? s.points[s.points.length - 1].v : null,
  })),
)

// Y ticks at integer log decades
const yTicks = computed(() => {
  const [lo, hi] = yLogRange.value
  const ticks = []
  for (let k = Math.ceil(lo); k <= Math.floor(hi); k++) ticks.push(k)
  return ticks
})

const xTicks = computed(() => {
  const [lo, hi] = xRange.value
  const span = hi - lo
  if (span <= 0) return [lo]
  const step = niceStep(span / 4)
  const ticks = []
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) ticks.push(v)
  return ticks
})
function niceStep(s) {
  const exp = Math.floor(Math.log10(s))
  const f = s / 10 ** exp
  const nice = f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10
  return nice * 10 ** exp
}

// Hover crosshair
const hover = ref(null)   // { t, lines: [{label, color, v}] }
function onMove(ev) {
  if (!props.series.length) return
  const rect = ev.currentTarget.getBoundingClientRect()
  const xPx = ev.clientX - rect.left
  const [lo, hi] = xRange.value
  const t = lo + ((xPx - M.left) / plotW.value) * (hi - lo)
  if (t < lo || t > hi) { hover.value = null; return }
  // Find nearest point in each series.
  const lines = props.series.map(s => {
    if (!s.points.length) return null
    let best = s.points[0]
    let bestD = Math.abs(best.t - t)
    for (const p of s.points) {
      const d = Math.abs(p.t - t)
      if (d < bestD) { best = p; bestD = d }
    }
    return { label: s.label, color: s.color, t: best.t, v: best.v }
  }).filter(Boolean)
  hover.value = { t, lines }
}
function onLeave() { hover.value = null }
</script>

<template>
  <div class="relative">
    <svg :width="width" :height="height" class="block"
         @mousemove="onMove" @mouseleave="onLeave">
      <!-- grid -->
      <g class="text-slate-200" stroke="currentColor" stroke-width="0.5">
        <line v-for="(k, i) in yTicks" :key="`yg${i}`"
              :x1="M.left" :x2="M.left + plotW"
              :y1="sy(Math.pow(10, k))" :y2="sy(Math.pow(10, k))" />
        <line v-for="(t, i) in xTicks" :key="`xg${i}`"
              :y1="M.top" :y2="M.top + plotH"
              :x1="sx(t)" :x2="sx(t)" />
      </g>

      <!-- axes -->
      <g class="text-slate-400" stroke="currentColor" stroke-width="1">
        <line :x1="M.left" :x2="M.left" :y1="M.top" :y2="M.top + plotH" />
        <line :x1="M.left" :x2="M.left + plotW" :y1="M.top + plotH" :y2="M.top + plotH" />
      </g>

      <!-- tick labels -->
      <g class="fill-slate-500" font-size="9" font-family="ui-monospace, monospace">
        <text v-for="(k, i) in yTicks" :key="`yl${i}`"
              :x="M.left - 3" :y="sy(Math.pow(10, k)) + 3" text-anchor="end">
          1e{{ k }}
        </text>
        <text v-for="(t, i) in xTicks" :key="`xl${i}`"
              :x="sx(t)" :y="M.top + plotH + 11" text-anchor="middle">
          {{ t.toFixed(2) }}
        </text>
      </g>

      <!-- series -->
      <path v-for="(p, i) in paths" :key="`p${i}`"
            :d="p.d" :stroke="p.color" stroke-width="1.4"
            fill="none" stroke-linejoin="round" stroke-linecap="round" />

      <!-- hover crosshair -->
      <g v-if="hover">
        <line :x1="sx(hover.t)" :x2="sx(hover.t)"
              :y1="M.top" :y2="M.top + plotH"
              stroke="rgba(15, 23, 42, 0.4)" stroke-width="0.8" stroke-dasharray="2 2" />
        <g v-for="(l, i) in hover.lines" :key="`hp${i}`">
          <circle :cx="sx(l.t)" :cy="sy(l.v)" r="2.5"
                  :fill="l.color" stroke="white" stroke-width="0.8" />
        </g>
      </g>
    </svg>

    <!-- hover legend -->
    <div v-if="hover"
         class="absolute -top-1 left-12 bg-slate-900/90 text-white text-[10px] px-2 py-1 rounded font-mono leading-tight pointer-events-none whitespace-nowrap"
         :style="{ left: Math.min(width - 110, Math.max(40, sx(hover.t) + 6)) + 'px' }">
      <div class="text-slate-300">t = {{ hover.t.toFixed(3) }}s</div>
      <div v-for="(l, i) in hover.lines.slice(0, 6)" :key="i" class="flex items-center gap-1.5">
        <span class="inline-block w-1.5 h-1.5 rounded-full" :style="{ background: l.color }"></span>
        <span class="text-slate-200">{{ l.label }}</span>
        <span class="text-slate-300 ml-auto">{{ l.v.toExponential(2) }}</span>
      </div>
    </div>
  </div>
</template>

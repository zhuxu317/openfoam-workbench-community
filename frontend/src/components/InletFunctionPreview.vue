<script setup>
import { computed, ref, watch } from 'vue'
import { inletMeanAt, inletPreviewTime, inletPlotScale, inletPlotTicks, inletPlotTick } from '../utils/inletPreview'

const props = defineProps({ definition: { type: Object, required: true }, endTime: { type: Number, required: true }, cellsY: { type: Number, default: 0 }, compact: Boolean })
const emit = defineEmits(['focus-patch'])
const time = ref(0)
watch([() => props.definition, () => props.compact], () => { time.value = props.compact ? inletPreviewTime(props.definition) : 0 }, { immediate: true })
const samples = computed(() => props.definition.time_values_s_mps || [])
const horizon = computed(() => Math.max(props.endTime || 0, samples.value.at(-1)?.[0] || 0, 0.001))
const mean = computed(() => inletMeanAt(samples.value, Number(time.value)))
const peak = computed(() => mean.value * (props.definition.spatial_profile === 'parabolic_y' ? 1.5 : 1))
const frame = { left: 70, right: 302, top: 16, bottom: 112 }
const velocityScale = computed(() => inletPlotScale([
  ...samples.value.map(row => row[1]), mean.value, peak.value,
]))
const velocityRange = computed(() => velocityScale.value.range)
const vertical = value => frame.bottom - (frame.bottom - frame.top) * (value - velocityRange.value[0]) / (velocityRange.value[1] - velocityRange.value[0])
const horizontal = fraction => frame.left + (frame.right - frame.left) * fraction
const yTicks = computed(() => velocityScale.value.ticks.map(value => ({ value, position: vertical(value) })))
const plots = computed(() => {
  const points = [...samples.value]
  if (points.at(-1)?.[0] < horizon.value) points.push([horizon.value, points.at(-1)?.[1] || 0])
  const timePath = points.map(([t, value], i) => `${i ? 'L' : 'M'} ${horizontal(t / horizon.value)} ${vertical(value)}`).join(' ')
  const profilePath = Array.from({ length: 41 }, (_, i) => {
    const eta = i / 40
    const value = props.definition.spatial_profile === 'parabolic_y' ? 6 * mean.value * eta * (1 - eta) : mean.value
    return `${i ? 'L' : 'M'} ${horizontal(eta)} ${vertical(value)}`
  }).join(' ')
  return [
    { id: 'time', title: 'Mean velocity over time', aria: 'Inlet mean speed versus time: t [s], mean U [m/s]',
      xLabel: 't [s]', yLabel: 'mean U [m/s]', span: horizon.value, path: timePath,
      ticks: inletPlotTicks(0, horizon.value).map(value => ({ value, position: horizontal(value / horizon.value) })) },
    { id: 'space', title: 'Velocity across channel height', aria: 'Inlet speed versus Y position: absolute y [m], Ux [m/s]',
      xLabel: 'y [m]', yLabel: 'Ux [m/s]', span: props.definition.height_m, path: profilePath,
      ticks: inletPlotTicks(props.definition.origin_y_m, props.definition.origin_y_m + props.definition.height_m).map(value => ({ value, position: horizontal((value - props.definition.origin_y_m) / props.definition.height_m) })) },
  ]
})
const discreteMean = computed(() => props.definition.spatial_profile === 'parabolic_y' && props.cellsY > 0
  ? mean.value * (1 + 1 / (2 * props.cellsY * props.cellsY)) : mean.value)
</script>

<template>
  <section class="inlet-preview" :class="{ compact }" data-testid="inlet-physical-preview">
    <div v-if="!compact" class="preview-heading"><strong>Inlet U · +X</strong>
      <button type="button" @click="emit('focus-patch', definition.patch)">{{ definition.patch }} ↗</button></div>
    <p><b>{{ mean.toFixed(4) }} m/s</b> mean · <b>{{ peak.toFixed(4) }} m/s</b> peak at {{ Number(time).toFixed(3) }} s<span v-if="compact"> · +X</span></p>
    <p v-if="!compact">Y origin {{ definition.origin_y_m }} m · height {{ definition.height_m }} m · {{ definition.spatial_profile === 'parabolic_y' ? 'parabolic profile' : 'uniform profile' }}</p>
    <label v-if="!compact">Time <input v-model.number="time" type="range" min="0" :max="horizon" :step="Math.min(0.0001, horizon / 400)" /></label>
    <div class="preview-plots">
      <figure v-for="plot in plots" :key="plot.id" :data-testid="`inlet-${plot.id}-plot`">
        <figcaption>{{ plot.title }}</figcaption>
        <svg viewBox="0 0 320 158" role="img" :aria-label="plot.aria">
          <path :d="`M ${frame.left} ${frame.top} V ${frame.bottom} H ${frame.right}`" class="axis" />
          <g v-for="tick in yTicks" :key="tick.position">
            <line :x1="frame.left" :x2="frame.right" :y1="tick.position" :y2="tick.position" class="grid-line" />
            <line :x1="frame.left - 4" :x2="frame.left" :y1="tick.position" :y2="tick.position" class="axis" />
            <text :x="frame.left - 7" :y="tick.position + 3" text-anchor="end" class="tick">{{ inletPlotTick(tick.value) }}</text>
          </g>
          <g v-for="(tick, index) in plot.ticks" :key="index">
            <line :x1="tick.position" :x2="tick.position" :y1="frame.bottom" :y2="frame.bottom + 4" class="axis" />
            <text :x="tick.position" :y="frame.bottom + 17" :text-anchor="tick.position < frame.left + 8 ? 'start' : tick.position > frame.right - 8 ? 'end' : 'middle'" class="tick">{{ inletPlotTick(tick.value, plot.span) }}</text>
          </g>
          <path :d="plot.path" class="curve" />
          <line v-if="plot.id === 'time'" :x1="horizontal(Number(time) / horizon)" :x2="horizontal(Number(time) / horizon)" :y1="frame.top" :y2="frame.bottom" class="cursor" />
          <text x="180" y="149" text-anchor="middle" class="axis-label">{{ plot.xLabel }}</text>
          <text transform="translate(12 64) rotate(-90)" text-anchor="middle" class="axis-label">{{ plot.yLabel }}</text>
        </svg>
        <div class="plot-legend"><span><i class="curve-key" />Analytic definition</span><span v-if="plot.id === 'time'"><i class="cursor-key" />Current time</span></div>
        <small v-if="plot.id === 'time'">0 to {{ horizon }} s</small>
        <small v-else>Y = {{ definition.origin_y_m }} to {{ definition.origin_y_m + definition.height_m }} m</small>
      </figure>
    </div>
    <p v-if="!compact && definition.spatial_profile === 'parabolic_y' && cellsY > 0" class="subtle">Face-centre area mean on {{ cellsY }} Y cells: {{ discreteMean.toFixed(5) }} m/s; the difference from the analytic mean is sampling error.</p>
    <p class="subtle">Boundary definition preview, not a computed flow field.</p>
  </section>
</template>

<style scoped>
.inlet-preview{border-top:1px solid #d8e0e3;padding:10px 0;color:#213547}.preview-heading{display:flex;align-items:center;justify-content:space-between;gap:8px}.preview-heading strong{font-size:13px}.preview-heading button{border:1px solid #9badb3;padding:3px 7px;border-radius:4px;font-size:11px}.inlet-preview p{margin:4px 0;font-size:12px}.inlet-preview label{display:flex;align-items:center;gap:8px;font-size:12px}.inlet-preview input{flex:1}.preview-plots{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin-top:8px}.preview-plots figure{margin:0;min-width:0}.preview-plots figcaption,.preview-plots small{font-size:11px;color:#47616d}.preview-plots svg{display:block;width:100%;aspect-ratio:320/158}.axis{fill:none;stroke:#91a7b1;stroke-width:1}.curve{fill:none;stroke:#087d83;stroke-width:2.4}.grid-line{stroke:#e1e8eb;stroke-width:.7}.tick{font-size:10px;fill:#47616d}.axis-label{font-size:11px;fill:#213547}.plot-legend{display:flex;flex-wrap:wrap;gap:4px 10px;font-size:10px;color:#47616d}.plot-legend span{display:inline-flex;align-items:center;gap:4px}.plot-legend i{display:inline-block;width:14px;border-top:2px solid #087d83}.plot-legend .cursor-key{border-color:#b85d32}.cursor{stroke:#b85d32;stroke-width:1.5}.subtle{color:#607178}@media(max-width:590px){.preview-plots{grid-template-columns:1fr}}
</style>
<style scoped>
.compact{min-width:0;padding:6px 0}.compact .preview-plots{grid-template-columns:1fr;gap:6px}.compact .preview-heading{flex-wrap:wrap}.compact .preview-heading button{max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.compact input{min-width:0}.compact p{overflow-wrap:anywhere}.compact .preview-plots svg{min-height:138px}
</style>

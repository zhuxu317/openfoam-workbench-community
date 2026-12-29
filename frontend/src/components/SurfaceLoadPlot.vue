<script setup>
import { onMounted, onBeforeUnmount, ref, watch } from 'vue'

const props = defineProps({
  series: { type: Array, required: true },
  selected: { type: Number, default: 0 },
  label: { type: String, required: true },
  xLabel: { type: String, required: true },
  yLabel: { type: String, required: true },
  spatial: { type: Boolean, default: false },
})
const emit = defineEmits(['select'])
const canvas = ref(null)
let observer
let closestPoints = []

function extent(values, proportion = 0) {
  const lo = Math.min(...values)
  const hi = Math.max(...values)
  const padding = hi === lo ? Math.abs(lo) * 0.1 || 1 : (hi - lo) * proportion
  return [lo - padding, hi + padding]
}

function format(value) {
  return Number(value.toPrecision(3)).toString()
}

function draw() {
  const el = canvas.value
  const width = el?.clientWidth
  const height = el?.clientHeight
  if (!width || !height || !props.series[0]?.points.length) return
  const pixelRatio = window.devicePixelRatio || 1
  el.width = width * pixelRatio
  el.height = height * pixelRatio
  const ctx = el.getContext('2d')
  ctx.scale(pixelRatio, pixelRatio)
  let left = 55, right = width - 14, top = 24, bottom = height - 39
  const values = props.series.flatMap(row => row.points)
  const [x0, x1] = extent(values.map(point => point.x), props.spatial ? .07 : 0)
  const [y0, y1] = extent(values.map(point => point.y), props.spatial ? .07 : .08)
  if (props.spatial) {
    const scale = Math.min((right - left) / (x1 - x0), (bottom - top) / (y1 - y0))
    const dx = (right - left - scale * (x1 - x0)) / 2
    const dy = (bottom - top - scale * (y1 - y0)) / 2
    left += dx; right -= dx
    top += dy; bottom -= dy
  }
  const px = x => left + (x - x0) / (x1 - x0) * (right - left)
  const py = y => bottom - (y - y0) / (y1 - y0) * (bottom - top)
  ctx.font = '11px system-ui'
  ctx.fillStyle = '#455468'
  ctx.strokeStyle = '#dce5ef'
  for (let index = 0; index <= 4; index++) {
    const ratio = index / 4
    const x = left + (right - left) * ratio
    const y = bottom - (bottom - top) * ratio
    ctx.beginPath()
    ctx.moveTo(left, y); ctx.lineTo(right, y)
    ctx.moveTo(x, top); ctx.lineTo(x, bottom)
    ctx.stroke()
    ctx.textAlign = 'center'
    ctx.fillText(format(x0 + ratio * (x1 - x0)), x, bottom + 15)
    ctx.textAlign = 'right'
    ctx.fillText(format(y0 + ratio * (y1 - y0)), left - 7, y + 4)
  }
  ctx.textAlign = 'left'
  ctx.fillText(props.yLabel, left, 13)
  ctx.textAlign = 'center'
  ctx.fillText(props.xLabel, (left + right) / 2, height - 6)

  closestPoints = props.series[0].points.map(point => [px(point.x), py(point.y)])
  if (!props.spatial && closestPoints[props.selected]) {
    const [x] = closestPoints[props.selected]
    ctx.strokeStyle = '#8497b2'
    ctx.beginPath()
    ctx.moveTo(x, top); ctx.lineTo(x, bottom)
    ctx.stroke()
  }
  for (const row of props.series) {
    if (!props.spatial) {
      ctx.strokeStyle = row.color
      ctx.setLineDash(row.dashed ? [5, 3] : [])
      ctx.lineWidth = 2
      ctx.beginPath()
      row.points.forEach(({ x, y }, index) => index ? ctx.lineTo(px(x), py(y)) : ctx.moveTo(px(x), py(y)))
      ctx.stroke()
      ctx.setLineDash([])
    }
    row.points.forEach((point, index) => {
      if (!props.spatial && index !== props.selected) return
      ctx.fillStyle = point.color || row.color
      ctx.beginPath()
      ctx.arc(px(point.x), py(point.y), index === props.selected ? 6 : 4, 0, 2 * Math.PI)
      ctx.fill()
      if (index === props.selected) {
        ctx.lineWidth = 1.5
        ctx.strokeStyle = '#17273e'
        ctx.stroke()
      }
    })
  }
}

function pick(event) {
  const rect = canvas.value.getBoundingClientRect()
  let closest = -1
  let distance = Infinity
  closestPoints.forEach(([x, y], index) => {
    const gap = props.spatial ? Math.hypot(event.clientX - rect.left - x, event.clientY - rect.top - y)
      : Math.abs(event.clientX - rect.left - x)
    if (gap < distance) {
      closest = index
      distance = gap
    }
  })
  if (closest >= 0 && (!props.spatial || distance <= 15)) emit('select', closest)
}

onMounted(() => {
  observer = new ResizeObserver(draw)
  observer.observe(canvas.value)
})
onBeforeUnmount(() => observer?.disconnect())
watch(() => [props.series, props.selected, props.label, props.xLabel, props.yLabel], draw, { flush: 'post' })
</script>

<template>
  <canvas ref="canvas" :class="{ spatial }" role="img" :aria-label="label" @click="pick" />
</template>

<style scoped>
canvas { display: block; width: 100%; height: 184px; background: #f8fafc; border: 1px solid #dbe5f0; border-radius: 6px; cursor: crosshair; }
canvas.spatial { height: 220px; }
</style>

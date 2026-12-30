<script setup>
import { computed, nextTick, ref } from 'vue'
import { formatCount } from '../i18n/index.js'
import { stepPreview, gridSegments, stepWindow } from '../lib/stepMeshSketch.js'
import { formatDomainSize } from '../lib/blockDomain.js'
import { setupText as tr } from '../utils/guidedSetup.js'

const props = defineProps({
  design: { type: Object, required: true },
  cells: { type: Array, default: null },
})
const drawing = ref()
const detail = ref(true), grid = ref(true), selection = ref(''), hover = ref('')
const model = computed(() => stepPreview(props.design, props.cells))
const view = computed(() => stepWindow(detail.value))
const active = computed(() => hover.value || selection.value)
const outsideDetail = new Set(['B1','inlet','outlet','upperWallStartup','lowerWallStartup'])
const info = computed(() => {
  const block = model.value.blocks.find(b => b.name === selection.value)
  if (block) return [block.name, block.subdivisions.join(' × '),
    formatCount(block.count) + tr(' cells', ' 个单元')].join(' · ')
  const patch = model.value.patches.find(p => p.name === selection.value)
  if (patch) {
    const type = patch.type === 'empty' ? 'empty · z = ' + (patch.name === 'front' ? 'H' : '0') : patch.type
    return [patch.name, type, formatCount(patch.count) + tr(' faces',' 个面')].join(' · ')
  }
  return tr('6 blocks · 8 patches · one layer in Z','6 个块 · 8 个边界 · Z 向一层')
})
const height = computed(() => model.value.height
  ? 'H = ' + formatDomainSize([model.value.height]) : tr('Check step height H','请核对台阶高度 H'))
const velocity = computed(() => {
  const v = props.design.values?.inlet_speed_m_s
  return Number.isFinite(v) && v > 0 && v <= 100 ? '+X · ' + Number(v.toPrecision(5)) + ' m/s' : '+X'
})
function choose(name) {
  selection.value = name
  hover.value = ''
  if (outsideDetail.has(name)) detail.value = false
}
function showDetail() {
  if (outsideDetail.has(selection.value)) choose('')
  detail.value = true
}
function hit(name) {
  return { cursor: 'pointer', onClick: () => choose(name),
    onPointerenter: () => { hover.value = name }, onPointerleave: () => { hover.value = '' } }
}
function stroke(patch) {
  if (patch.name === active.value) return '#ce5b0a'
  if (patch.name === 'inlet') return '#087e68'
  if (patch.name === 'outlet') return '#1462cf'
  return patch.type === 'symmetryPlane' ? '#8963b6' : '#47627f'
}
function mini([x,y]) { return [(x+130)*3, (9-y)*3] }
function path(lines, project) {
  return lines.map(([a,b]) => 'M'+project(a)+'L'+project(b)).join('')
}
const blocks = computed(() => model.value.blocks.map(block => {
  const [a,b,c,d] = block.corners
  const { left, right, project } = view.value
  const x0 = Math.max(left,a[0]), x1 = Math.min(right,b[0])
  const x = (x0+x1)/2, f = (x-a[0])/(b[0]-a[0])
  const y = ((a[1]+d[1])*(1-f) + (b[1]+c[1])*f)/2
  return { ...block, visible:x0<x1, label:project([x,y]),
    outline:block.corners.map(project).join(' '), mini:block.corners.map(mini).join(' '),
    grid:grid.value && x0<x1 ? path(gridSegments(block),project) : '' }
}))
const patches = computed(() => model.value.patches.filter(p=>p.segments.length).map(p => ({
  ...p, outline:path(p.segments,view.value.project), mini:path(p.segments,mini),
})))
const plane = computed(() => ['front','back'].includes(active.value))
function fill(name) {
  return plane.value ? '#e4e0fc' : name === active.value ? '#b6dbff' : '#eef6ff'
}

async function capture() {
  await nextTick()
  if (!drawing.value) throw new Error(tr('Check the step mesh settings first.', '请先核对台阶网格设置。'))
  const svg = drawing.value.cloneNode(true)
  svg.setAttribute('width', '1500')
  svg.setAttribute('height', '850')
  const url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(svg)], {type:'image/svg+xml'}))
  try {
    const image = new Image()
    image.src = url
    await image.decode()
    const canvas = document.createElement('canvas')
    canvas.width = 1500
    canvas.height = 850
    canvas.getContext('2d').drawImage(image,0,0)
    return canvas.toDataURL('image/png')
  } finally { URL.revokeObjectURL(url) }
}
defineExpose({capture})
</script>

<template>
  <section v-if="model" class="step-sketch" data-testid="step-mesh-sketch">
    <div class="controls">
      <div role="group" :aria-label="tr('View','视图')">
        <button type="button" :aria-pressed="detail" data-testid="step-detail" @click="showDetail">{{ tr('Step','台阶局部') }}</button>
        <button type="button" :aria-pressed="!detail" data-testid="step-full" @click="detail=false">{{ tr('Full domain','完整域') }}</button>
      </div>
      <label><input type="checkbox" v-model="grid" data-testid="step-grid">{{ tr('Grid','分段') }}</label>
      <select :value="selection" data-testid="step-target" :aria-label="tr('Locate a block or patch','定位块或边界')" @change="choose($event.target.value)">
        <option value="">{{ tr('Blocks & patches','块与边界') }}</option>
        <optgroup :label="tr('Blocks','块')">
          <option v-for="block in model.blocks" :key="block.name" :value="block.name">
            {{ block.name }} · {{ block.subdivisions.join(' × ') }}
          </option>
        </optgroup>
        <optgroup :label="tr('Patches','边界')">
          <option v-for="patch in model.patches" :key="patch.name" :value="patch.name">{{ patch.name }}</option>
        </optgroup>
      </select>
    </div>
    <svg ref="drawing" viewBox="0 0 600 340" role="img" :aria-label="tr('Planned step mesh','台阶网格方案')"
      font-family="sans-serif" font-size="16" stroke-linejoin="round" fill="#284568">
      <rect width="600" height="340" fill="white"/>
      <text x="20" y="25" font-weight="600">{{ tr('Plan · ','方案预计 ') + formatCount(model.total) + tr(' cells',' 个单元') }}</text>
      <text x="580" y="25" text-anchor="end">{{ model.size ? formatDomainSize(model.size) : '180 H × 9 H × H' }}</text>

      <g transform="translate(30 43)">
        <polygon v-for="b in blocks" :key="b.name" :points="b.mini" :fill="fill(b.name)" stroke="#849cb6"
          v-bind="hit(b.name)"><title>{{ b.name }}</title></polygon>
        <path v-for="p in patches" :key="p.name" :d="p.mini" :stroke="stroke(p)" fill="none"
          :stroke-width="active===p.name ? 5 : 2.5" v-bind="hit(p.name)"/>
        <rect v-if="detail" :x="mini([view.left,0])[0]" y="-6" :width="(view.right-view.left)*3" height="39"
          fill="#2166d6" fill-opacity=".06" stroke="#2166d6" stroke-dasharray="5 3" pointer-events="none"/>
        <g pointer-events="none" fill="#185cb1">
          <text class="speed" x="79" y="18">{{ velocity }}</text>
          <path d="M244 12H316V8L327 13L316 18V14H244Z"/>
        </g>
        <text class="station" x="0" y="48" text-anchor="middle">−130H</text>
        <text class="station startup" x="60" y="48" text-anchor="middle">−110H</text>
        <text class="station" x="390" y="48" text-anchor="end">0</text>
        <text class="station" x="414" y="48" text-anchor="middle">8H</text>
        <text x="540" y="48" text-anchor="middle">50H</text>
      </g>

      <svg :x="detail?30:22" y="102" :width="detail?540:556" height="178" :viewBox="detail?'0 -8 540 178':'-8 -8 556 178'" overflow="hidden">
        <g v-for="b in blocks" :key="b.name" v-show="b.visible" v-bind="hit(b.name)" :data-block="b.name">
          <title>{{ b.name + ' · ' + b.subdivisions.join(' × ') }}</title>
          <polygon :points="b.outline" :fill="fill(b.name)" stroke="#6382a1" stroke-width="1.6"/>
          <path v-if="b.grid" :d="b.grid" stroke="#7699b8" stroke-width=".7" fill="none" pointer-events="none"/>
          <g :transform="'translate('+b.label+')'" pointer-events="none">
            <rect x="-11" y="-7.5" width="22" height="15" rx="3" :fill="active===b.name?'#125cc0':'white'" fill-opacity=".95"/>
            <text y="5" text-anchor="middle" font-size="14" font-weight="600" :fill="active===b.name?'white':'#294d76'">{{ b.name }}</text>
          </g>
        </g>
        <g v-for="p in patches" :key="p.name" v-bind="hit(p.name)" :data-patch="p.name">
          <title>{{ p.name }}</title>
          <path :d="p.outline" fill="none" :stroke="stroke(p)" :stroke-width="active===p.name ? 5 : 2.6"
            :stroke-dasharray="p.type==='symmetryPlane' ? '7 3' : null"/>
          <path :d="p.outline" fill="none" stroke="transparent" stroke-width="12"/>
        </g>
      </svg>

      <text x="20" y="300" font-weight="600">{{ height }}</text>
      <text x="310" y="300" text-anchor="middle">{{ (view.left<0?'−':'') + Math.abs(view.left) + 'H … ' + view.right + 'H' }}</text>
      <text x="580" y="300" text-anchor="end">{{ detail ? tr('XY to scale','XY 等比例') : tr('Y ×','Y 放大 ×') + view.stretch }}</text>
      <text data-testid="step-selection" x="300" y="327" font-weight="600" text-anchor="middle">{{ info }}</text>
    </svg>
    <p>{{ model.template ? tr('Template divisions', '模板分段') : tr('Planned divisions','方案分段') }}
      · {{ tr('Preview only. No mesh generated here.', '仅预览，未在此生成网格。') }}</p>
  </section>
  <p v-else role="alert">{{ tr('Check the six step mesh divisions.', '请核对台阶网格的六项分段。') }}</p>
</template>

<style scoped>
.step-sketch{min-width:0;display:grid;align-content:center;gap:8px;color:#284568;container-type:inline-size}
.controls,.controls>div,.controls label{display:flex;align-items:center}
.controls{gap:10px;flex-wrap:wrap}
.controls label{gap:5px;font-size:13px}
.controls input{accent-color:#205dd0}
.controls button,.controls select{background:white;border:1px solid #c2d1e2;padding:6px 9px;cursor:pointer;font-size:13px;color:inherit;min-height:34px}
.controls button:first-child{border-radius:6px 0 0 6px}
.controls button+button{border-radius:0 6px 6px 0;border-left:0}
.controls button[aria-pressed=true]{color:#1454b3;background:#e5efff}
.controls select{flex:1;max-width:100%;min-width:150px;border-radius:6px}
.step-sketch>svg{display:block;width:100%;max-height:430px}
p{font-size:12px;margin:0;text-align:center;color:#536987}
@container (max-width:465px){
  .step-sketch>svg{font-size:21px}
  .station,.speed{font-size:18px}
}
@container (max-width:360px){
  .step-sketch>svg{font-size:24px}
  .station,.speed{font-size:19px}
  .startup{display:none}
  .controls{justify-content:space-between;gap:6px}.controls select{flex-basis:100%}
}
</style>

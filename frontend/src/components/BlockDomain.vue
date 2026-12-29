<script setup>
import { blockRay, blockHit, domainBlocks, inBox, sectionPieces } from '../utils/samplingPicking.js'
import { computed, ref, onMounted, onBeforeUnmount } from 'vue'
import { RotateCcw } from '@lucide/vue'
import { formatDomainSize, initialBasis, domainFrame, projectDomain, rotateDomain } from '../lib/blockDomain'
import { samplingIssue } from '../utils/postProcessingObjects.js'
import { setupText as tr } from '../utils/guidedSetup'
import SectionHelp from './SectionHelp.vue'
const props=defineProps({model:Object,patch:String,grid:Boolean,draft:Boolean,native:Boolean,stale:Boolean,samplingLocation:Object})
const emit=defineEmits(['select','grid'])
const basis=ref(initialBasis()), zoom=ref(1), stretch=ref(false)
const thin=computed(()=>props.model.size[2]*4<Math.max(...props.model.size))
const viewport=ref(null), dimensions=ref([900,440])
let resize
onMounted(()=>{
  resize=new ResizeObserver(([entry])=>{
    const {width:w,height:h}=entry.contentRect
    if(w>0 && h>0) dimensions.value=[w,h]
  })
  resize.observe(viewport.value)
})
onBeforeUnmount(()=>resize?.disconnect())
const frame=computed(()=>domainFrame(props.model,thin.value&&stretch.value?3:1,...dimensions.value))
const view=computed(()=>projectDomain(props.model,frame.value,basis.value,props.grid))
const blocks=computed(()=>domainBlocks(props.model))
const reference = computed(() => {
  const location = props.samplingLocation
  if (!location || location.kind==='patch' || samplingIssue(location) || !blocks.value.length) return null
  const { min, size } = props.model
  const originInside = blocks.value.some(box=>inBox(location.origin,box))
  const pieces=sectionPieces(location,blocks.value)
  if (location.kind==='point' ? !originInside || location.region && location.region!=='region0' : !pieces.length) return null
  const project = p => {
    const delta = p.map((v,i) => (v - min[i] - size[i]/2) * (i===2 && thin.value && stretch.value ? 3 : 1))
    return [450,220].map((c,i) => c + frame.value.scale * delta.reduce((s,v,j) => s + v*basis.value[i][j],0))
  }
  const center = originInside ? location.origin :
    min.map((_,i) => pieces[0].reduce((sum,p) => sum + p[i],0) / pieces[0].length)
  const [x,y] = project(center)
  let angle = null
  if (location.kind === 'plane') {
    const [u,v] = project(center.map((c,i) => c + size[0] * location.normal[i]/Math.hypot(...location.normal)))
    if (Math.hypot(u-x,v-y) > 1e-5) angle = Math.atan2(v-y,u-x)*180/Math.PI
  }
  return {x,y,angle,originInside,polygons:pieces.map(points=>points.map(project).join(' '))}
})
const arrow=computed(()=>{
  const x=basis.value[0][0],y=basis.value[1][0]
  return Math.hypot(x,y)>.01 ? Math.atan2(y,x)*180/Math.PI : null
})
const selected=computed(()=>props.model.patches.find(p=>p.name===props.patch))
const sizes=computed(()=>formatDomainSize(props.model.size))
const role=p=>({inlet:tr('Inlet','入口'),outlet:tr('Outlet','出口'),wall:tr('Wall','壁面'),symmetry:tr('Symmetry','对称面'),empty:tr('Empty','空面')})[p.role] || p.role
const color=p=>p.role==='inlet'?'#059669':p.role==='outlet'?'#2563eb':'#6885a4'
const velocity=computed(()=>props.model.patches.find(p=>p.role==='inlet')?.velocity)
const detail=computed(()=>{
  const p=selected.value
  if(!p)return ''
  if(Array.isArray(p.velocity))return 'U = ('+p.velocity.join(' ')+') m/s'
  if(Number.isFinite(p.pressure))return 'p = '+p.pressure+' '+(p.unit==='m2/s2'?'m²/s²':p.unit||'')
  return ''
})
function reset(){drag=null; basis.value=initialBasis(); zoom.value=1}
let drag
function down(e){
  if(!e.isPrimary||e.button!==0)return
  drag={x:e.clientX,y:e.clientY,id:e.pointerId,patch:e.target.dataset.patch}
  e.currentTarget.setPointerCapture(e.pointerId)
}
function move(e){
  if(!drag||drag.id!==e.pointerId)return
  const dx=e.clientX-drag.x,dy=e.clientY-drag.y
  if(Math.hypot(dx,dy)<4 && !drag.moved)return
  drag.moved=true
  basis.value=rotateDomain(basis.value,dx,dy)
  drag.x=e.clientX;drag.y=e.clientY
}
function cancel(e){if(drag?.id===e.pointerId) drag=null}
function up(e){
  if(!drag||drag.id!==e.pointerId)return
  move(e)
  if(drag.patch&&!drag.moved) emit('select',drag.patch)
  drag=null
}
function samplingFrame() {
  const svg = viewport.value?.querySelector('svg')
  if (!svg) return null
  if (!blocks.value.length) return {error:tr('This domain requires manual coordinates. Depth picking requires convex blocks with planar faces.', '当前计算域请手填坐标。深度拾取需要由平面围成的凸形分块。')}
  const model = props.model
  const rect = svg.getBoundingClientRect()
  const { width, height } = rect
  const camera = { basis:basis.value, zoom:zoom.value, stretch:thin.value && stretch.value ? 3 : 1,
    scale:frame.value.scale, center:model.min.map((x,i)=>x+model.size[i]/2),
    span:Math.hypot(...model.size)*3, width, height }
  function capture() {
    const copy = svg.cloneNode(true)
    copy.setAttribute('width',width)
    copy.setAttribute('height',height)
    return 'data:image/svg+xml;charset=utf-8,'+encodeURIComponent(new XMLSerializer().serializeToString(copy))
  }
  return { mode:'domain', camera, rect, capture, identity:JSON.stringify([model.vertices,model.surface,props.grid]),
    bounds:{min:model.min,max:model.min.map((x,i)=>x+model.size[i])}, blocks:blocks.value,
    project:(u,w)=>blockRay(camera,u,w), hit:ray=>blockHit(ray,model) }
}

defineExpose({ samplingFrame, reset})
</script>

<template>
  <section data-testid="block-domain" :data-cells="model.total" :data-patch="selected?.name || ''" class="domain">
    <header>
      <strong>{{ grid?tr('Estimated mesh','预计网格'):tr('Domain','计算域') }}</strong>
      <span>{{ model.estimateOnly?tr('Estimate only','仅估算'):native?'blockMeshDict':draft?tr('Draft','草稿'):tr('Saved settings','已保存配置') }}</span>
      <span v-if="stale" class="warning">{{ native?tr('Mesh match unverified','网格对应关系待核对'):tr('Previous mesh outdated','旧网格已过期') }}</span>
      <SectionHelp :label="tr('Domain preview','计算域预览')" :summary="tr('Drag to rotate. Scroll to zoom. Select a face or use the list. These are planned boundaries, not generated patches.','拖动旋转，滚轮缩放。点击面或用列表选择。这里显示计划边界，实际面以生成的网格为准。')" />
      <div class="tools">
        <button type="button" :aria-pressed="grid" @click="emit('grid',!grid)">{{ tr('Grid','网格线') }}</button>
        <button v-if="thin" type="button" :aria-pressed="stretch" @click="stretch=!stretch">Z {{ stretch?'3×':'1×' }}</button>
        <button type="button" :aria-label="tr('Reset view','重置视角')" @click="reset"><RotateCcw :size="14"/></button>
      </div>
    </header>
    <div class="size">{{ sizes }}
      <span v-if="stretch && thin">{{ tr('Display only · Z ×3','仅显示 Z ×3') }}</span>
    </div>
    <div class="view" ref="viewport">
      <svg viewBox="0 0 900 440" role="img" :aria-label="sizes" @pointerdown="down" @pointermove="move" @pointerup="up"
        @pointercancel="cancel" @lostpointercapture="cancel" @wheel.prevent="zoom=Math.min(6,Math.max(.45,zoom*Math.exp(-$event.deltaY*.001)))">
        <g :transform="'translate(450 220) scale('+zoom+') translate(-450 -220)'">
          <g v-for="face in view.surface" :key="face.id">
            <polygon :data-patch="face.patch.name" :points="face.points" :fill="color(face.patch)"
              :fill-opacity="['inlet','outlet'].includes(face.patch.role)?.36:face.front?.12:.04"
              :stroke="color(face.patch)" :stroke-opacity="face.front?1:.45" vector-effect="non-scaling-stroke"/>
            <path v-if="face.lines" :d="face.lines" stroke="#517599" stroke-opacity=".68" stroke-width=".8" vector-effect="non-scaling-stroke" fill="none" pointer-events="none"/>
          </g>
          <polygon v-for="face in view.surface.filter(f=>f.patch.name===patch)" :key="'active'+face.id"
            :points="face.points" stroke="#bb5809" fill="#f59e0b" fill-opacity=".32" stroke-width="2.5" pointer-events="none" vector-effect="non-scaling-stroke"/>
          <g v-if="reference" pointer-events="none" :data-sampling-reference="samplingLocation.id"
             :data-sampling-origin="JSON.stringify(samplingLocation.origin)" :data-sampling-normal="JSON.stringify(samplingLocation.normal)">
            <polygon v-for="(points,i) in reference.polygons" :key="i" :points="points" fill="#2563eb" fill-opacity=".26"
              stroke="#1d4ed8" stroke-width="2" vector-effect="non-scaling-stroke" />
            <g :transform="'translate('+reference.x+' '+reference.y+')'">
              <path v-if="reference.angle!==null" :transform="'rotate('+reference.angle+')'" d="M0 0H44M34 -6L44 0L34 6"
                    fill="none" stroke="#1d4ed8" stroke-width="3"/>
              <circle v-if="reference.originInside" r="5" fill="#1d4ed8" stroke="white" stroke-width="1.5"/>
            </g>
          </g>
        </g>
      </svg>
      <div class="flow" v-if="velocity?.length===3 && velocity[0]>0 && !velocity[1] && !velocity[2]">
        <svg v-if="arrow!==null" width="44" height="44" viewBox="0 0 44 44" aria-hidden="true"><path :transform="'rotate('+arrow+' 22 22)'"
          d="M4 22H39M31 15L39 22L31 29" fill="none" stroke="currentColor" stroke-width="2.5" /></svg>
        +X · {{ velocity[0] }} m/s
      </div>
    </div>
    <footer>
      <div class="counts">
        <span v-if="model.blocks.length===1">{{ model.blocks[0].cell_counts.join(' × ') }}</span>
        <span v-else>{{ model.blocks.length }} {{ tr('blocks','块') }}</span>
        <strong>{{ tr('Estimated','预计') }} {{ model.total.toLocaleString() }} {{ tr('cells','单元') }}</strong>
        <span v-if="grid && view.stride>1">{{ tr('Grid lines sampled','网格线已抽稀') }}</span>
      </div>
      <label>{{ tr('Planned face','计划面') }}
        <select :value="selected?.name || ''" @change="emit('select',$event.target.value)">
          <option value="" disabled>{{ tr('Select face','选择边界') }}</option>
          <option v-for="p in model.patches" :key="p.name" :value="p.name">{{ p.name }} · {{ role(p) }}</option>
        </select>
      </label>
      <span v-if="selected" :style="{color:color(selected)}">{{ role(selected) }} {{ detail }}</span>
      <template v-else>
        <button v-for="p in model.patches.filter(p=>['inlet','outlet'].includes(p.role))" :key="p.name" :style="{color:color(p)}" @click="emit('select',p.name)">● {{ role(p) }}</button>
      </template>
    </footer>
  </section>
</template>
<style scoped>
.domain{background:white;position:absolute;inset:0;display:flex;flex-direction:column;color:#33465e;font-size:13px;padding:12px 14px;overflow:auto;z-index:43}
header,.tools,.counts,footer,label,.flow{display:flex;align-items:center;flex-wrap:wrap;gap:8px}
header>span,.size{color:#546984}.size{margin-top:4px;font-variant-numeric:tabular-nums}.warning,.size span{color:#92400e}
.tools{margin-left:auto;gap:4px}button,select{min-height:30px;border:1px solid #d0ddeb;border-radius:5px;background:white;padding:4px 8px}
button:hover,button[aria-pressed=true]{color:#174bb5;border-color:#8fb4f7;background:#eff6ff}
.view{position:relative;flex:1;min-height:144px}.view>svg{width:100%;height:100%;position:absolute;inset:0;touch-action:none;cursor:grab}.view>svg:active{cursor:grabbing}
polygon[data-patch]{cursor:pointer}polygon[data-patch]:hover{stroke-width:2;fill-opacity:.38}
.flow{position:absolute;left:0;bottom:0;pointer-events:none;color:#08785e;background:#ffffffde;padding-right:8px;border-radius:6px;font-weight:600}
footer{border-top:1px solid #dce4ef;padding-top:9px}.counts{width:100%;font-variant-numeric:tabular-nums}
label,select{max-width:100%;min-width:0}select{width:min(220px,100%)}footer span{overflow-wrap:anywhere}
</style>

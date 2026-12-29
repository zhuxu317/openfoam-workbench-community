<script setup>
import {computed,nextTick,onBeforeUnmount,onMounted,ref,shallowRef,watch} from 'vue'
import {Crosshair, Download, Sparkles, X} from '@lucide/vue'
import {setupText as tr} from '../utils/guidedSetup.js'
import {uiText} from '../i18n/index.js'
import {finitePoint, validNormal} from '../utils/postProcessingObjects.js'
import {depthIntervals, epsilon, lineNormal, passesClip, rayAt, selectedBlocks, samplingValidity} from '../utils/samplingPicking.js'
import PropertyRow from './PropertyRow.vue'

const props=defineProps({request:{type:Object,required:true},readFrame:{type:Function,required:true}})
const emit=defineEmits(['candidate','close','reference'])
const row=props.request.row
const section=row.kind==='plane'
const frame=shallowRef(null), layer=ref(null), shot=ref(''), rect=ref({})
const message=ref(''), stale=ref(false), waiting=ref(false), verifying=ref(false)
const candidate=ref(null), hit=ref(null), mark=ref(null), intervals=ref([]), interval=ref(0), depth=ref(50)
const axis=ref(validNormal(row.normal) && row.normal.join(',')!=='1,0,0'?'custom':'X')
const volumetric=ref(false), stroke=ref(null)
const region=computed(()=>selectedBlocks(frame.value?.blocks,row.region))
const previewOnly=computed(()=>frame.value?.mode!=='mesh')
const warning=computed(()=>{
  if (!candidate.value) return ''
  const problem=samplingValidity(candidate.value,frame.value.blocks,frame.value.bounds)
  if (problem==='outside') return tr('Outside this region. Adjust depth or position.','点在区域外，请调整深度或坐标。')
  if (problem==='noIntersection') return tr('Section misses this region. Change position or normal.','截面与区域不相交，请调整位置或法向。')
  if (problem) return uiText('results.'+problem)
  if (!passesClip(candidate.value.origin,frame.value.clip)) return tr('Position is clipped. Adjust the cut or pick again.','位置已被裁掉，请调整裁剪或重新拾取。')
  return ''
})
const surface=computed(()=>hit.value && candidate.value && finitePoint(candidate.value.origin) &&
  Math.hypot(...candidate.value.origin.map((x,i)=>x-hit.value.point[i]))<=epsilon(frame.value.bounds))
const canConfirm=computed(()=>candidate.value && !warning.value && !stale.value && !verifying.value)
const marking=computed(()=>frame.value && !stale.value && !candidate.value && shot.value)
const summary=computed(()=>tr('Location changed. Pick again from the current draft.','位置或数据已变化，请从当前草稿重新拾取。'))
const tip=computed(()=>volumetric.value ?
  tr('Mark the region along the sight line. Check the depth in 3D.','沿视线标注所选区域，在三维中核对深度。') :
  section ? tr('Draw a cut line or click a planar face.','画一条截线，或点选平面。') :
  tr('Click a surface or circle a target. Check depth before confirming.','点选表面或圈出目标，确认前核对深度。'))
const stamp=f=>JSON.stringify([f.mode,f.revision,f.identity,f.clip,f.bounds,f.blocks])
const view=f=>JSON.stringify([f.camera,f.rect.width,f.rect.height])
let disposed=false, sequence=0, drag=null, sourceStamp='', viewStamp=''
function invalidate(){
  stale.value=true
  emit('candidate',null)
  message.value=summary.value
}
function matches(checkView=false) {
  if (disposed || stale.value || !props.request.current()) return false
  const live=props.readFrame()
  return !!live && !live.error && stamp(live)===sourceStamp && (!checkView || view(live)===viewStamp)
}
watch(()=>props.request.current(),ok=>{if(!ok) invalidate()})
watch([candidate,warning],()=>emit('candidate',warning.value || stale.value ? null : candidate.value),{deep:true})
async function start(){
  const job=++sequence
  waiting.value=true
  drag=null
  frame.value=null
  shot.value=''
  message.value=''
  candidate.value=null
  emit('candidate',null)
  stroke.value=null
  mark.value=null
  hit.value=null
  intervals.value=[]
  await nextTick()
  try {
    if (disposed || job!==sequence) return
    if (!props.request.current()) return invalidate()
    const f=props.readFrame()
    if (!f || f.error || !f.rect.width || !f.rect.height) {
      message.value=f?.error || tr('Show a visible surface and wait for the view to load, then retry.','请显示几何表面，待视口加载完成后重试。')
      return
    }
    if (f.blocks.length && !selectedBlocks(f.blocks,row.region).length) {
      message.value=tr('Choose a region shown by this geometry.','请选择当前几何包含的区域。')
      return
    }
    sourceStamp=stamp(f)
    viewStamp=view(f)
    const image=await f.capture()
    if (disposed || job!==sequence) return
    if (!image || !matches(true)) {
      message.value=tr('View changed during capture. Retry with a steady view.','截图时视角变化，请待视角稳定后重试。')
      return
    }
    const bounds=layer.value.getBoundingClientRect()
    rect.value={left:f.rect.left-bounds.left+'px',top:f.rect.top-bounds.top+'px',width:f.rect.width+'px',height:f.rect.height+'px'}
    frame.value=f
    shot.value=image
  } catch {
    message.value=tr('Could not capture this view. Show the geometry or use exact coordinates.','无法截取该视口，请显示几何或输入精确坐标。')
  } finally {if(job===sequence)waiting.value=false}
}
function position(event){
  const {left,top,width,height}=event.currentTarget.getBoundingClientRect()
  return [(event.clientX-left)/width,(event.clientY-top)/height].map(n=>Math.max(0,Math.min(1,n)))
}
function begin(event){
  if (event.button!==0 || !event.isPrimary) return
  event.currentTarget.setPointerCapture(event.pointerId)
  const first=position(event)
  drag={pointer:event.pointerId,first,min:[...first],max:[...first]}
  stroke.value=[first,first]
  message.value=''
}
function move(event){
  if (drag?.pointer!==event.pointerId) return
  const point=position(event)
  for (let i=0;i<2;i++) {
    drag.min[i]=Math.min(drag.min[i],point[i])
    drag.max[i]=Math.max(drag.max[i],point[i])
  }
  stroke.value=section?[drag.first,point]:[drag.min,drag.max]
}
function cancelStroke(){drag=null;stroke.value=null}
const midpoint=(a,b)=>a.map((x,i)=>(x+b[i])/2)
function finish(event){
  if (drag?.pointer!==event.pointerId) return
  move(event)
  const [a,b]=stroke.value
  cancelStroke()
  if (!matches(true)) return invalidate()
  const f=frame.value
  const line=Math.hypot((a[0]-b[0])*f.rect.width,(a[1]-b[1])*f.rect.height)>6
  const face=section && !line && !volumetric.value
  const ray=f.project(...midpoint(a,b))
  const target=volumetric.value?null:f.hit(ray,face)
  if (!volumetric.value && !target){
    message.value=tr('No visible surface hit. Aim at a visible face.','未命中可见表面，请点选模型上的面。')
    return
  }
  if (target?.region && target.region!==row.region){
    message.value=tr('Hit a different region. Hide it or change the region in the sidebar.','命中其他区域，请隐藏该区域或在左栏更换区域。')
    return
  }
  if (face && !target.planar) {
    message.value=tr('Could not confirm a planar face. Draw a cut line and choose its normal.','无法确认共面，请画截线并选择法向。')
    return
  }
  const segments=depthIntervals(ray,region.value.length ? region.value : [f.bounds],f.clip)
  if (volumetric.value && !segments.length) {
    message.value=tr('The sight line misses this region. Mark closer to the model.','视线与该区域不相交，请靠近模型重新标注。')
    return
  }
  mark.value={points:[a,b],kind:face?'face':line?(section?'line':'ellipse'):'point',ray}
  hit.value=target
  intervals.value=segments
  interval.value=target ? Math.max(0,segments.findIndex(([lo,hi])=>target.distance>=lo-epsilon(f.bounds) && target.distance<=hi+epsilon(f.bounds))) : 0
  const normal=face?target.normal:row.normal
  const origin=target ? target.point : rayAt(ray,(segments[0][0]+segments[0][1])/2)
  candidate.value={...row,origin,normal}
  if (face) axis.value='face'
  else if (section) changeAxis(['face','clip','line'].includes(axis.value)?'X':axis.value)
  depth.value=target && segments.length ? Math.max(0,Math.min(100,(target.distance-segments[interval.value][0])*100/
    (segments[interval.value][1]-segments[interval.value][0]))) : 50
}
function clipSection(){
  if (!matches(true)) return invalidate()
  const {clip}=frame.value
  axis.value='clip'
  mark.value={kind:'clip',points:[]}
  candidate.value={...row,origin:[...clip.origin],normal:[...clip.normal]}
}
function changeAxis(value){
  axis.value=value
  const i='XYZ'.indexOf(value)
  if (i>=0) candidate.value.normal=[0,1,2].map(n=>n===i?1:0)
  else if (value==='face') candidate.value.normal=[...hit.value.normal]
  else if (value==='clip') candidate.value.normal=[...frame.value.clip.normal]
  else if (value==='line') candidate.value.normal=lineNormal(...mark.value.points.map(p=>frame.value.project(...p)))
}
function adjust(value){
  const [lo,hi]=intervals.value[interval.value]
  depth.value=Number(value)
  candidate.value.origin=rayAt(mark.value.ray,lo+(hi-lo)*depth.value/100)
}
function ask(event){
  if (!matches()) return invalidate()
  const f=frame.value, {origin,normal}=candidate.value
  const details={location_kind:row.kind,document_revision:props.request.revision,source_id:row.source_id,
    target_id:row.id,draft:true,description:row.name+' · '+(row.region || 'region0')+' · ('+origin.join(', ')+') m',
    sampling_mark:{mark:mark.value,unit:'m',camera:f.camera,clip:f.clip,revision:f.revision,view:f.mode,
      selection:f.selection,region:row.region,mesh_basis:row.mesh_basis,hit:hit.value,origin,normal:section?normal:null,
      basis:region.value.length?'declared blocks':'geometry only',surface:!!surface.value}}
  const serialized=JSON.stringify(details)
  if (new TextEncoder().encode(serialized).length>8192) {
    message.value=tr('Selection is too large for a reference. Clear other selections and pick again.','引用超过大小限制，请清除其他选择后重新拾取。')
    return
  }
  emit('reference',{target:'recommendation',sourceElement:event.currentTarget,
    prompt:tr('Review this unsaved sampling location and marked geometry. Check region, depth and normal. Suggest edits to this same ID. Do not save or run.',
      '请复核这处未保存的采样标注和几何，确认区域、深度与法向。只建议调整当前对象，不保存或运行。'),
    reference:{kind:'results',id:section?'sampling_section':'sampling_point',label:row.name,source:'post_processing',details:JSON.parse(serialized)}})
}
async function confirm(){
  if(!canConfirm.value) return
  if(!matches()) return invalidate()
  verifying.value=true
  try{
    const snapshot=JSON.stringify(candidate.value)
    const ready=await props.request.verify()
    if (disposed) return
    if (!ready || !matches() || snapshot!==JSON.stringify(candidate.value) || warning.value ||
        !props.request.apply(candidate.value)) return invalidate()
    emit('close')
  }catch{
    message.value=tr('Could not verify current inputs. Retry when connected.','暂时无法核对当前输入，请在连接恢复后重试。')
  }finally{verifying.value=false}
}
async function download(){
  const drawing=mark.value
  const image=new Image()
  image.src=shot.value
  await image.decode()
  const canvas=document.createElement('canvas')
  canvas.width=image.naturalWidth
  canvas.height=image.naturalHeight
  const ctx=canvas.getContext('2d')
  ctx.fillStyle='#fff'
  ctx.fillRect(0,0,canvas.width,canvas.height)
  ctx.drawImage(image,0,0)
  if (disposed || mark.value!==drawing) return
  const [a,b]=drawing.points.map(([x,y])=>[x*canvas.width,y*canvas.height])
  ctx.strokeStyle='#db2777'
  ctx.lineWidth=Math.max(3,canvas.width/350)
  ctx.beginPath()
  if(drawing.kind==='line'){ctx.moveTo(...a);ctx.lineTo(...b)}
  else ctx.ellipse(...midpoint(a,b),Math.max(8,Math.abs(a[0]-b[0])/2),Math.max(8,Math.abs(a[1]-b[1])/2),0,0,2*Math.PI)
  ctx.stroke()
  const link=document.createElement('a')
  link.href=canvas.toDataURL()
  link.download='sampling-mark.png'
  link.click()
}
function escape(event){
  if(event.key==='Escape' && !document.querySelector('dialog[open]')){
    event.preventDefault()
    event.stopPropagation()
    emit('close')
  }
}
onMounted(()=>{window.addEventListener('keydown',escape,true);start()})
onBeforeUnmount(()=>{disposed=true;window.removeEventListener('keydown',escape,true)})
</script>

<template>
  <div ref="layer" class="sampling-layer" data-testid="sampling-picker">
    <div v-if="marking" class="frozen" @wheel.prevent>
      <div class="canvas" :style="rect" data-testid="sampling-capture" @pointerdown="begin" @pointermove="move"
        @pointerup="finish" @pointercancel="cancelStroke" @lostpointercapture="cancelStroke">
        <img :src="shot" alt="" draggable="false"/>
        <svg v-if="stroke" viewBox="0 0 1 1" preserveAspectRatio="none" fill="none" stroke="#db2777" stroke-width="3">
          <line v-if="section" :x1="stroke[0][0]" :y1="stroke[0][1]" :x2="stroke[1][0]" :y2="stroke[1][1]" vector-effect="non-scaling-stroke"/>
          <ellipse v-else :cx="midpoint(...stroke)[0]" :cy="midpoint(...stroke)[1]" :rx="(stroke[1][0]-stroke[0][0])/2" :ry="(stroke[1][1]-stroke[0][1])/2" vector-effect="non-scaling-stroke"/>
        </svg>
      </div>
    </div>
    <section class="tools" :class="{review:candidate}" aria-live="polite">
      <header><Crosshair :size="16"/><strong>{{row.name}}</strong> · {{row.region || 'region0'}}
        <button type="button" class="close" :aria-label="tr('Cancel','取消')" @click="emit('close')"><X :size="15"/></button>
      </header>
      <p v-if="waiting">{{tr('Capturing viewport…','正在截取视口…')}}</p>
      <p v-if="message || stale" role="alert">{{stale?summary:message}}</p>
      <template v-if="marking">
        <p>{{tip}}</p>
        <div class="actions" v-if="region.length || section && frame.clip">
          <button v-if="region.length" type="button" :aria-pressed="volumetric" @click="volumetric=!volumetric;message=''">
            {{tr('Pick inside region','在区域内拾取')}}</button>
          <button v-if="section && frame.clip" type="button" @click="clipSection">{{tr('Use clipping plane','使用裁剪面')}}</button>
        </div>
      </template>
      <template v-else-if="candidate && !stale">
        <p class="basis">{{previewOnly?tr('Geometry preview','几何预览'):tr('Mesh surface view','网格表面视图')}} · {{region.length?tr('Declared blocks','已声明分块'):tr('Region unverified','区域待核对')}}</p>
        <p v-if="surface && !section">{{tr('Surface hit. Choose depth for an interior point.','当前命中表面。内部采样点请调整深度。')}}</p>
        <p v-if="hit?.patch" class="patch">{{hit.patch}}</p>
        <fieldset :disabled="verifying">
          <div v-if="intervals.length" class="actions depth">
            <select v-if="intervals.length>1" v-model="interval" :aria-label="tr('Depth interval','深度区间')" @change="adjust(50)">
              <option v-for="(_,i) in intervals" :key="i" :value="i">{{i+1}} / {{intervals.length}}</option>
            </select>
            <input type="range" :aria-label="tr('Sight line depth','视线深度')" min="0" max="100" step=".1" :value="depth" @input="adjust($event.target.value)"/>
            <button type="button" @click="adjust(50)">{{tr('Mid-depth','中面')}}</button>
          </div>
          <PropertyRow :label="tr('Position','位置')" unit="m" editor="vector" v-model="candidate.origin"/>
          <template v-if="section">
            <div class="actions">
              <label>{{tr('Normal','法向')}}
                <select :value="axis" @change="changeAxis($event.target.value)">
                  <option v-for="name in ['X','Y','Z']" :key="name">{{name}}</option>
                  <option v-if="mark.kind==='face'" value="face">{{tr('Face','选中面')}}</option>
                  <option v-if="mark.kind==='line'" value="line">{{tr('Along drawn line','沿截线')}}</option>
                  <option v-if="mark.kind==='clip'" value="clip">{{tr('Clipping plane','裁剪面')}}</option>
                  <option value="custom">{{tr('Custom','自定义')}}</option>
                </select>
              </label>
              <button type="button" v-if="validNormal(candidate.normal)" @click="candidate.normal=candidate.normal.map(x=>-x);axis='custom'">{{tr('Flip','反向')}}</button>
            </div>
            <PropertyRow :label="tr('Vector','向量')" editor="vector" v-model="candidate.normal" @update:model-value="axis='custom'"/>
          </template>
        </fieldset>
        <p v-if="warning" role="alert">{{warning}}</p>
        <div class="actions">
          <button type="button" :disabled="verifying" @click="start">{{tr('Pick again','重新拾取')}}</button>
          <button type="button" :disabled="!canConfirm" @click="ask"><Sparkles :size="13"/> {{uiText('project.askCodex')}}</button>
          <button type="button" v-if="mark.points.length" :aria-label="tr('Download marked view','下载标注图')" @click="download"><Download :size="14"/></button>
        </div>
        <button type="button" class="primary" :disabled="!canConfirm" @click="confirm">{{tr('Use in draft','回填草稿')}}</button>
      </template>
      <button v-else-if="!waiting && !stale" type="button" @click="start">{{tr('Retry','重试')}}</button>
    </section>
  </div>
</template>

<style scoped>
.sampling-layer,.frozen,.canvas img,.canvas svg{position:absolute;inset:0;width:100%;height:100%}
.sampling-layer{z-index:60;pointer-events:none}
.frozen,.tools{pointer-events:auto;background:white}
.canvas{position:absolute;cursor:crosshair;touch-action:none;user-select:none}
.canvas img,.canvas svg{pointer-events:none}
.tools{container-type:inline-size;position:absolute;left:10px;top:10px;max-width:calc(100% - 20px);width:342px;max-height:calc(100% - 20px);overflow:auto;
  border:1px solid #a5bdde;border-radius:9px;box-shadow:0 3px 15px #233f6926;padding:10px;color:#203653;font-size:12px;line-height:1.4}
.tools.review{top:auto;bottom:10px}
header,.actions,button,label{display:flex;align-items:center;gap:6px}
header{font-size:13px;color:#1e40af}strong,.patch{overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.actions{flex-wrap:wrap;margin:6px 0}button,select{min-height:28px;padding:4px 8px;border-radius:5px;background:white;border:1px solid #cbd5e1}
button:hover,button[aria-pressed=true]{color:#1e40af;background:#eff6ff;border-color:#93b5fd}
button.primary{width:100%;justify-content:center;color:white;background:#1d4ed8;border-color:#1d4ed8}
button:disabled{opacity:.45}.close{margin-left:auto;border:none}p{margin:4px 0}.basis,.patch{color:#526882}
[role=alert]{color:#9a3412}.depth input{flex:1;min-width:70px}
.tools :deep(.property-row){grid-template-columns:minmax(0,1fr);padding:3px 0}
.tools :deep(.property-axis){flex-direction:column;align-items:stretch}
.tools :deep(.property-number){width:100%}
</style>

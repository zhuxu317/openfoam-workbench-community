<script setup>
import {computed,onBeforeUnmount,onMounted,inject,toRefs,reactive,shallowRef,watch,nextTick} from 'vue'
import {RotateCcw, Info} from '@lucide/vue'
import {setupText as tr} from '../utils/guidedSetup'
import {bladeView,readSections,bladeStack,adjustedStack,developedSection} from '../lib/rotorSections'
import {rotorSource} from '../lib/sectionExample'

const props=defineProps({values:Array,axis:Number})
const emit=defineEmits(['ready','error'])
const stack=shallowRef(null)
const abort=new AbortController()
let alive=true
onMounted(async()=>{
  try{
    const response=await fetch(new URL('./demos/sections.js',document.baseURI),{signal:abort.signal,mode:'same-origin'})
    if(!response.ok)throw Error('No sections')
    stack.value=bladeStack(readSections(await response.text()))
  }catch{if(alive)emit('error')}
})
onBeforeUnmount(()=>{alive=false;abort.abort()})
const result=computed(()=>stack.value&&adjustedStack(stack.value,props.values))
const unit='mm'
const {station,zoom,yaw,tilt}=toRefs(inject('rotorComparison',()=>reactive(bladeView()),true))
watch(()=>props.axis,i=>station.value=[.9,.9,.5,1][i],{immediate:true})
watch(result,async value=>{
  emit('ready',false)
  await nextTick()
  if(alive&&result.value===value&&Number.isFinite(value?.max))emit('ready',true)
})

let drag
function reset(){
  const view=bladeView()
  yaw.value=view.yaw
  tilt.value=view.tilt
}
function down(e){
  if(e.button!==0)return
  e.currentTarget.setPointerCapture(e.pointerId)
  drag={x:e.clientX,y:e.clientY,a:yaw.value,b:tilt.value,id:e.pointerId}
}
function move(e){
  if(drag?.id!==e.pointerId)return
  yaw.value=drag.a+(e.clientX-drag.x)*.6
  tilt.value=Math.max(-72,Math.min(72,drag.b+(e.clientY-drag.y)*.45))
}
const toLine=points=>points.map(p=>p[0].toFixed(2)+','+p[1].toFixed(2)).join(' ')
const surface=computed(()=>{
  const a=yaw.value*Math.PI/180,b=tilt.value*Math.PI/180
  function project([x,y,z]){
    const h=x-21,r=y-214,t=z-1
    const u=h*Math.cos(a)+t*Math.sin(a),v=-h*Math.sin(a)+t*Math.cos(a)
    return [215+u*2.35,113-2.35*(r*Math.cos(b)-v*Math.sin(b)),2.35*(r*Math.sin(b)+v*Math.cos(b))]
  }
  const vertices=result.value.rows.map(row=>row.points.map(project))
  const base=stack.value.map(row=>row.points.map(project))
  const cells=[]
  for(let i=1;i<vertices.length;i++){
    const high=vertices[i],low=vertices[i-1]
    for(let j=0;j<high.length;j+=2){
      const k=(j+2)%high.length
      const pts=[low[j],low[k],high[k],high[j]]
      const [ax,ay,az]=low[k].map((n,q)=>n-low[j][q])
      const [bx,by,bz]=high[j].map((n,q)=>n-low[j][q])
      const nx=ay*bz-az*by,ny=az*bx-ax*bz,nz=ax*by-ay*bx
      const length=Math.hypot(nx,ny,nz)*Math.sign(nz)||1
      const diffuse=Math.max(0,(.80*nx-.4*ny+.44*nz)/length)
      const highlight=Math.max(0,(.49*nx-.18*ny+.85*nz)/length)**24
      const shade=33+diffuse*32+highlight*16+i*.45
      cells.push({z:pts.reduce((s,p)=>s+p[2],0),path:toLine(pts),fill:'hsl(210 54% '+shade+'%)'})
    }
  }
  const ix=stack.value.findIndex(r=>r.span===station.value)
  return {cells:cells.sort((a,b)=>a.z-b.z),active:toLine(vertices[ix]),original:toLine(base[ix])}
})
const curves=computed(()=>{
  const points=stack.value.find(r=>r.span===station.value).points
  const next=result.value.rows.find(r=>r.span===station.value).points
  const base=developedSection(points,points),trial=developedSection(points,next,zoom.value)
  const all=[...base,...trial],xs=all.map(p=>p[0]),ys=all.map(p=>p[1])
  const x0=Math.min(...xs),x1=Math.max(...xs),y0=Math.min(...ys),y1=Math.max(...ys)
  const k=Math.min(400/(x1-x0),70/(y1-y0))
  const path=pts=>toLine(pts.map(([x,y])=>[215+k*(x-(x1+x0)/2),40-k*(y-(y1+y0)/2)]))
  return {base:path(base),trial:path(trial)}
})
</script>
<template>
  <div class="view" data-testid="rotor-sections">
    <template v-if="result">
      <header>
        <a :href="rotorSource" target="_blank" rel="noopener noreferrer" :title="tr('NASA TP-1337 · Section interpolation for planning only','NASA TP-1337 · 由原始站位插值，仅供方案设计')">
          {{tr('7-section reconstruction','七站位近似重建')}} <Info :size="13"/>
        </a>
        <span>{{tr('Max shift','最大位移')}} <b data-testid="rotor-shift">{{result.max.toFixed(3)}} {{unit}}</b></span>
        <button @click="reset" :aria-label="tr('Reset view','重置视图')" :title="tr('Reset view','重置视图')"><RotateCcw :size="15"/></button>
      </header>
      <svg viewBox="0 0 430 226" class="blade" tabindex="0" :aria-label="tr('Blade. Drag or use arrow keys to rotate','叶片。拖动或用方向键旋转')"
        @pointerdown="down" @pointermove="move" @lostpointercapture="drag=null"
        @keydown.left.prevent="yaw-=10" @keydown.right.prevent="yaw+=10"
        @keydown.up.prevent="tilt=Math.max(-72,tilt-8)" @keydown.down.prevent="tilt=Math.min(72,tilt+8)">
        <polygon v-for="(cell,i) in surface.cells" :key="i" :points="cell.path" :fill="cell.fill" :stroke="cell.fill" stroke-width=".9"/>
        <polygon :points="surface.original" fill="none" stroke="#293e59" stroke-dasharray="3 3"/>
        <polygon :points="surface.active" fill="#64f1d6" fill-opacity=".5" stroke="#007766" stroke-width="1.6"/>
      </svg>
      <footer>
        <span>{{tr('Section','截面')}}</span>
        <select v-model.number="station" :aria-label="tr('Blade height','叶高')" data-testid="rotor-station">
          <option :value=".5">50%</option><option :value=".9">90%</option><option :value="1">{{tr('Tip','叶尖')}}</option>
        </select>
        <span>{{tr('Displacement','位移')}}</span>
        <select v-model.number="zoom" :aria-label="tr('Section displacement scale','截面位移倍率')">
          <option :value="1">×1</option><option :value="10">×10</option><option :value="20">×20</option>
        </select>
      </footer>
      <svg viewBox="0 0 430 80" class="cut" :aria-label="tr('Unwrapped blade profile','展开的叶型截面')">
        <polygon :points="curves.base" fill="none" stroke="#293e59" stroke-width="1.5" stroke-dasharray="4 3"/>
        <polygon :points="curves.trial" fill="#00a497" fill-opacity=".1" stroke="#008579" stroke-width="1.6" data-testid="rotor-profile"/>
      </svg>
      <div class="legend"><span>{{tr('Original','原型')}}</span><span>{{tr('Preview','试调')}}</span></div>
    </template>
  </div>
</template>
<style scoped>
.view{display:grid;grid-template-rows:auto minmax(165px,1fr) auto auto auto;flex:1;min-height:352px;min-width:0;font-size:12px;color:#354f72}
header,footer,.legend,a,button,span{display:flex;align-items:center;gap:5px}
header,footer,.legend{padding:5px 9px;gap:8px;flex-wrap:wrap}
header{justify-content:space-between}
a{color:#295c9f}
button,select{cursor:pointer;border:1px solid #d5dfeb;border-radius:4px;background:white;padding:3px 6px;color:#284974;min-height:27px}
.blade{cursor:grab;background:linear-gradient(#f6faff,#ebf3fb);touch-action:none;user-select:none;min-width:0;width:100%;height:100%;max-height:300px}
.blade:active{cursor:grabbing}
.cut{display:block;width:100%;max-height:90px}
footer,.legend{justify-content:center}
.legend span::before{content:'';width:17px;border-top:2px dashed #293e59}
.legend span+span::before{border-top:2px solid #008579}
</style>

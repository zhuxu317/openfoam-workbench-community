<script setup>
import {computed,useId,ref} from 'vue'
import {Hand,Play,Undo2,Redo2} from '@lucide/vue'
import {setupText as tr} from '../utils/guidedSetup'
import ParameterRange from './ParameterRange.vue'
import {useParameterMotion} from '../lib/parameterMotion'
const props=defineProps({plan:Object,axes:Array,session:Object,locked:Boolean,reviewing:Boolean,canRevert:Boolean})
const emit=defineEmits(['revert'])
const id=useId()
const trial=props.session,s=trial.state
const {values,running,takeover,stop,undo}=useParameterMotion(trial,()=>props.axes,()=>props.locked)
const shape=computed(()=>props.plan.section)
const param=key=>props.plan.parameters.find(p=>p.id===key)
function current(key){
  const index=props.axes.findIndex(a=>a.id===key)
  return !props.reviewing&&index>=0?values.value[index]:param(key)?.value
}
const length=computed(()=>param(shape.value.length))
const magnitude=computed(()=>current(shape.value.length))
const angle=computed(()=>current(shape.value.direction_deg))
const speed=computed(()=>current(shape.value.speed))
const speedLabel=computed(()=>speed.value==null?'':speed.value+' '+param(shape.value.speed).unit)
const reference=ref(length.value.value)
const referenceSpeed=Math.abs(param(shape.value.speed)?.value)||1
const box=computed(()=>{
  const xs=shape.value.points.map(p=>p[0]),ys=shape.value.points.map(p=>p[1])
  const w=Math.max(...xs)-Math.min(...xs),h=Math.max(...ys)-Math.min(...ys)
  const size=Math.min(362/Math.max(1,w),115/Math.max(.1,h))
  const ratio=1+.28*Math.tanh(Math.log(magnitude.value/reference.value)*2)
  return {scale:size*ratio,cx:Math.min(...xs)+w/2,cy:Math.min(...ys)+h/2}
})
const curve=computed(()=>{
  const {scale,cx,cy}=box.value
  return shape.value.points.map(([x,y])=>[378+(x-cx)*scale,125-(y-cy)*scale].join(',')).join(' ')
})
const ruler=computed(()=>box.value.scale/2)
const arrow=computed(()=>speed.value==null?64:Math.sign(speed.value)*(30+47*Math.tanh(Math.abs(speed.value)/referenceSpeed)))
const canUnlock=computed(()=>s.locks.length&&!running.value&&props.axes.every((a,i)=>s.values[i]===a.value))
const editable=computed(()=>!props.reviewing&&props.axes.length)
</script>
<template>
  <figure @keydown.esc="takeover" @keydown="undo">
    <figcaption>{{shape.label}} <span>{{tr('Planned section · auto scale','拟议剖面 · 自适应比例')}}</span></figcaption>
    <svg viewBox="0 0 640 260" :aria-label="shape.label" role="img">
      <defs>
        <pattern :id="id" width="20" height="20" patternUnits="userSpaceOnUse">
          <path d="M20 0H0V20" fill="none" stroke="#dce6f1"/>
        </pattern>
      </defs>
      <rect width="640" height="260" :fill="'url(#'+id+')'"/>
      <path d="M14 125H624" stroke="#8093ab" stroke-dasharray="5 5"/>
      <polygon data-testid="draft-profile" :points="curve" fill="#b9d9f3" stroke="#134a7b" stroke-width="2"/>
      <g v-if="angle!=null&&arrow" data-testid="draft-direction" :transform="'translate(85 125) rotate('+(-angle)+')'">
        <g :transform="arrow<0?'rotate(180)':undefined">
          <path :d="'M'+(-Math.abs(arrow))+' 0H'+Math.abs(arrow)" stroke="#057b72" stroke-width="3.5"/>
          <path :transform="'translate('+Math.abs(arrow)+' 0)'" d="M-14 -7 L2 0 -14 7Z" fill="#057b72"/>
        </g>
      </g>
      <text x="18" y="30" fill="#067269" font-size="17">{{speedLabel}}{{angle!=null?(speedLabel?' · ':'')+angle+'°':''}}</text>
      <path :d="'M'+(378-ruler)+' 218v10m0 -5h'+(2*ruler)+'m0 -5v10'" stroke="#425b76" fill="none"/>
      <text x="378" y="248" fill="#223e5c" text-anchor="middle" font-size="17">{{magnitude}} {{length.unit}}</text>
    </svg>
    <template v-if="editable">
      <div class="axes">
        <label v-for="(a,i) in axes" :key="a.id" :class="{owned:s.locks.includes(i)}">
          <span>{{a.label}} <small v-if="s.locks.includes(i)" :title="tr('Manual override retained on resume','恢复跟随后保留此值')">{{tr('You','你')}}</small><b>{{values[i]}} {{a.unit}}</b></span>
          <ParameterRange :index="i" :axis="a" :session="trial" :value="values[i]" :disabled="locked" @takeover="takeover" @adjust="stop"/>
        </label>
      </div>
      <div v-if="!locked" class="tools">
        <button data-testid="section-undo" :disabled="!s.undo.length" @click="trial.undo()" :title="tr('Undo','撤销')" :aria-label="tr('Undo','撤销')"><Undo2 :size="15"/></button>
        <button :disabled="!s.redo.length" @click="trial.undo(true)" :title="tr('Redo','重做')" :aria-label="tr('Redo','重做')"><Redo2 :size="15"/></button>
        <button v-if="!s.paused" @click="takeover" data-testid="section-takeover"><Hand :size="15"/>{{tr('Take over','接管')}}</button>
        <button v-else @click="trial.resume" data-testid="section-resume"><Play :size="15"/>{{tr('Resume','恢复跟随')}}</button>
        <button v-if="canUnlock" data-testid="section-unlock" @click="trial.reset(axes.map(a=>a.value))">{{tr('Unlock','解除锁定')}}</button>
        <button v-if="canRevert&&!running" @click="emit('revert')" data-testid="section-revert">{{tr('Undo merge','撤销合入')}}</button>
      </div>
    </template>
  </figure>
</template>
<style scoped>
figure{margin:0 0 12px;border:1px solid #dce5ef;border-radius:6px;overflow:hidden}
figure>svg{display:block;width:100%;background:#f6faff}
figcaption,.tools,label>span:first-child,button{display:flex;align-items:center;gap:5px;flex-wrap:wrap}
figcaption,label>span:first-child{justify-content:space-between}
figcaption{padding:8px 10px;font-weight:600}
figcaption span{color:#536887;font-size:12px;font-weight:400}
.axes{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(135px,100%),1fr));gap:5px;padding:8px}
label{min-width:0;font-size:13px;color:#304667;padding:5px 8px 10px;background:#f7f9fc;border-radius:5px}
b{font-weight:600;white-space:nowrap;color:#1756b6}
label.owned{background:#e7f8f1}
small{color:#06735c}
.tools{padding:0 8px 8px}
button{min-height:31px;color:#355480;font-size:12px;background:white;border:1px solid #d4dfee;border-radius:4px;cursor:pointer;padding:4px 8px}
button:disabled{opacity:.5;cursor:default}
button:not(:disabled):hover{border-color:#4480c5}
</style>

<script setup>
import {ref,computed} from 'vue'
import BladePreview from './BladePreview.vue'
import RotorChoices from './RotorChoices.vue'
import ParameterRange from './ParameterRange.vue'
import {useParameterMotion} from '../lib/parameterMotion'
import {Pause, Play, Hand, Undo2, Redo2, SlidersHorizontal, Info} from '@lucide/vue'
import {setupText as tr} from '../utils/guidedSetup'
import {bladeAxes,different} from '../lib/rotorDesign'
const props=defineProps({viewer:String,session:Object,baseline:Array,locked:Boolean,shared:Boolean,canRevert:Boolean,candidates:Object})
const emit=defineEmits(['revert','ready','save-candidates'])
const trial=props.session, s=trial.state
const error=ref(false), drawn=ref(false),run=ref(0)
const {animated,values,running,stop,takeover,undo}=useParameterMotion(trial,()=>bladeAxes,()=>props.locked)
function ready(ok){
  if(ok)error.value=false
  drawn.value=ok
  emit('ready',ok)
}
const changed=computed(()=>different(s.values,props.baseline))
const label=a=>tr(a.en,a.zh)
const fmt=(n,a)=>(n>0?'+':'')+n.toFixed(2)+' '+a.unit
const description=computed(()=>{
  if(error.value)return tr('3D view unavailable','三维视图未响应')
  if(s.paused&&s.queued.length&&!s.locks.length)return tr('Following paused','跟随已暂停')
  if(s.paused)return tr('You have control','你已接管')
  if(s.cursor)return (s.cursor.source==='example'?tr('Example','示例'):'Codex')+' · '+label(bladeAxes[s.active])
  if(!drawn.value)return tr('Updating view…','更新视图中…')
  if(s.source==='example')return tr('Example · preview only','示例 · 仅预览')
  if(s.source==='codex')return tr('Codex · preview updated','Codex · 预览已更新')
  if(props.shared)return tr('Following Codex','跟随 Codex')
  return tr('3D in sync','三维已同步')
})
function example(){
  trial.resume()
  trial.queue(0,.6,'example')
  trial.queue(1,-.15,'example')
}
</script>
<template>
  <section class="studio" data-testid="rotor-studio" @keydown.esc="takeover" @keydown="undo">
    <div class="panel">
      <div class="tools">
        <span class="heading"><SlidersHorizontal :size="16"/>{{tr('Design variables','设计变量')}}</span>
        <button data-testid="blade-undo" :disabled="locked||!s.undo.length" @click="trial.undo()" :title="tr('Undo','撤销')" :aria-label="tr('Undo','撤销')"><Undo2 :size="16"/></button>
        <button :disabled="locked||!s.redo.length" @click="trial.undo(true)" :title="tr('Redo','重做')" :aria-label="tr('Redo','重做')"><Redo2 :size="16"/></button>
      </div>
      <div class="variables">
        <label v-for="(a,i) in bladeAxes" :key="a.id" :class="{active:s.active===i,owned:s.locks.includes(i)}">
          <span><span>{{label(a)}} <small v-if="s.locks.includes(i)">{{tr('You','你')}}</small></span><output :for="'param-'+a.id" >{{fmt(values[i],a)}}</output></span>
          <ParameterRange :axis="a" :index="i" :session="trial" :disabled="locked" :value="values[i]" @takeover="takeover" @adjust="stop"/>
          <span class="scale"><span>−{{a.max}}</span><span>{{(i===1||i===2)?tr('Local chord','局部弦长'):i===3?tr('Tip axial chord','叶尖轴向弦长'):tr('Relative to original','相对原型')}}</span><span>+{{a.max}}</span></span>
        </label>
      </div>
      <div class="controls" v-if="!locked">
        <button v-if="!s.paused" data-testid="blade-pause" @click="takeover"><Hand :size="15"/>{{tr('Take over','接管')}}</button>
        <button v-else data-testid="blade-resume" @click="trial.resume"><Play :size="15"/>{{tr('Resume follow','恢复跟随')}}</button>
        <button v-if="running&&!s.paused" @click="trial.pause(animated)"><Pause :size="14"/>{{tr('Pause','暂停')}}</button>
        <button v-if="!shared&&!running&&!s.paused&&!changed&&!s.locks.length" data-testid="blade-example" @click="example">{{tr('Try example','试调示例')}}</button>
        <button v-if="s.locks.length&&!changed&&!running" @click="trial.reset(baseline)">{{tr('Unlock','解除锁定')}}</button>
        <button v-if="canRevert&&!changed&&!running" @click="emit('revert')" data-testid="blade-revert">{{tr('Undo merge','撤销合入')}}</button>
      </div>
    </div>
    <div class="model">
      <div class="strip">
        <span role="status" data-testid="blade-status" :class="{warn:error,live:s.cursor}">{{description}}</span>
        <button v-if="error" @click="error=false;run++">{{tr('Retry','重试')}}</button>
        <span class="note"><Info :size="13"/>{{tr('Geometry only · no flow results','几何位移 · 未求解')}}</span>
      </div>
      <BladePreview :key="run" :viewer="viewer" :axis="s.active" :values="values" @ready="ready" @error="error=true"/>
    </div>
    <RotorChoices :viewer="viewer" :session="trial" :candidates="candidates" :disabled="locked||running||!drawn" @save="emit('save-candidates',$event)"/>
    <p v-if="s.locks.length">{{tr('Manual values are kept when following resumes. Discard the preview to unlock them.','恢复跟随时保留你调过的值。取消试调可解除锁定。')}}</p>
  </section>
</template>
<style scoped>
.studio{display:grid;grid-template-columns:clamp(255px,31%,344px) minmax(0,1fr);border:1px solid #dce5f0;border-radius:7px;margin-top:12px;background:white}
.panel{padding:9px;min-width:0}
.tools,.controls,.strip,.note,.heading,button,label>span:not(.track){display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.tools{padding:0 3px 7px 6px}
.heading{font-weight:600;margin-right:auto}
button{color:#284974;background:white;border:1px solid #d4dfee;cursor:pointer;border-radius:5px;font:inherit;font-size:13px;padding:5px 8px;min-height:32px}
button:disabled{opacity:.45;cursor:not-allowed}
button:not(:disabled):hover{border-color:#578ce6}
label{display:block;position:relative;padding:9px;border-radius:5px;margin:3px 0}
label.active{background:#eff5ff}
label.owned{background:#ecf9f4}
label>span:not(.track),.strip{justify-content:space-between;font-size:13px}
label small{color:#06735c}
output{color:#1355ad;font-variant-numeric:tabular-nums;font-weight:600}
.scale{color:#667994;font-size:11px}
.controls{padding:5px 3px 0}
.model{border-left:1px solid #dce5f0;display:flex;flex-direction:column;min-width:0}
.strip{background:#f5f8fc;color:#315482;min-height:36px;padding:6px 10px}
.live{color:#6838be}
.warn{color:#ae4705}
.note,p,small{color:#526783;font-size:12px}
p{grid-column:1/-1;padding:6px 12px;border-top:1px solid #dce5f0}
@container (max-width:760px){
 .studio{grid-template-columns:1fr}
 .variables{display:grid;grid-template-columns:1fr 1fr;gap:3px}
 .model{border:0;border-top:1px solid #dce5f0}
 label{margin:0;padding:6px}
 .panel{padding:6px}
 label>span:not(.track){font-size:12px}
}
@container (max-width:445px){.scale{display:none}.variables label>span:not(.track){gap:0}.variables label>span:not(.track){flex-direction:column;align-items:flex-start}.variables label{padding:4px}.tools{padding-bottom:3px}}
@media(pointer:coarse){button{min-height:38px}}
</style>

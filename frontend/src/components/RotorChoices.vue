<script setup>
import {ref,computed,provide,reactive} from 'vue'
import {bladeView} from '../lib/rotorSections'
import {Columns2,Download,RotateCcw} from '@lucide/vue'
import {setupText as tr} from '../utils/guidedSetup'
import {bladeAxes,different,validValues} from '../lib/rotorDesign'
import {rotorSource} from '../lib/sectionExample'
import BladePreview from './BladePreview.vue'

const props=defineProps({session:Object,viewer:String,candidates:Object,disabled:Boolean})
const emit=defineEmits(['save'])
provide('rotorComparison',reactive(bladeView()))
const s=props.session.state
const comparing=ref(false),before=ref(null),errors=ref({})
const origin=bladeAxes.map(()=>0)
const labels=computed(()=>({base:tr('Original','原型'),A:tr('Design A','方案 A'),B:tr('Design B','方案 B')}))
const points=computed(()=>{
  const set={base:origin}
  for(const id of ['A','B'])if(validValues(props.candidates?.[id]))set[id]=props.candidates[id]
  return set
})
const pair=computed(()=>Object.keys(points.value).slice(-2))
const active=computed(()=>Object.keys(points.value).find(id=>!different(s.values,points.value[id])))
function choose(id){
  if(props.disabled)return
  if(points.value[id])props.session.recall(points.value[id])
  else capture(id)
}
function capture(id){
  if(props.disabled||active.value||!validValues(s.values))return
  const {base,...existing}=points.value
  before.value=existing
  errors.value={}
  emit('save',{...existing,[id]:[...s.values]})
}
function undoCapture(){
  emit('save',before.value)
  before.value=null
  comparing.value=false
}
function download(){
  const file=document.createElement('a')
  const spec={
    kind:'rotor37-design-variables',scope:'planning-only',
    reference:props.viewer==='tp1337'?rotorSource:'local-geometry-view',
    axes:bladeAxes.map(({id,unit})=>({id,unit})),points:Object.entries(points.value).map(([id,values])=>({id,values}))
  }
  file.href=URL.createObjectURL(new Blob([JSON.stringify(spec,null,2)],{type:'application/json'}))
  file.download='rotor37-designs.json'
  file.click()
  setTimeout(()=>URL.revokeObjectURL(file.href),1500)
}
</script>
<template>
  <div class="choices" data-testid="blade-choices">
    <div class="bar">
      <button v-for="id in ['base','A','B']" :key="id" :data-testid="'blade-option-'+id"
        :disabled="disabled||(!points[id]&&!!active)" :aria-pressed="id===active"
        :title="points[id]?tr('Recall without saving','载入试调'):tr('Adjust sliders before capturing a design','先试调参数，再保留方案')"
        @click="choose(id)">
        {{points[id]?labels[id]:tr('Keep as ','暂存为 ')+id}}
      </button>
      <button v-if="before" :disabled="disabled" :aria-label="tr('Undo capture','撤销暂存')" :title="tr('Undo capture','撤销暂存')" @click="undoCapture"><RotateCcw :size="15"/></button>
      <button class="compare" data-testid="blade-compare" :aria-expanded="comparing" :disabled="pair.length<2" @click="comparing=!comparing">
        <Columns2 :size="15"/>{{tr('Compare','并排比较')}}
      </button>
      <button v-if="pair.length===2" @click="download" data-testid="blade-export"><Download :size="15"/>{{tr('Design variables','导出设计点')}}</button>
    </div>
    <template v-if="comparing&&pair.length===2">
      <div class="pair">
        <section v-for="id in pair" :key="id" :data-testid="'blade-comparison-'+id">
          <header>
            <b>{{labels[id]}}</b>
            <button v-if="id!=='base'" :disabled="disabled||!!active" @click="capture(id)">{{tr('Replace with preview','用当前试调替换')}}</button>
          </header>
          <p v-if="errors[id]" role="alert">{{tr('Cannot display the blade.','叶型显示失败。')}}</p>
          <BladePreview v-else :viewer="viewer" :values="points[id]" :axis="s.active" @error="errors[id]=true"/>
        </section>
      </div>
      <table>
        <caption>{{tr('Drafts in this tab · geometry only','本页暂存 · 仅比较几何，未求解')}}</caption>
        <thead><tr><th>{{tr('Variable','变量')}}</th><th v-for="(_,id) in points" :key="id">{{labels[id]}}</th></tr></thead>
        <tbody><tr v-for="(axis,i) in bladeAxes" :key="axis.id">
          <th>{{tr(axis.en,axis.zh)}} ({{axis.unit}})</th>
          <td v-for="(values,id) in points" :key="id" :class="{adjusted:values[i]!==0}">{{values[i].toFixed(2)}}</td>
        </tr></tbody>
      </table>
    </template>
  </div>
</template>
<style scoped>
.choices{grid-column:1/-1;border-top:1px solid #dce5f0;padding:8px 10px;min-width:0;font-size:13px;color:#254163}
.bar,header,button{display:flex;gap:6px;align-items:center;flex-wrap:wrap}
button{font:inherit;padding:5px 9px;border:1px solid #d4dfee;border-radius:5px;background:white;cursor:pointer;color:#284974;min-height:32px}
button:not(:disabled):hover,button[aria-pressed=true],button[aria-expanded=true]{color:#1b50bb;background:#ecf4ff;border-color:#92b7ec}
button:disabled{color:#73849c;background:#f5f7fa;cursor:default}
.compare{margin-left:auto}
.pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-top:10px}
header{justify-content:space-between;background:#f4f7fb;padding:5px 9px;min-height:43px}
section{border:1px solid #dae3ef;border-radius:5px;overflow:hidden;min-width:0}
table{width:100%;border-collapse:collapse;text-align:right;font-variant-numeric:tabular-nums;margin-top:8px}
th,td{padding:5px 8px;border-bottom:1px solid #e6ebf2}
thead th,td{text-align:right;white-space:nowrap}
th:first-child,caption{text-align:left}
tbody th{font-weight:400}
.adjusted{background:#f1f7ff;color:#1552bf}
caption{color:#566d87;padding:4px 7px}
@container(max-width:700px){.pair{grid-template-columns:1fr}.compare{margin-left:0}button{font-size:12px;padding:5px 7px}th,td{padding:5px 3px;font-size:12px}}
</style>

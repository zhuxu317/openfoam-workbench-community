<script setup>
import {computed} from 'vue'
const props=defineProps({series:{type:Array,default:()=>[]},axis:String,seriesName:String})
const emit=defineEmits(['update:seriesName'])
const row=computed(()=>props.series.find(s=>s.name===props.seriesName) || props.series[0]),points=computed(()=>row.value?.points || [])
const extent=computed(()=>{const p=points.value;if(!p.length)return [0,1,0,1];const x=p.map(r=>r[0]),y=p.map(r=>r[1]);let a=Math.min(...x),b=Math.max(...x),c=Math.min(...y),d=Math.max(...y);if(a===b)b=a+1;const pad=(d-c || Math.abs(c)*.01 || 1)*.08;return [a,b,c-pad,d+pad]})
const xy=p=>[48+(p[0]-extent.value[0])/(extent.value[1]-extent.value[0])*390,160-(p[1]-extent.value[2])/(extent.value[3]-extent.value[2])*144]
const path=computed(()=>points.value.map((p,i)=>(i?'L':'M')+xy(p).join(',')).join(' '))
const format=n=>Number(n.toPrecision(5)).toString()
</script>
<template>
  <div class="result-curve" v-if="series.length">
    <label>Series<select :value="row.name" aria-label="Result curve series" @change="emit('update:seriesName',$event.target.value)"><option v-for="s in series" :key="s.name" :value="s.name">{{s.name}}</option></select></label>
    <svg viewBox="0 0 460 204" role="img" :aria-label="`${row.name} against ${axis}`">
      <path d="M48 16V160H438" fill="none" stroke="#94a3b8" />
      <path v-if="points.length>1" :d="path" fill="none" stroke="#2563eb" stroke-width="1.6" />
      <circle v-for="(p,i) in points.filter((_,i)=>i===0 || i===points.length-1)" :key="i" :cx="xy(p)[0]" :cy="xy(p)[1]" r="3" fill="#2563eb"><title>{{p[0]}}: {{p[1]}}</title></circle>
      <text x="43" y="20" text-anchor="end">{{format(extent[3])}}</text><text x="43" y="160" text-anchor="end">{{format(extent[2])}}</text>
      <text x="48" y="178">{{format(extent[0])}}</text><text x="438" y="178" text-anchor="end">{{format(extent[1])}}</text><text x="245" y="198" text-anchor="middle">{{axis}}</text>
    </svg>
    <small>{{row.samples}} observed samples · {{points.length}} displayed points · lines join saved samples</small>
  </div>
</template>
<style scoped>
.result-curve label{display:grid;gap:5px;font-weight:500}.result-curve select{max-width:100%;border:1px solid #cbd5e1;background:white;padding:5px;font:inherit;font-weight:400}.result-curve svg{width:100%;display:block;margin:10px 0}.result-curve text{font:11px system-ui;fill:#475569}.result-curve small{font-size:11px;color:#64748b}
</style>

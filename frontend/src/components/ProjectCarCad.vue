<script setup>
import {computed, onBeforeUnmount, onMounted, ref, shallowRef, watch} from 'vue'
import axios from 'axios'
import { Download, RefreshCw } from '@lucide/vue'
import PlanGeometry from './PlanGeometry.vue'
import {setupText as tr} from '../utils/guidedSetup'

const props=defineProps({context:Object,values:Object})
const emit=defineEmits(['ready','clear'])
const output=shallowRef(null), view=ref(), busy=ref(false), error=ref('')
const inputs=computed(()=>({
  case_path:props.context.case_path, case_revision:props.context.case_revision,
  body_length_m:props.values.body_length_m, cabin_height_m:props.values.cabin_height_m
}))
const bytes=b64=>Uint8Array.from(atob(b64),c=>c.charCodeAt(0))
let active
function clear(){
  active?.abort()
  if(output.value)URL.revokeObjectURL(output.value.url)
  output.value=null
  busy.value=false
  error.value=''
  emit('clear')
}
async function build(){
  clear()
  const {body_length_m:l,cabin_height_m:h}=inputs.value
  if(!(l>=4.2&&l<=5.2&&h>=.35&&h<=.95)){
    error.value=tr('Length 4.2–5.2 m · Cabin 0.35–0.95 m','车长 4.2–5.2 m · 座舱高度 0.35–0.95 m')
    return
  }
  busy.value=true
  const {signal}=active=new AbortController()
  try{
    const {data}=await axios.post('/api/case/plan/car-preview',inputs.value,
      {signal,timeout:50000,headers:{'X-Workbench-UI':'1'}})
    if(signal.aborted)return
    output.value={stl:bytes(data.stl),name:'car-'+l+'m-'+h+'m.step',
      url:URL.createObjectURL(new Blob([bytes(data.step)],{type:'model/step'}))}
  }catch(e){
    if(signal.aborted)return
    error.value=e.response?.data?.detail?.message||e.response?.data?.detail||tr('Check the local FreeCAD service.','请核对本机 FreeCAD 环境。')
  }finally{if(!signal.aborted)busy.value=false}
}
watch(inputs,clear)
onMounted(build)
onBeforeUnmount(clear)
defineExpose({capture:()=>view.value.capture()})
</script>
<template>
  <div class="cad" data-testid="car-preview">
    <p v-if="busy" role="status">{{tr('Building in FreeCAD…','FreeCAD 正在建模…')}}</p>
    <p v-if="error" role="alert">{{error}}</p>
    <button v-if="!busy&&!output" @click="build"><RefreshCw :size="15"/> {{tr('Build preview','重新建模')}}</button>
    <template v-if="output">
      <PlanGeometry ref="view" :car="output" :context="context" @ready="emit('ready')" @error="emit('clear')"/>
      <a :download="output.name" :href="output.url"><Download :size="15"/> {{tr('Download STEP · 5 solids','下载 STEP · 5 个实体')}}</a>
      <p>{{tr('Preview only. Resolve wheel overlaps and ground contact before meshing.','仅供预览，划网前需处理车轮与车身的交叠及地面接触。')}}</p>
    </template>
  </div>
</template>
<style scoped>
.cad{display:grid;gap:8px;color:#355171;font-size:13px}
a,button{display:flex;align-items:center;gap:6px;justify-self:start;color:#1d53ae;padding:6px;border:1px solid #c5d4e7;border-radius:5px;background:white;cursor:pointer}
[role=alert]{color:#a3382e}
</style>

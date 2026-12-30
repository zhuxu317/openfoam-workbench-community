<script setup>
import {ref,watch,onBeforeUnmount} from 'vue'
import {setupText as tr} from '../utils/guidedSetup'
import RotorSectionView from './RotorSectionView.vue'
const props=defineProps({viewer:String,axis:Number,values:Array})
const emit=defineEmits(['ready','error'])
const frame=ref(null)
function failed(){readiness(false);emit('error')}
let port,seq=0,timeout,prevAxis=-1
function readiness(ok){
  emit('ready',ok)
}
function wait(){
  clearTimeout(timeout)
  timeout=setTimeout(()=>{failed()},7000)
}
function send(){
  readiness(false)
  if(!port)return
  const axis=props.axis
  port.postMessage({seq:++seq,values:[...props.values],axis,focus:prevAxis!==axis})
  prevAxis=axis
  wait()
}
function connect(){
  closePort()
  const channel=new MessageChannel()
  port=channel.port1
  port.onmessage=({data})=>{
    if(data?.ready){send();return}
    if(data?.seq!==seq||!Number.isFinite(data.max))return
    clearTimeout(timeout)
    readiness(true)
  }
  // The iframe has an opaque origin. Transfer a private, render-only port to its window.
  frame.value.contentWindow.postMessage('ofw:blade:1','*',[channel.port2])
  wait()
}
function closePort(){
  clearTimeout(timeout)
  port?.close()
  port=null
  prevAxis=-1
  readiness(false)
}
watch(()=>[...props.values,props.axis],()=>{if(port)send()})
onBeforeUnmount(closePort)
</script>
<template>
  <RotorSectionView v-if="viewer==='tp1337'" :values="values" :axis="axis" @ready="readiness" @error="failed"/>
  <iframe v-else :title="tr('3D blade and section','三维叶型与截面')" data-testid="rotor-frame" ref="frame" :src="viewer" @load="connect" sandbox="allow-scripts" referrerpolicy="no-referrer"/>
</template>
<style scoped>
iframe{display:block;width:100%;min-height:385px;flex:1;border:0}
@container (max-width:760px){iframe{min-height:405px}}
</style>

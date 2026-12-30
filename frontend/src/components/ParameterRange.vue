<script setup>
import {computed} from 'vue'
import {MousePointer2} from '@lucide/vue'
import {setupText as tr} from '../utils/guidedSetup'
const props=defineProps({axis:Object,index:Number,session:Object,value:Number,disabled:Boolean})
const emit=defineEmits(['takeover','adjust'])
const state=props.session.state
const a=computed(()=>props.axis)
const label=computed(()=>a.value.label??tr(a.value.en,a.value.zh))
const min=computed(()=>Math.min(a.value.min??-a.value.max,props.value))
const max=computed(()=>Math.max(a.value.max,props.value))
const pct=computed(()=>(props.value-min.value)/(max.value-min.value||1)*100)
const text=computed(()=>a.value.role?props.value+' '+a.value.unit:(props.value>0?'+':'')+props.value.toFixed(2)+' '+a.value.unit)
const test=computed(()=>a.value.role?'section-slider-':'param-')
function adjust(event){
  if(props.disabled)return
  emit('adjust')
  props.session.move(props.index,event.target.valueAsNumber)
}
</script>
<template>
  <span class="track" :class="{owned:state.locks.includes(index)}">
    <input :id="test+a.id" :data-testid="test+a.id" type="range" :min="min" :max="max" :step="a.step"
      :value="value" :disabled="disabled" :aria-label="label" :aria-valuetext="text"
      @pointerdown="emit('takeover')" @focus="!state.cursor&&(state.active=index)" @input="adjust"
      @change="session.end" @pointerup="session.end" @pointercancel="session.end" @blur="session.end"/>
    <span v-if="state.cursor?.i===index" :data-testid="a.role?'section-pointer':'blade-pointer'" aria-hidden="true" class="cursor" :class="{left:pct>50}"
      :style="{left:'calc('+pct+'% + '+(8-.16*pct)+'px)'}">
      <MousePointer2 :size="20" fill="currentColor"/><b>{{state.cursor.source==='example'?tr('Example','示例'):'Codex'}}</b>
    </span>
  </span>
</template>
<style scoped>
.track{display:block;position:relative;width:100%;min-width:0}
input{width:100%;min-width:0;accent-color:#2561d8;cursor:ew-resize;display:block;padding:0;margin:3px 0;height:20px}
input:disabled{cursor:default}
.owned input{accent-color:#0d8768}
.cursor{display:flex;position:absolute;top:65%;margin-left:-4px;white-space:nowrap;width:max-content;z-index:2;color:#7440c9;pointer-events:none;align-items:flex-start;filter:drop-shadow(0 1px 1px white)}
.cursor svg{stroke:white;stroke-width:1.2}
.cursor b{color:white;background:#7440c9;border-radius:2px 6px 6px 6px;font-size:11px;padding:1px 6px;white-space:nowrap;margin:6px 0 0 -5px;font-weight:550}
.cursor.left b{position:absolute;right:calc(100% - 4px)}
@media(pointer:coarse){input{min-height:38px}}
</style>

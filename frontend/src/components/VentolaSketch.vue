<script setup>
import {ref} from 'vue'
import {setupText as tr} from '../utils/guidedSetup'
const props=defineProps({selected:String,values:Object})
defineEmits(['select'])
const drawing=ref()
const active=k=>props.selected===k
const round=x=>Number.isFinite(x)?Number(x.toFixed(4)):'—'
const names=()=>[
  ['air/inlet',tr('Inlet','入口'),14,66,132,'#16847b'],
  ['air/outlet',tr('Outlet','出口'),475,112,116,'#2867bd'],
  ['aluminium',tr('Aluminium','铝散热器'),268,9,144,'#496885'],
  ['aluminium/heat_source',tr('Heat source','加热面'),225,286,160,'#ba4e14']
]
async function capture(){
  const clone=drawing.value.cloneNode(true)
  clone.setAttribute('xmlns','http://www.w3.org/2000/svg')
  clone.setAttribute('width','1500');clone.setAttribute('height','835')
  const url=URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(clone)],{type:'image/svg+xml'}))
  try{
    const image=new Image()
    image.src=url;await image.decode()
    const c=document.createElement('canvas')
    c.width=1500;c.height=835
    const ctx=c.getContext('2d')
    ctx.fillStyle='white';ctx.fillRect(0,0,c.width,c.height);ctx.drawImage(image,0,0,c.width,c.height)
    return c.toDataURL('image/png')
  }finally{URL.revokeObjectURL(url)}
}
defineExpose({capture})
</script>
<template>
<svg ref="drawing" viewBox="0 0 600 334" role="group" :aria-label="tr('Ventola schematic','Ventola 示意图')" font-family="sans-serif" font-size="16">
  <path d="M64 133 199 54 545 134 545 241 410 320 64 240Z M64 133 410 212 545 134 M410 212V320" fill="none" stroke="#9eb2c8" stroke-dasharray="6 5"/>
  <g @click="$emit('select','air/inlet')" cursor="pointer">
    <path d="M64 133 199 54V161L64 240Z" fill="#65d7bc" :fill-opacity="active('air/inlet')?.55:.14" stroke="#3aa197"/>
    <path v-for="y in [144,176,208]" :key="y" :transform="'translate(23 '+y+') skewY(13)'" d="M0 -3H89V-10L110 0L89 10V3H0Z" fill="#16847b"/>
    <text x="17" y="123" fill="#146962">{{round(values.inlet_speed_m_s)}} m/s</text>
  </g>
  <g @click="$emit('select','air/outlet')" cursor="pointer">
    <path d="M410 212 545 134V241L410 320Z" fill="#6aa8ff" :fill-opacity="active('air/outlet')?.52:.13" stroke="#5389d2"/>
    <path v-for="y in [161,193,225]" :key="y" :transform="'translate(465 '+y+') skewY(13)'" d="M0 -3H89V-10L110 0L89 10V3H0Z" fill="#3375cb"/>
  </g>
  <g @click="$emit('select','aluminium')" stroke="#597b9b" stroke-linejoin="round" cursor="pointer">
    <path d="M139 190 266 116 472 163 345 237Z" fill="#d1dfea"/>
    <path d="M139 190V204L345 251V237Z" fill="#849eb8"/>
    <path d="M345 251 472 177V163L345 237Z" fill="#517393"/>
    <g v-for="i in 14" :key="i" :transform="'translate('+(270-9*i)+' '+(114+5.26*i)+')'">
      <path d="M0 0V-62L192 -18V44Z" :fill="active('aluminium')?'#73adf3':'#a2b9ce'"/>
      <path d="M0 -62 4 -64 196 -20 192 -18Z" fill="#e1ecf7"/>
      <path d="M192 -18 196 -20V42L192 44Z" fill="#537795"/>
    </g>
  </g>
  <g @click="$emit('select','aluminium/heat_source')" cursor="pointer">
    <path d="M179 214 325 247V261L179 228Z M325 247 401 203V217L325 261Z" :fill="active('aluminium/heat_source')?'#f47718':'#eba16a'" stroke="#a9490e"/>
    <path v-for="i of [0,1,2]" :key="i" :transform="'translate('+(201+i*37)+' '+(259+i*8)+')'" d="M-3 0V-16H-9L0 -27 9 -16H3V0Z" fill="#da6b18"/>
    <text x="126" y="289" fill="#a64813">{{round(values.heat_source_power_w)}} W</text>
  </g>
  <g v-for="[key,title,x,y,w,color] in names()" :key="key" :transform="'translate('+x+' '+y+')'" role="button" tabindex="0" :aria-label="key" :aria-pressed="active(key)" cursor="pointer"
    @click="$emit('select',key)" @keydown.enter="$emit('select',key)" @keydown.space.prevent="$emit('select',key)">
    <rect :width="w" height="36" rx="6" :stroke="color" :fill="active(key)?color:'#fff'"/>
    <text :x="w/2" y="24" font-weight="600" :fill="active(key)?'white':color" text-anchor="middle">{{title}}</text>
  </g>
</svg>
</template>
<style scoped>svg{display:block;width:100%;max-height:430px}g[role=button]:hover rect{stroke-width:2.5}</style>

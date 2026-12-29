<script setup>
import { computed, ref } from 'vue'
import { Check, Copy } from '@lucide/vue'
import SectionHelp from './SectionHelp.vue'
import { uiText } from '../i18n/index.js'
import { setupText as tr } from '../utils/guidedSetup'
import { cellCount, meshLevels } from '../lib/meshResolution'
const props=defineProps({kind:String, cells:Array, base:Array, maxCells:Number, sampled:Boolean, disabled:Boolean})
const emit=defineEmits(['change'])
const trial=ref(null), copied=ref(false), copyFailed=ref(false)
const native=computed(()=>props.kind==='native')
const current=computed(()=>native.value ? trial.value || props.base : props.cells)
const tuple=computed(()=>'('+current.value.join(' ')+')')
function choose(level){
  copied.value=copyFailed.value=false
  if(native.value)trial.value=level.cells
  emit('change',[...level.cells])
}
async function copyCounts(){
  const value=tuple.value
  try {
    await navigator.clipboard.writeText(value)
    if(tuple.value===value)copied.value=true
  } catch { copyFailed.value=true }
}
const levels=computed(()=>meshLevels(props.kind,props.base,props.maxCells,props.sampled))
const count=computed(()=>cellCount(props.kind,current.value))
const cad=computed(()=>props.kind==='cad')
const title=computed(()=>cad.value?tr('Background mesh','背景网格'):tr('Mesh resolution','网格精度'))
const labels=computed(()=>[tr('Coarsest','最粗'),tr('Coarse','粗'),tr('Base','基准'),tr('Fine','细'),tr('Finest','最细')])
const format=n=>n.toLocaleString()
const active=computed(()=>levels.value.findIndex(l=>!l.reason&&l.cells.join()===current.value?.join()))
function hint(level){
  if(level.reason==='inlet')return tr('Inlet exceeds 1,024 faces','入口超过 1,024 个面')
  if(level.reason==='limit')return tr('Exceeds cell limits','超出网格限制')
  if(level.reason)return tr('Same counts after rounding','取整后与相邻档位相同')
  return level.cells.join(' × ')+' · '+format(level.count)
}
</script>
<template>
  <section v-if="levels.length" class="resolution">
    <header>
      <strong>{{ title }}</strong>
      <SectionHelp :label="title" :summary="native?tr('Estimate from the single block in blockMeshDict. Copy the counts to edit the file separately.','按 blockMeshDict 中的单块分段数估算。可复制分段数，在编辑器中另行修改。'):tr('Scale the base counts from 0.5× to 1.5×. Only the draft changes. You can also enter exact counts below.','按基准分段数的 0.5–1.5 倍调整，只修改草稿。也可在下方直接输入。')"
        :details="[tr('U + p counts four double-precision values per cell for one snapshot. Mesh, matrices, other fields and file overhead are excluded.','U + p 按一次快照、每个单元四个双精度数估算，不含网格、矩阵、其他场及文件开销。'),
          cad ? tr('Surface refinement and cutting change the final count. Check the generated mesh.','表面细化和切割会改变最终数量，请核对生成后的网格。') : tr('Check accuracy separately with a mesh sensitivity study.','计算精度需要另做网格敏感性研究。'),uiText('mesh.qualityHelp')]"/>
      <span v-if="native">{{ tr('Estimate only','仅估算') }}</span>
      <span v-else-if="active<0">{{ tr('Custom','自定义') }}</span>
    </header>
    <div role="group" :aria-label="title">
      <button type="button" v-for="(level,i) in levels" :key="i" :disabled="disabled||!!level.reason"
        :aria-pressed="active===i" :aria-label="labels[i]" :title="labels[i]+' · '+hint(level)" :aria-description="hint(level)"
        @click="choose(level)">
        <span class="level-name">{{ labels[i] }}</span><span class="scale">{{ level.scale }}×</span>
      </button>
    </div>
    <div class="numbers" v-if="count">
      <strong>{{ format(count) }} {{ cad?tr('base cells','背景单元'):tr('cells','单元') }}</strong>
      <span>U + p ≈ {{ format(Math.ceil(count/32)) + ' KiB' }}</span>
    </div>
    <div v-if="native" class="numbers">
      <code>{{ tuple }}</code>
      <button type="button" :aria-label="tr('Copy block counts','复制分段数')" @click="copyCounts"><component :is="copied?Check:Copy" :size="15"/></button>
      <span role="alert" v-if="copyFailed">{{ tr('Select and copy the counts','请选中分段数手动复制') }}</span>
    </div>
    <p v-if="levels.some(l=>['limit','inlet'].includes(l.reason))">{{ tr('Disabled levels exceed mesh limits.','部分档位超出网格限制。') }}</p>
  </section>
</template>
<style scoped>
.resolution{container-type:inline-size;margin:6px 0;padding:6px 8px;color:#244260;font-size:13px}
.numbers button{padding:6px;color:#2462af}
code{user-select:all}
header,.numbers{display:flex;align-items:center;gap:4px;flex-wrap:wrap}
header>span,.numbers>span{color:#4d647e;margin-left:auto}
[role=group]{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));margin:6px 0;border:1px solid #cfdaea;border-radius:5px;overflow:hidden}
button{min-height:32px;font-size:12px;line-height:1.3;padding:3px 1px;background:white;overflow-wrap:anywhere}
button+button{border-left:1px solid #dbe4f0}
button[aria-pressed=true]{background:#e7f0ff;color:#174bbb;font-weight:650;box-shadow:inset 0 -2px #2563eb}
button:disabled{background:#f6f7f9;color:#8493a5}
button:enabled:hover{background:#edf4ff}
button:focus-visible{outline:2px solid #2563eb;outline-offset:-2px}
p{color:#92400e}
.scale{display:none}
@container(max-width:300px){.level-name{display:none}.scale{display:inline;font-size:clamp(10px,6cqi,12px);letter-spacing:-.03em}}
</style>

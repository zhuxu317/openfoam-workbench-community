<script setup>
import { Target, Box, Wind, SlidersHorizontal, ChartLine, ClipboardCheck, Check, CircleAlert, Pencil } from '@lucide/vue'
import { setupText as tr } from '../utils/guidedSetup'
defineProps({tabs:Array,active:String,count:Number})
defineEmits(['select'])
const icons={goal:Target,geometry:Box,flow:Wind,design:SlidersHorizontal,outputs:ChartLine,review:ClipboardCheck}
</script>
<template>
  <nav :aria-label="tr('Plan progress','方案进度')" data-testid="plan-progress">
    <button v-for="tab in tabs" :key="tab.id" :aria-current="active===tab.id?'step':undefined" :class="tab.status"
      :data-testid="'section-'+tab.id" @click="$emit('select',tab.id)">
      <span><component :is="icons[tab.id]" :size="16"/>{{tab.label}}</span>
      <small v-if="tab.status==='questions'"><CircleAlert :size="13"/>{{count}} {{tr('open','项待核对')}}</small>
      <small v-else-if="tab.status==='missing'"><CircleAlert :size="13"/>{{tr('Incomplete','待补充')}}</small>
      <small v-else-if="tab.status==='change'"><Pencil :size="12"/>{{tr('Changed','有改动')}}</small>
      <small v-else><Check :size="13"/>{{tr('Planned','已规划')}}</small>
    </button>
  </nav>
</template>
<style scoped>
nav{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:6px;background:white;z-index:2;position:sticky;top:0;padding:4px 0}
button{display:grid;gap:3px;text-align:left;align-content:start;cursor:pointer;border-radius:5px 5px 0 0;padding:8px 8px 6px;font-size:14px;font-weight:550;background:white;color:#314763;border-bottom:3px solid #87c6b7}
button:hover{background:#f3f6fb}
button span,small{display:flex;align-items:center;gap:5px}
small{font-size:12px;font-weight:450;color:#097966}
.missing,.questions{border-color:#edcc91}
.missing small,.questions small{color:#955208}
.change{border-color:#99bdfa}.change small{color:#225abb}
button[aria-current]{background:#edf4ff;color:#1c54c6;border-color:#2463ea;font-weight:650}
svg{flex:none}
@container (max-width:850px){button{font-size:13px;padding:7px 3px}nav{gap:4px}}
@container (max-width:680px){nav{grid-template-columns:repeat(3,minmax(0,1fr))}button{padding:5px;gap:1px}button span,small{gap:3px}}
@container (max-width:390px){button span svg{display:none}button{font-size:12px}small{font-size:11px}}
</style>

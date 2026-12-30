<script setup>
import { ChartNoAxesColumn, ArrowRight } from '@lucide/vue'
import { setupText as tr } from '../utils/guidedSetup'
import trials from '../lib/verified-trials.json'

defineProps({disabled:Boolean})
defineEmits(['preview'])
const {points, time_s:time, mesh} = trials.channel
const maxDrop = Math.max(...points.map(p=>p.pressure_drop_m2_s2))
</script>

<template>
  <details data-testid="channel-records">
    <summary>
      <ChartNoAxesColumn :size="15" />
      {{ tr('Compare three recorded channel runs','对比通道流的三组试算记录') }}
    </summary>
    <p>{{tr('Recorded startup only','历史启动试算')}} · {{trials.runtime}} · {{mesh.cells}} {{tr('cells','单元')}} · {{time}} s · {{tr('Convergence not assessed','未评估收敛')}}</p>
    <div class="runs" role="group" :aria-label="tr('Preview one operating point','选择一个工况预览')">
      <button v-for="p in points" :key="p.id" type="button" :disabled="disabled"
        :data-testid="'sample-'+p.id" @click="$emit('preview',p)">
        <span><b>{{p.id}}</b> {{p.speed_m_s.toFixed(3)}} m/s</span>
        <span class="drop"><span :style="{width:(100*p.pressure_drop_m2_s2/maxDrop)+'%'}"></span></span>
        <span>{{p.pressure_drop_m2_s2.toFixed(7)}} m²/s²</span>
        <span class="action">{{tr('Preview','预览')}} {{(p.inlet_flow_m3_s*60000).toFixed(2)+' L/min'}} <ArrowRight :size="14"/></span>
      </button>
    </div>
    <p>{{tr('Bars show the difference in area-averaged kinematic pressure, inlet minus outlet. Each preview uses one flow rate.','横条表示进出口的面积平均运动学压差。每次仅预览一档流量。')}}</p>
  </details>
</template>

<style scoped>
details{color:#35455e;font-size:13px;margin:.6rem 0 1rem;min-width:0}
summary{cursor:pointer;color:#23518b;width:fit-content;padding:.25rem 0}
summary svg,.action svg{display:inline-block;vertical-align:-2px}
p{margin:.35rem 0;color:#566780}
.runs{display:grid;gap:3px;container-type:inline-size}
button{display:grid;grid-template-columns:108px minmax(20px,1fr) 125px 128px;align-items:center;gap:10px;border:1px solid #dde7f2;border-radius:5px;background:white;text-align:left;color:inherit;font:inherit;font-variant-numeric:tabular-nums;cursor:pointer;padding:8px}
button:is(:hover,:focus-visible){background:#f0f6ff;border-color:#6694d8}
button:disabled{opacity:.6;cursor:default}
.drop{display:block;height:6px;background:#e8edf4;border-radius:3px}
.drop span{display:block;height:100%;background:#0d8092;border-radius:3px}
.action{color:#1e55a0;text-align:right}
@container(max-width:510px){button{grid-template-columns:1fr 1fr;padding:7px;gap:6px;font-size:12px}.drop{grid-column:1 / -1;grid-row:3}.action{grid-column:1 / -1;text-align:left}}
</style>

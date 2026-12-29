<script setup>
import { computed } from 'vue'
import { chartMetrics, displayValue, rpmText, numberText as num } from '../lib/planDesign'
import { setupText as tr } from '../utils/guidedSetup'
const props = defineProps({ design:Object, selected:String, observed:Object, lengthUnit:{type:String,default:"m"} })
defineEmits(['select','field'])
const dimension = n=>num(displayValue(n,props.lengthUnit))
const v = computed(()=>props.design.values)
const metrics = computed(()=>chartMetrics(props.design))
const depth = computed(()=>Math.max(32,Math.min(126,360*v.value.width_m/v.value.length_m || 80)))
const cooling = computed(()=>props.design.model==='cooling')
const ventola = computed(()=>cooling.value && props.observed?.template==='electronics-cooling-ventola')
const hasSketch = computed(()=>ventola.value || ['channel','mixer','backward_step','cht_two_layer','car_aero'].includes(props.design.model))
const quantity = (n, unit) => Number.isFinite(n) ? num(n)+' '+unit : '—'
const length = n => quantity(displayValue(n,props.lengthUnit),props.lengthUnit)
const objects = computed(()=>props.design.objects)
const located = computed(()=>objects.value.length && objects.value.every(o=>['x_m','y_m'].every(k=>Number.isFinite(o.values[k]))))
function position(o,i){
  if (!located.value) return [88+(i%3)*169,65+Math.floor(i/3)*112]
  return ['x_m','y_m'].map((k,j)=>{
    const points=objects.value.map(t=>t.values[k]), min=Math.min(...points), max=Math.max(...points)
    const t=max>min?(o.values[k]-min)/(max-min):.5
    return j ? 194-132*t : 88+338*t
  })
}
const titleValue = o=>({chip:[o.values.power_w,' W'],fan:[o.values.flow_m3_s,' m³/s'],feed:[o.values.flow_m3_s,' m³/s'],
  vent:[o.values.flow_m3_s,' m³/s'],fire:[o.values.hrr_kw,' kW'],building:[o.values.height_m,' m']})[o.kind]
const tag = o=>titleValue(o) ? num(titleValue(o)[0])+titleValue(o)[1] : o.id
</script>
<template>
  <div class="sketch">
    <div class="caption"><strong>{{ tr('Design sketch','方案示意') }}</strong><span>{{ tr('Not to scale','非等比例') }}</span></div>
    <svg v-if="design.model==='channel'" viewBox="0 0 516 223" role="group" :aria-label="tr('Channel','流道')">
      <defs><linearGradient id="pass" x2="0" y2="100%"><stop stop-color="#bfdbfe"/><stop offset="1" stop-color="#e0f2fe"/></linearGradient></defs>
      <g transform="translate(0 110)">
        <g role="button" tabindex="0" @click="$emit('field','length_m')" @keydown.enter="$emit('field','length_m')">
          <rect x="78" :y="-depth/2" width="360" :height="depth" fill="url(#pass)" stroke="#5086be"/>
          <path :d="'M78 '+(-depth/2)+'l22 -18h360l-22 18Z'" fill="#dae9f7" stroke="#719ac6"/>
          <path d="M78 81v9m360-9v9M78 85H438" stroke="#688ab2"/><text x="258" y="103">{{ dimension(v.length_m) }} {{ lengthUnit }}</text>
        </g>
        <g role="button" tabindex="0" @click="$emit('field','width_m')" @keydown.enter="$emit('field','width_m')">
          <text x="258" :y="-depth/2-28">{{ dimension(v.width_m) }} × {{ dimension(v.height_m) }} {{ lengthUnit }}</text>
        </g>
        <g role="button" tabindex="0" @click="$emit('field','flow_m3_s')" @keydown.enter="$emit('field','flow_m3_s')">
          <path d="M18 -3H117V-10L134 0 117 10V3H18Z" fill="#087e82"/>
          <text x="43" y="24">{{ tr('Inlet','入口') }}</text>
          <text x="258" y="5">{{ num(metrics.velocity) }} m/s</text>
        </g>
        <g role="button" tabindex="0" @click="$emit('field','outlet_m2_s2')" @keydown.enter="$emit('field','outlet_m2_s2')">
          <path d="M382 -3H481V-10L498 0 481 10V3H382Z" fill="#2b63bd"/>
          <text x="474" y="24">{{ tr('Outlet','出口') }}</text>
        </g>
      </g>
    </svg>
    <svg v-if="design.model==='backward_step'" viewBox="0 0 516 176" role="group" :aria-label="tr('Backward-facing step','后向台阶')">
      <path d="M66 47H461V131H216V104H66Z" fill="#dbeafe" stroke="#5486b6"/>
      <g role="button" tabindex="0" @click="$emit('field','inlet_speed_m_s')" @keydown.enter="$emit('field','inlet_speed_m_s')">
        <path d="M30 74H105V67L120 77 105 87V80H30Z" fill="#087e82"/>
        <text x="88" y="31">{{ tr('Inlet','入口') }} · {{ quantity(v.inlet_speed_m_s,'m/s') }}</text>
      </g>
      <g role="button" tabindex="0" @click="$emit('field','step_height_m')" @keydown.enter="$emit('field','step_height_m')">
        <path d="M198 104h14m-14 27h14m-7-27v27" fill="none" stroke="#365d83"/>
        <text x="215" y="154">{{ tr('Step height','台阶高度') }} · {{ length(v.step_height_m) }}</text>
      </g>
      <g role="button" tabindex="0" @click="$emit('field','outlet_m2_s2')" @keydown.enter="$emit('field','outlet_m2_s2')">
        <path d="M424 89H488V82L503 92 488 102V95H424Z" fill="#2b63bd"/>
        <text x="407" y="31">{{ tr('Outlet','出口') }} · {{ quantity(v.outlet_m2_s2,'m²/s²') }}</text>
      </g>
    </svg>
    <svg v-if="design.model==='cht_two_layer'" viewBox="0 0 516 222" role="group" :aria-label="tr('Two-layer thermal setup','双层传热示意')">
      <g role="button" tabindex="0" @click="$emit('field','cold_wall_k')" @keydown.enter="$emit('field','cold_wall_k')">
        <text x="259" y="26">{{ tr('Air outer wall','空气层外壁') }} · {{ quantity(v.cold_wall_k,'K') }}</text>
        <path d="M94 41H424" stroke="#306ea7" stroke-width="4"/>
      </g>
      <g role="button" tabindex="0" @click="$emit('field','air_layer_m')" @keydown.enter="$emit('field','air_layer_m')">
        <rect x="94" y="43" width="330" height="68" fill="#dceefc" stroke="#7ea8c7"/>
        <text x="259" y="76">{{ tr('Air','空气') }} · {{ length(v.air_layer_m) }}</text>
      </g>
      <g role="button" tabindex="0" @click="$emit('field','plate_layer_m')" @keydown.enter="$emit('field','plate_layer_m')">
        <rect x="94" y="111" width="330" height="66" fill="#fbe8d5" stroke="#c5905d"/>
        <text x="259" y="153">{{ tr('Solid plate','固体层') }} · {{ length(v.plate_layer_m) }}</text>
      </g>
      <rect x="179" y="102" width="160" height="18" rx="3" fill="#f6fafe"/>
      <text x="259" y="115">{{ tr('Thermal interface','传热界面') }}</text>
      <g role="button" tabindex="0" @click="$emit('field','hot_wall_k')" @keydown.enter="$emit('field','hot_wall_k')">
        <path d="M94 178H424" stroke="#b65c39" stroke-width="4"/>
        <text x="259" y="203">{{ tr('Plate outer wall','固体层外壁') }} · {{ quantity(v.hot_wall_k,'K') }}</text>
      </g>
    </svg>
    <svg v-if="design.model==='car_aero'" viewBox="0 0 516 165" role="group" :aria-label="tr('Car external flow schematic','车外流示意')">
      <path d="M154 111V93L179 76L230 73L259 45H324L366 78L395 86L413 110Z" fill="#dbeafe" stroke="#5486b6"/>
      <circle cx="205" cy="111" r="13" fill="#324c70"/><circle cx="363" cy="111" r="13" fill="#324c70"/>
      <g role="button" tabindex="0" @click="$emit('field','inlet_speed_m_s')" @keydown.enter="$emit('field','inlet_speed_m_s')">
        <path d="M29 79H109V72L125 82 109 92V85H29Z" fill="#087e82"/>
        <text x="80" y="62">{{ quantity(v.inlet_speed_m_s,'m/s') }}</text>
      </g>
      <g role="button" tabindex="0" @click="$emit('field','body_length_m')" @keydown.enter="$emit('field','body_length_m')">
        <path d="M154 135v8m259-8v8m-259-4h259" stroke="#365d83"/>
        <text x="285" y="158">{{ tr('Body length','车身长度') }} · {{ length(v.body_length_m) }}</text>
      </g>
      <g role="button" tabindex="0" @click="$emit('field','cabin_height_m')" @keydown.enter="$emit('field','cabin_height_m')">
        <text x="312" y="27">{{ tr('Cabin height','座舱高度') }} · {{ length(v.cabin_height_m) }}</text>
      </g>
    </svg>
    <svg v-if="ventola" viewBox="0 0 516 162" role="group" :aria-label="tr('Heat-sink schematic','散热器示意')">
      <rect x="209" y="102" width="197" height="13" fill="#6887a9"/>
      <path v-for="i in 8" :key="i" :d="'M'+(218+i*22)+' 103V46'" stroke="#6887a9" stroke-width="9"/>
      <g role="button" tabindex="0" @click="$emit('field','inlet_speed_m_s')" @keydown.enter="$emit('field','inlet_speed_m_s')">
        <path d="M37 69H153V62L170 72 153 82V75H37Z" fill="#087e82"/>
        <text x="106" y="53">{{ quantity(v.inlet_speed_m_s,'m/s') }}</text>
      </g>
      <g role="button" tabindex="0" @click="$emit('field','inlet_temperature_k')" @keydown.enter="$emit('field','inlet_temperature_k')">
        <text x="106" y="103">{{ quantity(v.inlet_temperature_k,'K') }}</text>
      </g>
      <g role="button" tabindex="0" @click="$emit('field','heat_source_power_w')" @keydown.enter="$emit('field','heat_source_power_w')">
        <rect x="267" y="115" width="82" height="7" fill="#d98048"/>
        <text x="308" y="147">{{ tr('Heating power','加热功率') }} · {{ quantity(v.heat_source_power_w,'W') }}</text>
      </g>
    </svg>
    <svg v-if="design.model==='mixer'" viewBox="0 0 516 222" role="group" :aria-label="tr('Rotor','转子')">
      <g transform="translate(144 110)" role="button" tabindex="0" @click="$emit('field','omega_rad_s')" @keydown.enter="$emit('field','omega_rad_s')">
        <circle r="98" stroke="#6b8eb2" stroke-width="5" fill="#e1effc"/>
        <circle r="74" stroke="#178281" stroke-width="2" stroke-dasharray="4 3" fill="#ceebe7"/>
        <path v-for="i in 4" :key="i" :transform="'rotate('+i*90+')'" d="M-7 0L-11 -64H7L12 0Z" fill="#42729c"/>
        <circle r="18" stroke="#3b6590" stroke-width="5" fill="#fff"/>
        <path v-if="v.omega_rad_s" :transform="v.omega_rad_s>0?'scale(1 1)':'scale(1 -1)'" d="M86 1A86 86 0 0 0 0 -86m10 -7L0 -86l10 7" stroke="#1364ca" stroke-width="3" fill="none"/>
      </g>
      <text x="374" y="86" style="font-size:21px">{{ rpmText(metrics.rpm) }} {{ tr('rpm','转/分') }}</text>
      <text x="374" y="116">{{ tr('Axis','转轴') }} {{ observed.axis||'—' }}</text>
      <text x="374" y="146">{{ tr('Schematic rotor','转子示意') }}</text>
    </svg>
    <div v-if="design.model==='urban'" class="wind"><span :style="{transform:'rotate('+(-(v.angle_deg||0))+'deg)'}">{{ v.angle_deg!=null?'→':'?' }}</span>{{ num(v.wind_m_s) }} m/s · {{ num(v.angle_deg) }}°</div>
    <p v-if="design.model==='fire' || cooling&&(!ventola||Number.isFinite(v.ambient_c))" class="ambient">{{ tr('Ambient','环境') }} {{ num(v.ambient_c) }} °C</p>
    <div class="objects" v-if="objects.length">
      <svg :viewBox="'0 0 516 '+(located?265:Math.ceil(objects.length/3)*112+22)" role="group">
        <g v-for="(o,i) of objects" :key="o.id" :transform="'translate('+position(o,i).join(' ')+')'"
          role="button" :aria-label="o.name" tabindex="0" @click="$emit('select',o.id)" @keydown.enter="$emit('select',o.id)">
          <title>{{ o.name }} · {{ o.id }}</title>
          <rect width="150" height="100" x="-75" y="-50" rx="8" fill="#fff" :stroke="o.id===selected?'#2864d9':'#cbd9e6'" :stroke-width="o.id===selected?2:1"/>
          <g v-if="['fan','vent','feed'].includes(o.kind)" transform="translate(0 -20)">
            <circle r="22" stroke="#329a98" fill="#e2f6f5"/><path v-for="b in 5" :key="b" :transform="'rotate('+72*b+')'" fill="#138581" d="M0 0Q-16 -23 2 -17Q9 -12 0 0"/>
          </g>
          <g v-else-if="o.kind==='chip'" transform="translate(0 -20)">
            <path v-for="pin in 5" :key="pin" :transform="'translate('+((pin-3)*7)+' 0)'" d="M0 -20V20" stroke="#ab7f44" stroke-width="3"/>
            <rect x="-24" y="-15" width="48" height="30" fill="#324c70" rx="4"/><rect x="-14" y="-9" width="28" height="18" fill="#eda654" rx="2"/>
          </g>
          <path v-else-if="o.kind==='fire'" d="M0 -44Q24 -22 10 -4Q-24 6 -13 -25Q-5 -14 0 -44" fill="#df752a"/>
          <path v-else-if="o.kind==='building'" d="M-20 1V-33L4 -39L21 -32V1Z" fill="#517da4"/>
          <circle v-else cy="-20" r="13" stroke="#225bc0" fill="#b9d1fa"/>
          <text y="17">{{ o.name.length>17?o.name.slice(0,16)+'…':o.name }}</text><text y="37" style="fill:#507090">{{ tag(o) }}</text>
        </g>
      </svg>
    </div>
    <p class="note" v-if="objects.length">{{ located?tr('XY projection · symbols not to scale','XY 投影 · 符号非等比例'):tr('Object layout only · positions to confirm','对象示意 · 位置待确认') }}</p>
    <p class="note" v-else-if="!hasSketch">{{ tr('Add an object to outline the design.','添加对象后可查看方案示意。') }}</p>
    <p class="note" v-if="metrics.fractions.length">{{ metrics.fractions.map(row=>row.name+' '+num(row.fraction)+'%').join(' · ') }}</p>
  </div>
</template>
<style scoped>
.sketch{border:1px solid #d5e0ec;border-radius:10px;overflow:hidden;background:radial-gradient(#d5e1ee .8px,transparent 1px) 0 0/16px 16px,#f6fafe}
.caption,.note,.ambient,.wind{display:flex;gap:8px;align-items:center;padding:11px 15px;color:#51667f;font-size:13px}
.caption{justify-content:space-between;background:#ffffffdf;border-bottom:1px solid #e0e9f4}
.caption strong{color:#1b3657}
.note{justify-content:center;text-align:center;background:#f2f7fc}
.objects{overflow:auto;max-height:340px}
svg{width:100%;display:block}
text{font-size:14px;fill:#1e4268;font-weight:550;text-anchor:middle}
g[role=button]{cursor:pointer}
g[role=button]:hover{filter:brightness(.91)}
.wind span{font-size:31px;color:#2658a8;display:block}
</style>

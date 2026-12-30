<script setup>
import { computed, nextTick, ref } from 'vue'
import { chartMetrics } from '../lib/planDesign.js'
import { setupText as tr } from '../utils/guidedSetup'

const props = defineProps({
  tutorialId: { type: String, required: true },
  design: { type: Object, required: true },
  selected: { type: String, default: '' },
})
const emit = defineEmits(['select'])
const drawing = ref()
const hover = ref('')
const figure = computed(() => ({
  'simple-rotor-tutorial': 'mixer',
  'channel-teaching': 'channel',
  'backward-step-teaching': 'backward_step',
  'car-aero-tutorial': 'car_aero',
  'fm-cartons-tutorial': 'fire',
})[props.tutorialId])
const value = computed(() => props.design.values || {})
const probes = computed(() => (props.design.objects || []).filter(o=>o.kind==='probe'))
const inGap = computed(() => probes.value.filter(({values:v}) =>
  Math.abs(v.x_m)<.0762 && Math.abs(v.y_m)<.5334 && v.z_m>=.1524 && v.z_m<=2.7432))
const rpm = computed(() => Number.isFinite(value.value.omega_rad_s) ? value.value.omega_rad_s * 30 / Math.PI : null)
const channelSpeed = computed(()=>{
  const v=value.value
  if(!(v.width_m>0&&v.height_m>0&&v.flow_m3_s>0))return '—'
  const speed=chartMetrics({...props.design,objects:props.design.objects??[]}).velocity
  return Number.isFinite(speed)?Number(speed.toPrecision(5))+' m/s':'—'
})
const quantity = (key, unit, scale = 1) => {
  const n = value.value[key]
  return Number.isFinite(n) ? Number((n * scale).toPrecision(6)) + ' ' + unit : '—'
}
const marks = computed(() => {
  const mark = (label, detail, step, field, x, y, line) => ({ label, detail, step, field, x, y, line })
  const inlet = mark(tr('Inlet', '入口'), quantity('inlet_speed_m_s', 'm/s'), 2, 'inlet_speed_m_s', 10, 9, 'M93 63V77L48 100')
  const outlet = mark(tr('Outlet pressure', '出口运动学压力'), quantity('outlet_m2_s2', 'm²/s²'), 2, 'outlet_m2_s2', 414, 9, 'M506 63V77L552 100')
  switch (figure.value) {
    case 'channel':
      return {
        inlet: mark(tr('Inlet flow','入口体积流量'),quantity('flow_m3_s','L/min',60000),2,'flow_m3_s',10,9,'M93 63V83L112 114'),
        length: mark(tr('Length','通道长度'),quantity('length_m','mm',1000),1,'length_m',212,9,'M300 63V96'),
        outlet: {...outlet,line:'M506 63V109'},
        width: mark(tr('Width','宽度'),quantity('width_m','mm',1000),1,'width_m',10,252,'M98 252V230L115 193'),
        height: mark(tr('Height','高度'),quantity('height_m','mm',1000),1,'height_m',212,252,'M300 252V238L373 220'),
        check: mark(tr('Pressure drop','运动学压降'),'Δp = pᵢₙ − pₒᵤₜ',3,'',414,252,'M502 252V240L451 190')
      }
    case 'mixer': {
      const speed = rpm.value == null ? '—' : (rpm.value > 0 ? '+' : '') + Number(rpm.value.toFixed(2)) + ' rpm'
      return {
        vessel: mark(tr('Fixed tank wall', '固定罐壁'), 'R = 50 mm', 1, '', 350, 8, 'M196 41H350'),
        motion: mark(tr('Rotor speed', '转子转速'), speed, 2, 'omega_rad_s', 350, 69, 'M160 104H300L322 95H350'),
        inner: mark(tr('Inner probe', '内侧测点'), 'P0 · +X 30 mm', 3, '', 350, 130, 'M229 156L252 123H304L327 156H350'),
        outer: mark(tr('Outer probe', '外侧测点'), 'P1 · +X 42 mm', 3, '', 350, 191, 'M258 156L292 190L319 217H350'),
        ami: mark(tr('Sliding interface', '滑动接口'), 'AMI · R = 35 mm', 1, '', 350, 252, 'M206 224L274 278H350'),
      }
    }
    case 'backward_step':
      return {
        inlet,
        duct: mark(tr('Channel', '流道'), tr('6 blocks · 8 patches', '6 块 · 8 个边界'), 1, '', 212, 9, 'M300 63V96'),
        outlet,
        height: mark(tr('Step height', '台阶高度'), quantity('step_height_m', 'mm', 1000), 2, 'step_height_m', 10, 252, 'M105 252V236L175 221'),
        check: mark(tr('Check for reversal', '检查回流'), tr('Near-wall Uₓ', '近壁流向速度 Uₓ'), 3, '', 212, 252, 'M300 252V210'),
        bottom: mark(tr('Lower wall', '下游底壁'), 'noSlip', 2, '', 414, 252, 'M502 252V222'),
      }
    case 'car_aero':
      return {
        inlet,
        body: mark(tr('Body length', '车身长度'), quantity('body_length_m', 'm'), 2, 'body_length_m', 212, 9, 'M300 63V124'),
        outlet,
        wheels: mark(tr('Stationary wheels', '静止车轮'), tr('4 wheels', '4 个车轮'), 1, '', 10, 252, 'M98 252V239L188 209'),
        area: mark(tr('Reference area', '气动参考面积'), quantity('reference_area_m2', 'm²'), 2, 'reference_area_m2', 212, 252, 'M300 252V200'),
        wake: mark(tr('Wake section', '尾流截面'), tr('Proposed plane', '待确认位置'), 3, '', 414, 252, 'M502 252V238L472 204'),
      }
    case 'fire':
      return {
        cartons: mark(tr('Four cartons', '四个纸箱'), '1.0668 m', 1, '', 350, 8, 'M265 58L306 35H350'),
        ambient: mark(tr('Ambient', '环境温度'), quantity('ambient_c', '°C'), 2, 'ambient_c', 350, 69, 'M325 96H350'),
        gap: mark(tr('Clear gap', '水平净间距'), '152.4 mm', 1, '', 350, 130, 'M188 157H350'),
        probes: mark(tr('Proposed probes', '建议测点'), probes.value.length ? inGap.value.length+' / '+probes.value.length+tr(' in gap',' 位于间隙') : tr('Confirm depth', '深度待确认'), 3, '', 350, 191, 'M175 209V168L290 168L325 217H350'),
        hrr: mark(tr('Heat release rate', '热释放率'), tr('Plan only · W', '仅规划 · W'), 3, '', 350, 252, 'M292 279H350'),
      }
    default: return {}
  }
})
const stacked = computed(() => ['mixer', 'fire'].includes(figure.value))
const width = computed(() => stacked.value ? 236 : 176)
function active(key) {
  const item = marks.value[key]
  return Boolean(props.selected && (item.label === props.selected || item.field === props.selected))
}
function lit(key) { return hover.value === key || active(key) }
function select(key) {
  const { label, field, step } = marks.value[key]
  emit('select', { label, field, step })
}
function hit(key) {
  return {
    'data-part': key, cursor: 'pointer',
    onClick: () => select(key),
    onPointerenter: () => { hover.value = key },
    onPointerleave: () => { hover.value = '' },
  }
}
async function snapshot() {
  await nextTick()
  const copy = drawing.value.cloneNode(true)
  copy.setAttribute('width', '1500')
  copy.setAttribute('height', '850')
  const data = new XMLSerializer().serializeToString(copy)
  const url = URL.createObjectURL(new Blob([data], { type: 'image/svg+xml' }))
  try {
    const image = new Image()
    image.src = url
    await image.decode()
    const canvas = document.createElement('canvas')
    canvas.width = image.naturalWidth
    canvas.height = image.naturalHeight
    canvas.getContext('2d').drawImage(image, 0, 0)
    return canvas.toDataURL('image/png')
  } finally { URL.revokeObjectURL(url) }
}
defineExpose({ snapshot })
</script>

<template>
  <svg v-if="figure && design.model === figure" ref="drawing" viewBox="0 0 600 340" font-family="sans-serif" font-size="16"
    role="group" :aria-label="tr('Tutorial schematic', '教程示意图')" data-testid="tutorial-sketch" stroke-linejoin="round">
    <rect width="600" height="340" fill="#fff"/>
    <g v-if="figure === 'mixer'" transform="translate(156 156)">
      <g v-bind="hit('vessel')">
        <circle r="122" :fill="lit('vessel')?'#bddbf9':'#dfedf9'" :stroke="lit('vessel')?'#1262c4':'#496986'" stroke-width="3"/>
      </g>
      <g v-bind="hit('ami')">
        <circle r="85.4" :fill="lit('ami')?'#d1f5f0':'#f7fbff'" stroke="#188279" stroke-dasharray="6 4" :stroke-width="lit('ami')?4:2"/>
        <circle r="85.4" fill="none" stroke="transparent" stroke-width="17"/>
      </g>
      <path d="M0-110V110M-110 0H116" stroke="#94a8c1" stroke-dasharray="4 4" pointer-events="none"/>
      <g v-bind="hit('motion')" :fill="lit('motion')?'#1865ce':'#4475a8'" stroke="#265386">
        <path v-for="i in 4" :key="i" :transform="'rotate('+i*90+')'" d="M0 0L67.7-8.9A68.3 68.3 0 0 1 67.7 8.9Z"/>
        <circle r="19.5" fill="#1e4675"/>
        <text y="5" font-weight="600" text-anchor="middle" stroke="none" fill="white">+Z</text>
        <g v-if="rpm" :transform="rpm>0?'scale(1 -1)':undefined" stroke="none" fill="#1059bc">
          <path d="M-101-16A102 102 0 0 1-27-99M101 16A102 102 0 0 1 27 99" stroke="#1059bc" fill="none" :stroke-width="lit('motion')?5:3"/>
          <path d="M-18-101L-36-104L-33-91Z M18 101L36 104L33 91Z"/>
        </g>
      </g>
      <g v-for="(key,i) in ['inner','outer']" :key="key" v-bind="hit(key)" :transform="'translate('+(i?102.48:73.2)+' 0)'">
        <circle r="14" fill="transparent"/>
        <circle :r="lit(key)?8:5.5" :fill="i?'#087967':'#bf5016'" stroke="#fff" stroke-width="1.5"/>
        <text text-anchor="middle" y="-15" fill="#243e5e">{{ i?'P1':'P0' }}</text>
      </g>
    </g>
    <g v-else-if="figure === 'channel'">
      <g v-bind="hit('length')">
        <path d="M72 132H464V220H72Z" fill="#edf7fd" stroke="#4d7196" stroke-width="2"/>
        <path d="M72 132L136 92H528L464 132Z" :fill="lit('length')?'#bad9f9':'#d8e8f4'" stroke="#4d7196" stroke-width="2"/>
        <path d="M136 180H528" fill="none" stroke="#7d9dba" stroke-dasharray="5 4"/>
        <text x="300" y="117" fill="#284f76" font-size="14" text-anchor="middle">{{tr('4 stationary walls','四面静止壁面')}}</text>
      </g>
      <g v-bind="hit('inlet')">
        <path d="M72 132L136 92V180L72 220Z" :fill="lit('inlet')?'#65c5b5':'#b6e9de'" fill-opacity=".85" stroke="#08796b" stroke-width="2"/>
        <path v-for="y in [146,170]" :key="y" :transform="'translate(14 '+y+')'" d="M0-2H73V-8L87 0L73 8V2H0Z" fill="#08796b"/>
      </g>
      <g v-bind="hit('outlet')">
        <path d="M464 132L528 92V180L464 220Z" :fill="lit('outlet')?'#6aaceb':'#b1d7f6'" fill-opacity=".85" stroke="#225e9f" stroke-width="2"/>
        <path v-for="y in [146,170]" :key="y" :transform="'translate(496 '+y+')'" d="M0-2H76V-8L90 0L76 8V2H0Z" fill="#225e9f"/>
      </g>
      <g v-bind="hit('width')">
        <path d="M72 220L136 180" :stroke="lit('width')?'#145eb6':'#3a7d95'" :stroke-width="lit('width')?4:2"/>
        <path d="M72 220L136 180" stroke-width="16" stroke="transparent"/>
      </g>
      <g v-bind="hit('height')">
        <path d="M363 132H383M373 132V220M363 220H383" :stroke="lit('height')?'#145eb6':'#5d84ac'" stroke-width="1.7"/>
        <path d="M373 132L369 141H377ZM373 220L369 211H377Z" fill="#5d84ac"/>
        <rect x="355" y="132" width="36" height="88" fill="transparent"/>
      </g>
      <g v-bind="hit('inlet')">
        <rect x="168" y="138" width="164" height="76" fill="transparent"/>
        <path d="M174 173H306V166L326 175L306 184V177H174Z" fill="#08796b"/>
        <text x="249" y="161" text-anchor="middle" fill="#114d60">{{channelSpeed}}</text>
        <text x="249" y="203" text-anchor="middle" fill="#08796b">+X</text>
      </g>
      <g v-bind="hit('check')">
        <rect x="398" y="149" width="53" height="44" rx="5" :fill="lit('check')?'#f7d4a4':'#fff6e9'" stroke="#bd6b25" stroke-dasharray="5 4"/>
        <text x="425" y="177" text-anchor="middle" fill="#935021">Δp</text>
      </g>
    </g>
    <g v-else-if="figure === 'backward_step'">
      <g v-bind="hit('duct')">
        <path d="M48 97H552V222H209V163H48Z" :fill="lit('duct')?'#d3e9fd':'#ecf6fb'"/>
        <path d="M113 97V163M209 97V163H552M390 97V222" stroke="#8cb4d1" stroke-width="1.5" stroke-dasharray="5 4" fill="none"/>
        <path d="M48 97H113M48 163H113" stroke="#8297ab" stroke-width="3" stroke-dasharray="7 4"/>
        <path d="M113 97H552" :stroke="lit('duct')?'#125eb2':'#47617c'" stroke-width="4"/>
      </g>
      <g v-bind="hit('bottom')">
        <path d="M113 163H209V222H552" :stroke="lit('bottom')?'#125eb2':'#47617c'" stroke-width="5" fill="none"/>
        <path d="M113 163H209V222H552" fill="none" stroke-width="18" stroke="transparent"/>
      </g>
      <g v-bind="hit('height')">
        <path d="M152 164H208V221H152Z" :fill="lit('height')?'#d4e8ff':'#f2f6fa'"/>
        <path d="M167 164H194M167 221H194M180 165V220" fill="none" stroke="#33649a" stroke-width="1.5"/>
        <path d="M180 164L175 174H185Z M180 221L175 211H185Z" fill="#33649a"/>
        <text x="159" y="198" fill="#24527d" text-anchor="middle">h</text>
      </g>
      <g v-bind="hit('check')">
        <rect x="222" y="181" width="152" height="30" rx="6" :fill="lit('check')?'#fed4a9':'#fff3df'" stroke="#bf6a22" stroke-dasharray="4 3"/>
        <text x="298" y="202" text-anchor="middle" fill="#9c4914">Uₓ &lt; 0 ?</text>
      </g>
    </g>
    <g v-else-if="figure === 'car_aero'">
      <path d="M48 225V99H552V225" stroke="#a4b9cb" stroke-dasharray="6 5" fill="#f5faff"/>
      <path d="M48 226H552" stroke="#617891" stroke-width="3"/>
      <g v-bind="hit('body')">
        <path d="M145 164H173V154H234V123H353V164H397V201H145Z" :fill="lit('body')?'#478ad6':'#799fbe'" stroke="#34597c" stroke-width="2"/>
        <path d="M241 130H346V157H241Z" fill="#e4f2fc"/>
        <path d="M145 176H397" stroke="#c0ddf2"/>
      </g>
      <g v-bind="hit('area')">
        <path d="M265 166H326V199H265Z" :fill="lit('area')?'#195db2':'#436a92'"/>
        <text x="295" y="187" text-anchor="middle" fill="white">A<tspan font-size="12" dy="3">{{ tr('ref', '参考') }}</tspan></text>
      </g>
      <g v-bind="hit('wheels')">
        <g v-for="x in [195,347]" :key="x" :transform="'translate('+x+' 206)'">
          <circle r="19" :fill="lit('wheels')?'#125eb2':'#2e4866'"/>
          <circle r="11" fill="#cdddeb"/><circle r="5" fill="#677f9a"/>
        </g>
      </g>
      <g v-bind="hit('wake')">
        <path d="M456 117 486 106V203L456 214Z" :fill="lit('wake')?'#ffdcb6':'#fff1d8'" stroke="#b95f19" stroke-width="2" stroke-dasharray="5 3"/>
        <text x="471" y="165" fill="#a34712" font-size="20" text-anchor="middle">?</text>
      </g>
    </g>
    <g v-else>
      <g v-bind="hit('ambient')">
        <rect x="27" y="17" width="274" height="275" rx="7" stroke="#89a6bf" stroke-dasharray="5 5" :fill="lit('ambient')?'#d3eaff':'#f4f9fc'"/>
        <rect x="302" y="73" width="31" height="45" fill="transparent"/>
        <rect x="313" y="78" width="8" height="25" rx="4" fill="#fff" stroke="#4e779c" stroke-width="1.5"/>
        <path d="M317 91V104" stroke="#c86226" stroke-width="3"/>
        <circle cx="317" cy="106" r="5.5" fill="#c86226" stroke="#fff"/>
      </g>
      <g v-bind="hit('cartons')">
        <g v-for="n in 4" :key="n" :transform="'translate('+(n%2?66:188)+' '+(n>2?181:47)+')'">
          <path d="M0 0H92V92H0Z" :fill="lit('cartons')?'#ffc684':'#eac498'" stroke="#936341" stroke-width="1.5"/>
          <path d="M0 0 12-9H104L92 0Z" fill="#fde4bd" stroke="#936341"/>
          <path d="M92 0 104-9V83L92 92Z" fill="#b78050" stroke="#936341"/>
          <path d="M41 1H51V91H41Z" fill="#ffedcf"/>
        </g>
      </g>
      <g v-bind="hit('gap')">
        <rect x="155" y="141" width="35" height="38" fill="transparent"/>
        <path d="M158 142V172M188 142V172M158 157H188" :stroke-width="lit('gap')?3:1.5" stroke="#2363a8"/>
        <path d="M158 157L165 153V161Z M188 157L181 153V161Z" fill="#2363a8"/>
      </g>
      <g v-bind="hit('probes')">
        <path d="M175 65V255" stroke="#178276" stroke-dasharray="4 4"/>
        <g v-for="(p,i) in probes.length?inGap:[null,null]" :key="p?.id||i"
          :transform="'translate('+(p?175+90*p.values.x_m:175)+' '+(p?227-(p.values.z_m-.6858)*134/1.524:[93,227][i])+')'">
          <circle r="14" fill="transparent"/>
          <circle :r="lit('probes')?8:5.5" :fill="p?'#087b70':'#fff'" :stroke="p?'#fff':'#087b70'" stroke-width="1.5"/>
        </g>
      </g>
      <g v-bind="hit('hrr')">
        <rect x="44" y="26" width="251" height="254" stroke="#c16019" :stroke-width="lit('hrr')?3:1.4" stroke-dasharray="6 4" fill="none"/>
        <rect x="44" y="26" width="251" height="254" stroke-width="12" stroke="transparent" fill="none"/>
      </g>
    </g>
    <g v-if="!stacked&&figure!=='channel'">
      <g v-for="key in ['inlet','outlet']" :key="key" v-bind="hit(key)"
        :transform="key==='inlet'?'translate(48 0)':'translate(552 0)'"
        :fill="key==='inlet'?'#077766':'#1e61b1'">
        <rect x="-7" y="96" width="14" :height="key==='inlet'&&figure==='backward_step'?68:128" :opacity="lit(key)?0.65:0.23"/>
        <path v-for="y in (key==='inlet'&&figure==='backward_step'?[116,145]:[118,158,198])" :key="y"
          :transform="'translate(0 '+y+')'" d="M-28-2H16V-8L30 0L16 8V2H-28Z"/>
      </g>
    </g>
    <g v-for="(mark,key) in marks" :key="key" v-bind="hit(key)" role="button" tabindex="0"
      :aria-label="mark.label+' · '+mark.detail" :aria-pressed="active(key)" class="label"
      @keydown.enter.prevent="select(key)" @keydown.space.prevent="select(key)">
      <path :d="mark.line" :stroke="lit(key)?'#135ec4':'#88a5bf'" :stroke-width="lit(key)?2:1.2" fill="none" pointer-events="none"/>
      <g :transform="'translate('+mark.x+' '+mark.y+')'">
        <rect :width="width" height="54" rx="6" :fill="active(key)?'#225bb0':lit(key)?'#ebf4ff':'#f7fafc'"
          :stroke="lit(key)?'#185aaa':'#c6d6e6'"/>
        <text :x="width/2" y="21" text-anchor="middle" :fill="active(key)?'white':'#203957'" font-weight="600">{{ mark.label }}</text>
        <text :x="width/2" y="42" text-anchor="middle" :fill="active(key)?'#edf6ff':'#486480'">{{ mark.detail }}</text>
      </g>
    </g>
    <text x="300" y="332" font-size="14" fill="#506681" text-anchor="middle">
      {{ figure==='fire' ? tr('Historical inputs · planning only', '历史输入 · 仅规划') : tr('Schematic · not to scale', '示意图 · 非等比例') }}
    </text>
  </svg>
</template>
<style scoped>
svg{display:block;width:100%;max-height:430px}
.label:focus-visible{outline:none}
.label:focus-visible rect{stroke:#0a4dc5;stroke-width:3.5}
</style>

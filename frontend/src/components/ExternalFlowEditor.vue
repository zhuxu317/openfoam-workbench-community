<script setup>
import { computed, inject, ref, watch } from 'vue'
import { flowKey } from '../lib/externalFlow'
import { setupText as tr } from '../utils/guidedSetup'
import { directionFor, faces, millimetres, opposite, sizes, unit } from '../lib/flowDomain'
const flow = inject(flowKey)
const review = ref(false)
const gaps = computed(() => [['upstream',tr('Upstream','上游')],['downstream',tr('Downstream','下游')],['clearance',tr('Sides','四周')]])
const normals = computed(() => flow.body?.faces?.filter(f => f.surface_type === 'plane' && unit(f.normal)) || [])
const vec = v => v?.map(n => Number(n.toPrecision(5))).join(' ')
function summary(d) {
  return d ? [d.body_id === flow.body?.body_id ? flow.body.display_name : d.body_id,
    d.speed+' m/s', '(' + vec(unit(d.direction)) + ')', d.inlet_face + ' → ' + opposite(d.inlet_face),
    gaps.value.map(([key]) => millimetres(d[key])).join(' / ') + ' mm'].join(' · ') : tr('No saved domain','尚无已保存外域')
}
function setComponent(i, e) {
  const values = [...flow.draft.direction]
  values[i] = e.target.value === '' ? null : Number(e.target.value)
  flow.update({direction:values})
}
function reverse() {
  const face = opposite(flow.draft.inlet_face)
  flow.update({direction:flow.draft.direction.map(x => -x)})
  flow.update({inlet_face:face})
}
watch(() => JSON.stringify([flow.draft,flow.saved?.revision]), () => { review.value = false })
</script>
<template>
  <div class="flow-form" data-testid="flow-editor">
    <strong>{{ tr('External flow','外部流场') }} <small v-if="flow.dirty">● {{ tr('Draft','草稿') }}</small></strong>
    <button v-if="flow.saved && !flow.dirty" :disabled="flow.busy" @click="flow.loadProposal">{{ tr('Preview Codex suggestion','预览 Codex 建议') }}</button>
    <p v-if="flow.proposal">{{ flow.proposal.summary }}</p>
    <p v-if="flow.error" role="alert">{{ flow.error }}</p>
    <p v-if="flow.notice" role="status">{{ flow.notice }}</p>
    <fieldset v-if="flow.draft && flow.body" :disabled="flow.busy || flow.conflict">
      <select :value="flow.body.body_id" :aria-label="tr('Obstacle','障碍物')" @change="flow.update({body_id:$event.target.value})">
        <option v-for="body in flow.bodies" :key="body.body_id" :value="body.body_id">{{ body.display_name }} · {{ sizes(body.bbox_min,body.bbox_max) }} {{ 'mm' }}</option>
      </select>
      <p v-if="!flow.baseline">{{ flow.historical ? tr('Based on previous mesh settings. Review before use.','沿用历史演示网格参数，使用前请核对。') : tr('Suggested clearances. Confirm for this case.','建议净距，请按当前工况确认。') }}</p>
      <label>{{ tr('Flow direction','来流方向') }}
        <select :value="unit(flow.draft.direction) ? vec(unit(flow.draft.direction)) : ''"
          @change="flow.update({direction:$event.target.value.split(' ').map(Number)})">
          <option value="" disabled>{{ tr('Custom vector','自定义向量') }}</option>
          <option v-for="axis in faces" :key="axis" :value="vec(directionFor(axis))">{{ axis }}</option>
          <option v-for="f in normals" :key="f.id" :value="vec(unit(f.normal))">{{ f.label }} · {{ vec(unit(f.normal)) }}</option>
          <option v-if="unit(flow.draft.direction)?.filter(x=>x).length > 1" :value="vec(unit(flow.draft.direction))">{{ tr('Custom','自定义') }}</option>
        </select>
      </label>
      <div class="triple">
        <label v-for="(axis,i) in ['X','Y','Z']" :key="axis">{{ axis }}<input type="number" step="any" :value="flow.draft.direction[i]" @input="setComponent(i,$event)"></label>
      </div>
      <button type="button" @click="reverse">⇄ {{ tr('Reverse flow','反向') }}</button>
      <label>{{ tr('Speed','风速') }} (m/s)<input type="number" min="0" step="any" :value="flow.draft.speed" @input="flow.update({speed:$event.target.valueAsNumber || null})"></label>
      <div class="triple">
        <label v-for="[key,label] in gaps" :key="key">{{ label }} <small>{{ 'mm' }}</small>
          <input type="number" min="0" step="any" :value="millimetres(flow.draft[key])" @input="flow.update({[key]:$event.target.valueAsNumber/1000 || 0})">
        </label>
      </div>
      <label>{{ tr('Inlet face','入口面') }}
        <select :value="flow.draft.inlet_face" @change="flow.update({inlet_face:$event.target.value})">
          <option v-for="face in faces" :key="face" :disabled="!unit(flow.draft.direction) || unit(flow.draft.direction)['XYZ'.indexOf(face[1])]*(face[0]==='-'?1:-1)<=1e-9">{{ face }}</option>
        </select>
      </label>
      <p v-if="!flow.valid" role="alert">{{ tr('Check the inward vector, positive speed and clearances.', '请检查流入方向、正风速和正净距。') }}</p>
      <div v-if="flow.box" class="dimensions">
        <b>{{ sizes(flow.box.domain_min,flow.box.domain_max) }} {{ 'mm' }}</b>
        <div v-for="(axis,i) in ['X','Y','Z']" :key="axis">{{ axis }}　{{ millimetres(flow.box.domain_min[i]) }} … {{ millimetres(flow.box.domain_max[i]) }} {{ 'mm' }}</div>
        <p>{{ 'inlet ' + flow.draft.inlet_face + ' → outlet ' + opposite(flow.draft.inlet_face) + ' · p = 0 m²/s²' }}</p>
        <p>{{ 'farfield · slip × 4　' + flow.body.display_name + ' · noSlip' }}</p>
        <p v-if="unit(flow.draft.direction).filter(x=>Math.abs(x)>1e-8).length > 1">{{ tr('Oblique flow. Review side conditions before meshing.', '斜向来流，划网格前请复核侧面条件。') }}</p>
      </div>
      <template v-if="review">
        <p>{{ tr('Saved','已保存') }} · {{ summary(flow.baseline) }}</p>
        <p>{{ tr('Proposed','拟保存') }} · {{ summary(flow.draft) }}</p>
        <p>{{ flow.path + '/.prepfoam/simulation-plan.json' }}</p>
        <p>{{ tr('Plan only. No native writes, meshing or solve.', '仅保存计划，不写原生输入、不划网格、不求解。') }}</p>
      </template>
      <div class="actions">
        <button v-if="review" @click="review=false">{{ tr('Cancel','取消') }}</button>
        <button v-if="review" class="primary" :disabled="!flow.valid" @click="flow.save">{{ tr('Confirm plan','确认保存计划') }}</button>
        <button v-else class="primary" :disabled="!flow.valid" @click="review=true">{{ tr('Review plan','核对计划') }}</button>
      </div>
    </fieldset>
    <button v-if="flow.dirty || flow.conflict" :disabled="flow.busy" @click="flow.discard">{{ tr('Discard and reload','放弃草稿并重新加载') }}</button>
  </div>
</template>
<style scoped>
.flow-form{font-size:12px;color:#243750;overflow-wrap:anywhere;line-height:1.55}
strong{font-size:14px}
small,p{color:#536983}
fieldset{display:grid;grid-template-columns:minmax(0,1fr);min-width:0;gap:9px;margin:9px 0}
input,select,button{background:white;border:1px solid #c9d5e5;border-radius:5px;padding:5px;max-width:100%;min-width:0}
input,select{width:100%;display:block}
.triple{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:5px}
.dimensions{padding:9px;background:#f3f7fc;font-variant-numeric:tabular-nums}
p[role=alert]{color:#a34824}
.actions{position:sticky;bottom:0;padding:4px 0;display:flex;gap:6px;background:white}
.primary{color:white;background:#225dc6;flex:1}
button:disabled{opacity:.55}
</style>

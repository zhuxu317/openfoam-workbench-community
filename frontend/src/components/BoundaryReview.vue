<script setup>
import { computed } from 'vue'
import { setupText as tr } from '../utils/guidedSetup'
const props = defineProps({ review: Object, row: Object, stale: Boolean, issuesOnly: Boolean })
const problems = computed(() => props.row?.issues?.filter(code => !['confirm_solid_walls', 'missing_fields'].includes(code)) || [])
</script>

<template>
  <div v-if="!issuesOnly || row?.issues?.length || row?.missing_fields?.length || stale" :class="issuesOnly ? 'mt-1 rounded bg-amber-50 p-2 text-xs' : 'space-y-1 rounded border border-slate-200 bg-slate-50 p-2 text-[11px] text-slate-700'" data-testid="native-boundary-review">
    <template v-if="review.planned">
      <strong>{{ tr('Planned · not written', '计划 · 未写入') }}</strong>
      <template v-if="row">
        <p>{{ row.id }} · {{ row.mesh_patch_type || tr('Mapping unverified','映射待核对') }}</p>
        <p v-if="row.sample_region">{{ tr('Thermal contact','热耦合') }} ↔ {{ row.sample_region }}/{{ row.sample_patch }}</p>
        <p v-if="row.target">{{ tr('Configured target','配置目标') }} · {{ row.target }}</p>
        <p v-for="(entry,key) in row.parameters" :key="key">{{ key }} · {{ Array.isArray(entry.value) ? '(' + entry.value.join(' ') + ')' : entry.value }} {{ entry.unit }}</p>
        <code>{{ row.provenance }}</code>
      </template>
      <template v-else>
        <p>{{ review.patches.length }} {{ tr('planned boundaries','个计划边界') }}</p>
        <p v-if="review.blocks.length">{{ review.blocks.length }} {{ tr('blocks','块') }} · {{ review.estimated_cells }} {{ tr('estimated cells','预计单元') }}</p>
      </template>
      <p>{{ tr('Saved settings only. Verify patch mapping after meshing.', '仅显示已保存的设置，网格生成后再核对边界映射。') }}</p>
    </template>
    <template v-else-if="row">
      <details v-if="!issuesOnly">
        <summary class="cursor-pointer" :title="row.id">
          {{ row.generated ? tr('Mesh patch', '网格边界') : tr('Declared · unverified', '已声明 · 未核实') }}
          · {{ row.generated ? row.mesh_face_count : row.source_face_count }} {{ row.generated ? tr('mesh faces', '网格面') : tr('block faces', '块面') }}
        </summary>
        <p v-if="row.source_face_count">{{ row.source_face_count }} {{ tr('block faces', '块面') }} · {{ row.declared_type }}</p>
        <p v-if="row.generated">{{ row.mesh_face_count }} {{ tr('mesh faces', '网格面') }} · {{ row.mesh_patch_type }}</p>
        <code class="block break-all">{{ row.provenance }}</code>
      </details>
      <template v-if="review.historical_root && !issuesOnly">
        <p>{{ tr('Historical gas region · read only','历史气相区 · 只读') }}</p>
        <p v-for="(field,name) in row.fields" :key="name">{{ name }} · {{ field.type }}</p>
      </template>
      <p v-if="row.issues.includes('confirm_solid_walls')" class="text-amber-800">{{ tr('Confirm the thermal condition on the aluminium side walls.', '请核对铝侧壁面的热边界条件。') }}</p>
      <p v-if="row.missing_fields.length" class="text-amber-800">{{ tr('Missing or unresolved fields', '缺失或未能识别的场') }} · {{ row.missing_fields.join(', ') }}</p>
      <p v-if="problems.length" class="text-amber-800">{{ tr('Review the declaration, pairing and saved fields.', '请复核边界声明、配对与已保存的场。') }} {{ problems.join(', ') }}</p>
    </template>
    <template v-else>
      <strong>{{ tr('Boundary review', '边界核对') }}</strong>
      <p>{{ review.external_faces }} {{ tr('external block faces', '外部块面') }} · {{ review.interface_faces }} {{ tr('cross-region faces', '跨区块面') }}</p>
      <p>{{ review.patches.filter(p => p.declared_type).length }} {{ tr('declared', '已声明') }} · {{ review.patches.filter(p => p.generated).length }} {{ tr('generated', '已生成') }}</p>
      <p v-if="review.issues.length" class="text-amber-800">{{ tr('Check block ownership, missing and duplicate faces.', '请复核分区归属和缺失、重复的块面。') }} {{ review.missing_faces }} / {{ review.duplicate_faces }} · {{ review.issues.join(', ') }}</p>
      <p>{{ tr('Select a name in the tree to inspect its native fields.', '从左树选择边界，核对原生场。') }}</p>
    </template>
    <p v-if="stale" class="text-amber-800">{{ tr('Saved mesh evidence is stale. Recheck the current inputs.', '已保存网格证据已过期，请复核现有输入。') }}</p>
  </div>
</template>

<script setup>
import SettingsPage from './SettingsPage.vue'
import { uiText } from '../i18n/index.js'
import SectionHelp from './SectionHelp.vue'
import {computed,onMounted,ref} from 'vue'
import {GEOMETRY_BOUNDARY_ROLES,geometryBoundaryPreview} from '../utils/geometryBoundarySets.js'
const props=defineProps({scope:Object,configuration:Object,blocked:String,error:String})
const emit=defineEmits(['apply','close'])
const dialog=ref(null),role=ref('wall'),replace=ref(false)
const preview=computed(()=>{try{return {data:geometryBoundaryPreview(props.configuration,props.scope,role.value,replace.value)}}catch(error){return {error:error.message}}})
const reason=computed(()=>props.blocked || preview.value.error || '')
onMounted(()=>dialog.value.show())
</script>
<template>
  <SettingsPage panel-role="dialog" ref="dialog" class="surface-boundary-dialog" aria-label="Surface boundary roles" @close="emit('close')">
    <header><div class="flex items-center gap-1"><h2>Surface boundary roles</h2><SectionHelp :label="uiText('geometry.role')" :summary="uiText('project.helpGeometryGroups')" :details="[uiText('project.helpGeometryGroupsDetail')]" /></div><button autofocus type="button" aria-label="Close surface boundary roles" @click="emit('close')">×</button></header>
    <div class="surface-boundary-content">
      <p class="scope-name">{{ scope.name }}</p>
      <p class="scope-count">{{ scope.faces.length }} faces · {{ new Set(scope.faces.map(face=>face.bodyId)).size }} bodies · {{ scope.revision }}</p>
      <label class="role-control">Boundary role<select v-model="role" aria-label="Boundary role" :disabled="!!reason"><option v-for="option in GEOMETRY_BOUNDARY_ROLES" :key="option.value" :value="option.value">{{ option.label }}</option></select></label>
      <label class="replace-control"><input v-model="replace" type="checkbox" :disabled="!!reason" aria-label="Replace existing surface assignments" />Replace existing assignments</label>
      <p v-if="preview.data" role="status" data-testid="surface-boundary-counts">{{ preview.data.changed.length }} faces will change · {{ preview.data.kept.length }} kept</p>
      <p v-if="reason || error" role="alert" class="surface-boundary-error">{{ reason || error }}</p>
      <p v-if="preview.data?.staleSets" class="surface-boundary-note">{{ preview.data.staleSets }} sets from earlier geometry revisions remain for review.</p>
      <details v-if="preview.data"><summary>Affected faces</summary><ul><li v-for="face in preview.data.rows" :key="face.id"><span>{{ face.bodyName }} / {{ face.name }}</span><small>{{ face.previous || 'Unassigned' }} → {{ face.change ? role : 'kept' }}</small></li></ul></details>
    </div>
    <footer><button type="button" @click="emit('close')">Cancel</button><button type="button" data-testid="stage-surface-boundaries" :disabled="!!reason || !preview.data?.changed.length" @click="emit('apply',{role,replace})">Apply to draft</button></footer>
  </SettingsPage>
</template>
<style scoped>
.surface-boundary-dialog { width:min(560px,calc(100vw - 32px)); max-height:calc(100vh - 32px); padding:0; border:1px solid #cbd5e1; border-radius:7px; color:#0f172a; background:white; }
.surface-boundary-dialog::backdrop { background:#0f172a55; }
header,footer { display:flex; justify-content:space-between; align-items:center; gap:12px; padding:12px 16px; background:#f8fafc; }
header { border-bottom:1px solid #e2e8f0; } h2 { margin:0; font-size:15px; font-weight:600; }
header button { font-size:22px; padding:0 6px; } .surface-boundary-content { padding:16px; font-size:13px; }
.scope-name { font-weight:600; overflow-wrap:anywhere; }.scope-count { color:#64748b; margin:4px 0 18px; font-size:12px; }
.role-control { display:flex; align-items:center; justify-content:space-between; gap:12px; font-weight:600; }
select { padding:6px 8px; min-width:140px; border:1px solid #cbd5e1; border-radius:3px; background:white; font-weight:400; }
.replace-control { display:flex; align-items:center; gap:8px; margin:16px 0 12px; } input { accent-color:#2563eb; }
.surface-boundary-note { color:#64748b; font-size:12px; margin:12px 0; }.surface-boundary-error { color:#b91c1c; margin:12px 0; }
details { margin-top:16px; } summary { font-weight:600; } ul { max-height:180px; overflow:auto; padding:0; margin:8px 0 0; list-style:none; }
li { display:flex; flex-wrap:wrap; justify-content:space-between; gap:4px 12px; padding:6px 0; border-bottom:1px solid #e2e8f0; } li span { overflow-wrap:anywhere; } small { color:#64748b; font-size:11px; }
footer { justify-content:flex-end; border-top:1px solid #e2e8f0; } footer button { padding:6px 12px; border:1px solid #cbd5e1; border-radius:4px; font-size:12px; } footer button:last-child { background:#2563eb; color:white; border-color:#2563eb; } button:disabled,select:disabled { opacity:.45; }
</style>

<script setup>
import { computed, ref, watch } from 'vue'
import { FolderPlus, LockKeyhole, Pencil, X } from '@lucide/vue'
import { setupText as tr } from '../utils/guidedSetup'
import { formatCount } from '../i18n'
import { useSurfaces } from '../lib/surfaceSelection'
import PropertyGroup from './PropertyGroup.vue'
import WorkspaceIcon from './WorkspaceIcon.vue'
import BoundaryReview from './BoundaryReview.vue'

defineProps({ review:Object })
const s = useSurfaces()
const name = ref('')
watch(() => s.documentRevision, () => { name.value = '' })
const rows = computed(() => s.chosen.map(id => s.inventory.index.get(id)).filter(Boolean))
const total = computed(() => s.mapped && rows.value.length === s.chosen.length &&
  rows.value.every(row => Number.isSafeInteger(row.mesh_face_count))
  ? rows.value.reduce((count, row) => count + row.mesh_face_count, 0) : null)
const canGroup = computed(() => s.documentRevision && !s.busy && !s.edit && !s.request && name.value.trim())
function primary(row) {
  return row.fields?.U ? 'U' : row.fields?.T ? 'T' : Object.keys(row.fields || {})[0]
}
function newGroup() {
  if (canGroup.value) s.start(null, s.chosen, name.value.trim())
}
</script>

<template>
  <section data-workflow-selection data-surface-inspector class="surface-settings">
    <div class="summary">
      <strong>{{ tr('Selected','已选') }} {{ rows.length }}</strong>
      <output v-if="total !== null" data-face-total><LockKeyhole :size="13" aria-hidden="true"/> {{ formatCount(total) }} {{ tr('faces','面') }}</output>
    </div>
    <PropertyGroup :title="tr('Selection','选择范围')">
      <div v-for="row in rows" :key="row.id" class="member">
        <div class="identity">
          <WorkspaceIcon :name="row.region"/>
          <button type="button" class="min-w-0 break-all text-left hover:underline" @click="s.select([row.id])">{{ row.id }}</button>
          <button v-if="rows.length>1" type="button" class="remove" :aria-label="tr('Deselect ','取消选择 ')+row.id"
            @click="s.select(s.chosen.filter(id=>id!==row.id))"><X :size="14"/></button>
        </div>
        <div v-if="total !== null" class="datum">{{ tr('Faces','面数') }}<output>{{ formatCount(row.mesh_face_count) }}</output></div>
        <p v-if="s.inventory.peers.has(row.id)" class="break-all">↔ {{ s.inventory.peers.get(row.id) }}</p>
      </div>
    </PropertyGroup>
    <form v-if="s.documentRevision" @submit.prevent="newGroup">
      <label><Pencil :size="13" aria-hidden="true"/><input v-model="name" maxlength="80" :placeholder="tr('Group name','分组名称')" :aria-label="tr('Group name','分组名称')" /></label>
      <button type="submit" :disabled="!canGroup"><FolderPlus :size="14" aria-hidden="true"/>{{ tr('New group','新建分组') }}</button>
    </form>
    <PropertyGroup :title="tr('Boundary conditions','边界条件')">
      <div v-for="row in rows" :key="row.id" class="member">
        <div class="identity"><WorkspaceIcon :name="row.region"/>{{ row.id }}</div>
        <div v-if="primary(row)" class="datum">
          <span>{{ primary(row) === 'U' ? tr('Velocity U','速度 U') : primary(row) === 'T' ? tr('Temperature T','温度 T') : primary(row) }}</span>
          <output>{{ row.fields[primary(row)]?.type || tr('Unknown','未识别') }}</output>
        </div>
        <BoundaryReview :review="review" :row="row" issues-only />
        <details v-if="Object.keys(row.fields || {}).length > 1">
          <summary>{{ tr('Other fields','其他场') }} ({{ Object.keys(row.fields).length - 1 }})</summary>
          <template v-for="(field, key) in row.fields" :key="key">
            <div v-if="key !== primary(row)" class="datum">
              <span>{{ key }}</span><output>{{ field?.type || tr('Unknown','未识别') }}</output>
            </div>
          </template>
        </details>
      </div>
    </PropertyGroup>
  </section>
</template>

<style scoped>
.surface-settings { display:grid; gap:9px; font-size:12px; color:#243751; container-type:inline-size }
.summary,.identity,.datum,form,form button,output,label { display:flex; align-items:center; gap:6px }
summary { margin:4px 0 0 20px; color:#52617a; cursor:pointer }
.summary,.datum { justify-content:space-between }
.member { padding:5px 2px; border-bottom:1px solid #dce4ef; overflow-wrap:anywhere }
.identity { min-height:26px; font-weight:500 }
.identity :deep(svg) { flex:none; color:#1c65be }
.remove { margin-left:auto; display:grid; place-items:center; min-width:25px; height:25px }
.remove:hover { background:#eaf3ff }
.datum { margin:2px 0 2px 20px; color:#52617a }
.datum > span { flex:none }
.datum output { max-width:64%; flex:1 1 50%; min-width:0; justify-content:flex-end; text-align:right }
form { flex-wrap:wrap }
form label { flex:1 1 100px; position:relative; min-width:0 }
form label svg { position:absolute; left:7px; color:#52617a }
form label input { width:100%; min-width:0; height:30px; padding:4px 4px 4px 26px; border:1px solid #aebed4; border-radius:4px }
form button { padding:5px 7px; border-radius:4px; background:#1464d4; color:white; min-height:30px; font-weight:500 }
form button:disabled { background:#dce6f5; color:#52617a }
</style>

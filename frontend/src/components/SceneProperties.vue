<script setup>
import SectionHelp from './SectionHelp.vue'
import { uiText } from '../i18n/index.js'
import {computed,ref,watch} from 'vue'
import PropertyRow from './PropertyRow.vue'
import PropertyGroup from './PropertyGroup.vue'
import PropertyTabs from './PropertyTabs.vue'
import PropertyNotice from './PropertyNotice.vue'
import {sceneId,sceneNode} from '../lib/sceneLibrary.js'
const props=defineProps({library:Object,selected:String,displayStatus:Object})
const emit=defineEmits(['action','select'])
const scene=computed(()=>props.library.state.items.find(row=>row.id===sceneId(props.selected)))
const tab=ref('display')
const tabs=[{id:'display',label:'Display'},{id:'view',label:'View'},{id:'source',label:'Source'}]
watch(()=>props.selected,()=>{tab.value='display'})
const act=action=>emit('action',{action,id:scene.value?.id})
const settings=computed(()=>scene.value?.view?.settings)
const locations=computed(()=>props.library.locations.value || [])
function mode(value){scene.value.view.mode=value;scene.value.view.settings={}}
</script>
<template>
<section data-testid="scene-properties" data-local-plan class="scene-properties">
  <div class="scene-actions"><strong>{{ uiText('project.navigation_scenes') }}</strong><SectionHelp :label="uiText('project.navigation_scenes')" :summary="uiText('project.helpScenes')" :details="[uiText('project.helpScenesDetail')]" /></div>
  <p v-if="library.state.busy" role="status">Loading or saving scenes…</p>
  <p v-if="library.state.error" role="alert" class="scene-error">{{library.state.error}}</p>
  <template v-if="!scene">
    <div class="scene-actions"><button type="button" :disabled="library.state.busy || !library.state.plan" @click="emit('action',{action:'create',mode:'current'})">From current view</button><button v-for="mode in ['geometry','mesh','results']" :key="mode" type="button" :disabled="library.state.busy || !library.state.plan" @click="emit('action',{action:'create',mode})">{{ {geometry:'Geometry',mesh:'Mesh',results:'Scalar field'}[mode] }}</button></div>
    <button v-for="row in library.state.items" :key="row.id" type="button" class="scene-entry" @click="emit('select',sceneNode(row.id))">{{row.name}}</button>
    <p v-if="!library.state.items.length">No scenes yet.</p>
  </template>
  <template v-else>
    <PropertyRow :label="uiText('common.name')" v-model="scene.name" editor="text" input-label="Scene name"/>
    <PropertyNotice v-if="displayStatus?.id===scene.id">{{displayStatus.message}}</PropertyNotice>
    <PropertyNotice v-if="!scene.view">This scene contains instructions only. Capture a view to make it reopenable.</PropertyNotice>
    <PropertyTabs v-model="tab" :items="tabs" id="scene" panel-id="scene-settings-panel" :label="uiText('results.sceneSettings')"/>
    <div id="scene-settings-panel" role="tabpanel" :aria-labelledby="`scene-tab-${tab}`">
      <template v-if="tab==='display' && scene.view">
        <PropertyRow :label="uiText('common.type')" :model-value="scene.view.mode" editor="select" :options="[{value:'geometry',label:'Geometry'},{value:'mesh',label:'Mesh'},{value:'results',label:'Scalar field'}]" @update:model-value="mode"/>
        <template v-if="scene.view.mode==='results'">
          <PropertyRow :label="uiText('results.field')" v-model="settings.field" editor="text"/>
          <PropertyRow :label="uiText('results.region')" v-model="settings.region" editor="text" placeholder="region0"/>
          <PropertyRow :label="uiText('results.timeDirectory')" v-model="settings.snapshot" editor="text" hint="An exact saved snapshot is required; a missing time will not select another result."/>
          <PropertyRow :label="uiText('results.colorMap')" v-model="settings.colormap" editor="select" :options="['BlackBody','Inferno','CoolWarm','Viridis']"/>
          <PropertyRow :label="uiText('geometry.component')" v-model="settings.component" editor="select" :options="[{value:-1,label:'Magnitude / scalar'},{value:0,label:'X'},{value:1,label:'Y'},{value:2,label:'Z'}]"/>
        </template>
        <PropertyRow :label="uiText('results.referenceLocation')" v-model="scene.location_id" editor="select" :options="[{value:'',label:'Not linked'},...locations.map(l=>({value:l.id,label:l.name}))]" hint="A reference link does not generate sampling output."/>
      </template>
      <template v-else-if="tab==='view'">
        <PropertyGroup :title="uiText('results.camera')"><PropertyRow :label="uiText('results.position')" :model-value="scene.view?.camera?.position"/><PropertyRow :label="uiText('common.target')" :model-value="scene.view?.camera?.focalPoint"/><PropertyRow :label="uiText('results.projection')" :model-value="scene.view?.camera?(scene.view.camera.parallelProjection?'Parallel':'Perspective'):'Fit when opened'"/></PropertyGroup>
        <button type="button" @click="act('capture')">Use current view</button>
      </template>
      <template v-else-if="tab==='source'">
        <PropertyRow :label="uiText('results.dataSource')" :model-value="settings?.source || 'Saved Case'"/>
        <PropertyRow :label="uiText('results.savedRevision')" :model-value="scene.view?.input_revision || 'Not captured'"/>
        <PropertyRow :label="uiText('common.notes')" v-model="scene.notes" editor="text"/>
        <button type="button" @click="library.exportDraft()">Export scene drafts</button>
      </template>
    </div>
    <div class="scene-actions"><button type="button" :disabled="library.state.busy || library.state.conflict || !library.dirty(scene.id)" @click="act('save')">Save scene</button><button type="button" @click="act('display')">Display</button><button type="button" @click="act('capture')">Use current view</button><button type="button" @click="act('duplicate')">Duplicate</button><button type="button" @click="act('delete')">Delete</button></div>
    <p role="status">{{library.dirty(scene.id)?'Unsaved scene draft':'Saved scene'}}. {{library.state.message}}</p>
  </template>
  <button v-if="library.state.lastRemoved" type="button" @click="library.undo()">Undo remove</button>
  <div v-if="library.state.conflict" class="scene-error">Saved definitions changed; the local scene draft is retained.<div class="scene-actions"><button type="button" @click="library.exportDraft()">Export drafts</button><button type="button" @click="library.load(true)">Replace with saved scenes</button></div></div>
</section>
</template>
<style scoped>
.scene-properties{display:grid;gap:10px;min-width:0;font-size:var(--wb-text-body);line-height:var(--wb-line-body);font-weight:var(--wb-weight-body)}.scene-actions{display:flex;flex-wrap:wrap;gap:6px}.scene-properties button{padding:5px 8px;border:1px solid #cbd5e1;border-radius:3px;background:white;color:#2456a0;font:inherit;max-width:100%;white-space:normal;overflow-wrap:anywhere}.scene-properties button:disabled{color:#94a3b8}.scene-entry{text-align:left}.scene-error{color:#9f1239;overflow-wrap:anywhere}.scene-properties p{color:#52647a;font-size:var(--wb-text-small);overflow-wrap:anywhere}
</style>

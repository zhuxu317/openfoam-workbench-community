<script setup>
import SectionHelp from './SectionHelp.vue'
import { uiText } from '../i18n/index.js'
import {computed,onMounted,ref,watch} from 'vue'
import axios from 'axios'
import PropertyRow from './PropertyRow.vue'
import PropertyTabs from './PropertyTabs.vue'
import PropertyGroup from './PropertyGroup.vue'
import FluentMeshReview from './FluentMeshReview.vue'
import SuggestionReference from './SuggestionReference.vue'
import { interactionReference } from '../utils/interactionReferences.js'
import {customManifest,copySystem,downloadSystemJson,systemError} from '../lib/customSystems.js'
const props=defineProps({library:Object,saved:Object,createReviewRequest:Function,instanceId:{type:String,default:''},creating:Boolean,casePath:String,placeInstance:Function,initialTemplate:{type:String,default:''},initialTab:{type:String,default:'settings'}})
const emit=defineEmits(['created','close','open-case','inputs-changed'])
const tab=ref(props.initialTab),source=ref(props.initialTemplate?'builtin':'new'),name=ref(props.initialTemplate?uiText('project.turboDefaultName'):'External geometry'),software=ref(''),typeId=ref(''),category=ref('geometry'),outType=ref('geometry')
const text=ref(JSON.stringify(customManifest(),null,2)),repository=ref(''),commit=ref(''),selectedType=ref(''),incoming=ref(null),localError=ref(''),notice=ref(''),working=ref(false)
const newParameters=ref([]),portId=ref(''),units=ref('mm'),confirmed=ref(false),inType=ref('geometry')
const templates=ref([]),selectedTemplate=ref(props.initialTemplate || 'workbench.turbomachinery'),recipePreview=ref(null),pendingCreatedId=ref('')
async function loadTemplates(){if(templates.value.length)return;try{templates.value=(await axios.get('/api/systems/templates')).data.templates}catch(e){localError.value=systemError(e)}}
watch(source,async value=>{if(value!=='builtin')return;name.value=uiText('project.turboDefaultName');await loadTemplates()})
const instance=computed(()=>props.library.state.document.instances.find(i=>i.id===props.instanceId))
const plugin=computed(()=>props.library.state.document.plugins.find(p=>p.manifest.id===instance.value?.type_id))
const isTurbomachinery=computed(()=>instance.value?.type_id==='workbench.turbomachinery')
const isSolverPlan = computed(() => instance.value?.type_id === 'workbench.solver-plan')
const isRegisteredCad = computed(() => instance.value?.type_id === 'workbench.freecad')
const isFluent = computed(() => instance.value?.type_id === 'workbench.fluent-meshing')
const isRegisteredTool = computed(() => isRegisteredCad.value || isFluent.value)
const isExternalCad = computed(() => isRegisteredCad.value || instance.value?.type_id === 'workbench.external-cad')
const toolReference = ref(null)
const canGuideTool = computed(() => isRegisteredTool.value && props.createReviewRequest &&
  props.saved?.case_id && props.saved?.revision === props.library.state.inputRevision && !props.library.dirty.value)
function guideTool(event) {
  if (!canGuideTool.value) return
  const reference = interactionReference({
    kind: 'parameter', id: 'external_tool_' + instance.value.id, label: instance.value.title,
    source: 'external_tools', details: { instance_id: instance.value.id },
  }, { geometry: { case_path: props.casePath } }, props.saved)
  toolReference.value.start({
    ...reference, intent: 'recommendation', prompt: uiText(isFluent.value
      ? 'project.externalToolsFluentPrompt' : 'project.externalToolsCadPrompt'),
    ...(props.saved.workspace_id ? { workspace_id: props.saved.workspace_id, browser_origin: window.location.origin } : {}),
  }, event.currentTarget)
}
const currentTurbomachineryTemplate=computed(()=>templates.value.find(t=>t.id==='workbench.turbomachinery'))
const turboUpgradeAvailable=computed(()=>isTurbomachinery.value && currentTurbomachineryTemplate.value?.plugin?.manifest?.version==='1.2.0'
  && ['1.0.0','1.1.0'].includes(plugin.value?.manifest?.version))
onMounted(()=>{if(props.instanceId || props.initialTemplate)loadTemplates()})
watch(category,value=>{if(value==='reports'){inType.value='results';outType.value='document'}else if(value==='geometry'){inType.value='geometry';outType.value='geometry'}})
watch([repository,commit],()=>{incoming.value=null;notice.value=''})
const parameterDefinitions=computed(()=>isTurbomachinery.value
  ? (plugin.value?.manifest?.version===currentTurbomachineryTemplate.value?.plugin?.manifest?.version
      ? currentTurbomachineryTemplate.value?.plugin?.manifest?.parameters || []
      : plugin.value?.manifest?.parameters || [])
  : plugin.value?.manifest.parameters || [])
const amiPatchParameters=new Set(['mesh_rotor_patch','mesh_stator_patch','mesh_rotor_downstream_patch','mesh_stator_downstream_patch'])
const parameterRows=computed(()=>parameterDefinitions.value.filter(p=>{
  if(!isTurbomachinery.value)return true
  const meshParameter=p.name.startsWith('mesh_') || p.name==='speed_rpm'
  if(meshParameter!==(tab.value==='mesh'))return false
  if(['mesh_upstream_row_blades','mesh_runner_row_blades','mesh_downstream_row_blades'].includes(p.name) && !instance.value?.values?.mesh_reference_geometry)return false
  return instance.value?.values?.mesh_rotation_model==='ami' || !amiPatchParameters.has(p.name)
}))
function parameterValue(name){
  return instance.value?.values?.[name] ?? ''
}
function upgradeTurbomachinery(){
  const template=currentTurbomachineryTemplate.value
  const installed=props.library.state.document.plugins.find(p=>p.manifest.id==='workbench.turbomachinery')
  if(!template || !installed || !turboUpgradeAvailable.value || props.library.dirty.value)return
  const oldNames=new Set(installed.manifest.parameters.map(p=>p.name))
  const additions=Object.fromEntries(Object.entries(template.values).filter(([name])=>!oldNames.has(name)))
  installed.manifest=copySystem(template.plugin.manifest)
  for(const row of props.library.state.document.instances.filter(i=>i.type_id==='workbench.turbomachinery'))
    row.values={...copySystem(additions),...row.values}
  props.library.state.message='Turbomachinery schema upgraded in this draft. Review and save to apply it.'
}
function isDesignVariable(parameter){
  if(parameter.kind!=='number')return false
  return !isTurbomachinery.value || (!parameter.name.startsWith('mesh_') && parameter.name!=='speed_rpm')
}
const outputs=computed(()=>plugin.value?.manifest.ports.filter(p=>p.direction==='out') || [])
const files=computed(()=>props.library.state.document.artifacts.filter(a=>a.instance_id===props.instanceId))
const locked=computed(()=>working.value || props.library.state.busy)
watch(outputs,rows=>{if(!rows.some(r=>r.id===portId.value))portId.value=rows[0]?.id || ''},{immediate:true})
watch(()=>props.instanceId,async ()=>{tab.value=props.initialTab;localError.value='';notice.value='';recipePreview.value=null;if(props.instanceId)await loadTemplates()})
watch(()=>instance.value?.values,()=>{recipePreview.value=null},{deep:true})
function fieldValue(parameter,event){const value=event.target.type==='checkbox'?event.target.checked:event.target.value;if(value==='' && parameter.kind==='number')delete instance.value.values[parameter.name];else instance.value.values[parameter.name]=parameter.kind==='number'?Number(value):value}
function variable(name,event){instance.value.design_variables=instance.value.design_variables.filter(n=>n!==name);if(event.target.checked)instance.value.design_variables.push(name)}
async function readManifest(event){const file=event.target.files?.[0];if(file){if(file.size>64000){localError.value='Manifest exceeds 64 KB';return}text.value=await file.text();source.value='json'}}
async function fetchGit(){working.value=true;localError.value='';try{incoming.value=(await axios.post('/api/systems/manifest-from-git',{repository:repository.value,commit:commit.value})).data;name.value=incoming.value.manifest.name;notice.value='Pinned manifest read. No plugin code was downloaded or executed.'}catch(e){localError.value=systemError(e)}finally{working.value=false}}
async function create(){
  if(locked.value || props.library.state.conflict)return
  const path=props.casePath
  localError.value=''
  try{
    if(pendingCreatedId.value){if(await props.library.save() && path===props.casePath)emit('created',pendingCreatedId.value,path);return}
    let candidate
    if(source.value==='builtin')candidate=templates.value.find(t=>t.id===selectedTemplate.value)?.plugin
    else if(source.value==='installed')candidate=props.library.state.document.plugins.find(p=>p.manifest.id===selectedType.value)
    else if(source.value==='git')candidate=incoming.value
    else if(source.value==='json')candidate={manifest:JSON.parse(text.value),origin:'local manifest',commit:''}
    else{
      const manifest=customManifest(name.value,software.value);manifest.id=typeId.value || 'user.system-'+crypto.randomUUID().slice(0,8);manifest.category=category.value;manifest.icon=category.value==='reports'?'report':category.value==='solvers'?'analysis':'geometry'
      manifest.ports=[...(inType.value?[{id:'input',label:'Input',direction:'in',data_type:inType.value}]:[]),{id:'output',label:'Output',direction:'out',data_type:outType.value}]
      manifest.parameters=copySystem(newParameters.value);candidate={manifest,origin:'user definition',commit:''}
    }
    if(!candidate)throw new Error('Read or select a System manifest first.')
    const row=props.library.add(candidate,name.value,props.placeInstance?.())
    if(row && source.value==='builtin'){row.values=copySystem(templates.value.find(t=>t.id===selectedTemplate.value).values);row.host='server';row.host_label='Workbench Geometry Studio'}
    if(row && props.initialTemplate)pendingCreatedId.value=row.id
    if(row && await props.library.save() && path===props.casePath)emit('created',row.id,path)
  }catch(e){localError.value=systemError(e)}
}
function parameter(){const n=newParameters.value.length+1;newParameters.value.push({name:'dimension_'+n,label:'Dimension '+n,kind:'number',unit:'mm',description:'',binding:''})}
async function upload(event) {
  const input = event.target, file = input.files?.[0]
  if (!file) return
  const reflectsParameters = confirmed.value
  confirmed.value = false
  input.value = ''
  await props.library.receive(props.instanceId, portId.value, file, units.value, reflectsParameters)
}
async function request(){working.value=true;localError.value='';try{const {data}=await axios.get('/api/systems/request',{params:{case_path:props.casePath,instance_id:props.instanceId}});downloadSystemJson(data,instance.value.title+'-exchange.json')}catch(e){localError.value=systemError(e)}finally{working.value=false}}
async function agent(){working.value=true;localError.value='';try{const {data}=await axios.get('/api/systems/request',{params:{case_path:props.casePath,instance_id:props.instanceId}});await navigator.clipboard.writeText(JSON.stringify({request:'Inspect this exact saved System using the Workbench custom_systems action, mode=request. Operate external tools only when available; return a neutral file through the declared output.',case_path:props.casePath,instance_id:props.instanceId,input_revision:data.input_revision,document_revision:data.document_revision},null,2));notice.value='Agent request copied. Paste it into your Codex chat.'}catch(e){localError.value=systemError(e)}finally{working.value=false}}
async function studio(file){
  const path = props.casePath, id = props.instanceId
  localError.value = ''
  const popup = window.open('about:blank', '_blank')
  if (!popup) { localError.value = uiText('project.cadAllowPopups'); return }
  popup.opener = null
  working.value = true
  try {
    const { data } = await axios.post('/api/systems/studio', { case_path: path, artifact_id: file.id, input_revision: props.library.state.inputRevision }, { timeout: 300000 })
    if (path !== props.casePath || id !== props.instanceId) { popup.close(); return }
    const url = new URL(window.location.href)
    url.search = new URLSearchParams({ 'geometry-studio': '1', case_path: path, session_id: data.session_id }).toString()
    url.hash = ''
    popup.location.replace(url.href)
    notice.value = data.scope
  } catch (error) {
    popup.close()
    localError.value = systemError(error)
  } finally { working.value = false }
}
function downloadUrl(file){return '/api/systems/artifact?'+new URLSearchParams({case_path:props.casePath,artifact_id:file.id})}
async function generate(preview=true){
  if(props.library.dirty.value || locked.value || props.library.state.conflict){localError.value=uiText('project.turboSaveFirst');return}
  const path=props.casePath,id=props.instanceId,revision=props.library.state.revision;working.value=true;localError.value=''
  // Reserve the window during the click so async CAD construction is not blocked as a popup.
  const popup=preview?null:window.open('about:blank','_blank')
  if(!preview && !popup){working.value=false;localError.value=uiText('project.turboPopupBlocked');return}
  try{
    const {data}=await axios.post('/api/systems/generate',{case_path:path,instance_id:id,expected_revision:props.library.state.revision,input_revision:props.library.state.inputRevision,preview},{timeout:300000})
    if(path!==props.casePath || id!==props.instanceId){popup?.close();return}
    if(preview){if(!props.library.dirty.value && props.library.state.revision===revision)recipePreview.value=data}
    else{const url=new URL(window.location.href);url.search='';url.hash='';url.searchParams.set('geometry-studio','1');url.searchParams.set('case_path',path);url.searchParams.set('session_id',data.session_id);popup.opener=null;popup.location.replace(url.href);notice.value=uiText('project.turboDraftOnly')}
  }catch(e){popup?.close();localError.value=systemError(e)}finally{working.value=false}
}
</script>
<template>
<section data-testid="custom-system-panel" class="system-panel">
  <p v-if="library.state.error || localError" role="alert" class="system-error">{{localError || library.state.error}}</p>
  <p v-if="notice" role="status">{{notice}}</p>
  <template v-if="!casePath"><p>Open or create a Case to save custom Systems.</p><button type="button" @click="emit('open-case')">{{ uiText('project.openCreate') }}</button></template>
  <template v-else-if="!library.state.ready"><p>Loading System definitions…</p><button v-if="library.state.error" type="button" @click="library.load()">{{ uiText('common.retry') }}</button></template>
  <template v-else-if="creating">
    <h2>{{ uiText(initialTemplate?'project.turboCreate':'project.newSystem') }}</h2>
    <PropertyRow v-if="!initialTemplate" :label="uiText('common.definition')" v-model="source" editor="select" :options="[{value:'new',label:'New type'},{value:'builtin',label:uiText('project.turboBuiltIn')},{value:'installed',label:'Installed type'},{value:'json',label:'Import manifest'},{value:'git',label:'Git repository'}]"/>
    <PropertyRow v-if="source==='builtin' && !initialTemplate" :label="uiText('project.turboTemplate')" v-model="selectedTemplate" editor="select" :options="templates.map(t=>({value:t.id,label:t.plugin.manifest.name}))"/>
    <p v-if="initialTemplate && !templates.length && !localError" role="status">{{ uiText('project.turboLoading') }}</p>
    <button v-if="initialTemplate && !templates.length && localError" type="button" @click="localError='';loadTemplates()">{{ uiText('common.retry') }}</button>
    <PropertyRow :label="uiText('project.systemInstanceName')" v-model="name" editor="text" :disabled="Boolean(pendingCreatedId)"/>
    <template v-if="source==='new'">
      <PropertyRow label="Type ID" v-model="typeId" editor="text" placeholder="Automatic ID"/>
      <PropertyRow label="Software" v-model="software" editor="text" placeholder="NX, SolidWorks, external generator…"/>
      <PropertyRow label="Category" v-model="category" editor="select" :options="['geometry','solvers','reports','planning','tools']"/>
      <PropertyRow label="Input type" v-model="inType" editor="select" :options="[{value:'',label:'No input'},...['geometry','mesh','case','results','parameters','document']]"/>
      <PropertyRow label="Output type" v-model="outType" editor="select" :options="['geometry','mesh','case','results','parameters','document']"/>
      <PropertyGroup title="Parameters (optional)"><div v-for="(p,index) in newParameters" :key="index" class="parameter-definition"><input v-model="p.name" :aria-label="`Parameter ${index+1} identifier`" :placeholder="uiText('common.identifier')"/><input v-model="p.label" :aria-label="`Parameter ${index+1} label`" placeholder="Label"/><select v-model="p.kind" :aria-label="`Parameter ${index+1} type`"><option>number</option><option>string</option><option>boolean</option></select><input v-model="p.unit" :aria-label="`Parameter ${index+1} unit`" placeholder="Unit"/><input v-model="p.binding" :aria-label="`Parameter ${index+1} CAD binding`" placeholder="Optional CAD expression"/><button type="button" @click="newParameters.splice(index,1)">{{ uiText('common.remove') }}</button></div><button type="button" @click="parameter">Add parameter</button></PropertyGroup>
    </template>
    <PropertyRow v-if="source==='installed'" label="System type" v-model="selectedType" editor="select" :options="[{value:'',label:'Select type'},...library.state.document.plugins.map(p=>({value:p.manifest.id,label:p.manifest.name+' · '+p.manifest.version}))]"/>
    <template v-if="source==='json'"><label>system.json<input type="file" accept=".json" aria-label="Import System manifest" @change="readManifest"/></label><textarea v-model="text" aria-label="System manifest JSON" rows="14" spellcheck="false"/></template>
    <template v-if="source==='git'"><PropertyRow label="Repository" v-model="repository" editor="text" placeholder="https://github.com/owner/repository"/><PropertyRow label="Commit SHA" v-model="commit" editor="text" placeholder="Full 40-character commit"/><button type="button" :disabled="locked" @click="fetchGit">Read pinned manifest</button><p v-if="incoming">{{incoming.manifest.name}} · {{incoming.manifest.version}}</p></template>
    <p v-if="!initialTemplate">{{source==='builtin'?uiText('project.turboConcept'):'File exchange is available. Automatic CAD control requires a separately connected host/tool.'}}</p>
    <p v-if="library.state.conflict" role="alert">{{ uiText('project.retainedDraft') }}</p>
    <p v-if="pendingCreatedId" role="status">{{ uiText('project.systemCreationRetained') }}</p>
    <div class="system-buttons"><button type="button" :disabled="locked || library.state.conflict || (source==='builtin' && !templates.some(t=>t.id===selectedTemplate))" @click="create">{{ uiText(pendingCreatedId?'project.systemRetryCreation':'project.systemAddToProject') }}</button><button type="button" :disabled="locked" @click="emit('close')">{{ uiText('common.close') }}</button></div>
  </template>
  <template v-else-if="instance?.archived"><h2>{{instance.title}}</h2><p>This System was deleted from Project. Its files and settings are retained.</p><button type="button" :disabled="locked || library.state.conflict" @click="library.restore(instance.id)">Restore System</button></template>
  <template v-else-if="instance">
    <div class="flex items-center gap-1"><h2>{{instance.title}}</h2><SectionHelp v-if="!isTurbomachinery" :label="instance.title" :summary="isSolverPlan ? uiText('project.solverPlanHint') : uiText('project.helpExternalSettings')" :details="isSolverPlan?[]:[uiText('project.helpExternalSettingsDetail')]" /></div><p>{{plugin?.manifest.name}} · {{plugin?.manifest.version}} · {{isTurbomachinery?uiText('project.turboModuleMode'):'Manual file exchange'}}</p>
    <PropertyTabs v-model="tab" id="custom-system" panel-id="system-editor-panel" label="System settings" :items="[{id:'settings',label:isTurbomachinery?uiText('project.turboGeometryTab'):'Settings'},...(isTurbomachinery?[{id:'mesh',label:uiText('project.turboMeshTab')}]:[]),{id:'files',label:'Files'},{id:'agent',label:'Agent & Source'}]"/>
    <div id="system-editor-panel" role="tabpanel" :aria-labelledby="`custom-system-tab-${tab}`">
      <template v-if="tab==='settings' || (isTurbomachinery && tab==='mesh')">
        <PropertyGroup v-if="isTurbomachinery" :title="uiText(tab==='mesh'?'project.turboMeshTab':'project.turboGenerator')" :help="uiText(tab==='mesh'?'project.turboMeshIntent':'project.turboConcept')" :help-details="[uiText('project.turboParameters'),uiText('project.turboDraftOnly'),...(tab==='mesh'?[uiText('project.turboMeshRows')]:[])]">
          <div v-if="tab==='mesh' && turboUpgradeAvailable" class="system-upgrade" role="status"><p>{{ uiText('project.turboUpgradeNotice') }}</p><button type="button" :disabled="locked || library.dirty.value" @click="upgradeTurbomachinery">{{ uiText('project.turboUpgradeAction') }}</button></div>
          <div class="system-buttons"><button type="button" :disabled="locked || library.dirty.value || library.state.conflict" @click="generate(true)">{{ uiText('project.turboReview') }}</button><button v-if="tab==='settings'" type="button" :disabled="locked || library.dirty.value || library.state.conflict" @click="generate(false)">{{ uiText('project.turboGenerate') }}</button></div>
          <p v-if="library.dirty.value">{{ uiText('project.turboSaveFirst') }}</p>
          <template v-if="recipePreview"><p>{{recipePreview.mesh_plan.geometry}}</p><p>{{recipePreview.mesh_plan.steady}}</p><p>{{recipePreview.mesh_plan.transient}}</p><ul><li v-for="control in recipePreview.mesh_plan.controls" :key="control">{{control}}</li></ul><p>{{recipePreview.mesh_plan.tools}}</p><p v-for="issue in recipePreview.mesh_plan.intent?.issues || []" :key="issue" role="alert">{{issue}}</p><p v-for="finding in recipePreview.mesh_plan.intent?.review_findings || []" :key="finding" role="status">{{finding}}</p><details v-if="tab==='mesh'"><summary>{{uiText('project.turboDerivedPlan')}}</summary><pre>{{JSON.stringify(recipePreview.mesh_plan.intent,null,2)}}</pre></details></template>
        </PropertyGroup>
        <PropertyRow v-if="tab==='settings'" label="Instance name" v-model="instance.title" editor="text"/>
        <template v-if="isRegisteredTool">
          <PropertyRow :label="uiText('project.externalToolsHost')" :model-value="instance.host_label" />
          <button type="button" :disabled="!canGuideTool || locked" @click="guideTool">{{ uiText('project.askCodex') }}</button>
          <SuggestionReference ref="toolReference" inline :saved="saved" :case-path="casePath" :create-request="createReviewRequest" />
        </template>
        <PropertyRow v-if="tab==='settings' && !isTurbomachinery && !isRegisteredTool" label="Operating host" v-model="instance.host" editor="select" :options="[{value:'manual',label:'Manual / external tool'},{value:'desktop',label:'Desktop workstation'},{value:'server',label:'Linux server'}]"/>
        <PropertyRow v-if="tab==='settings' && !isTurbomachinery && !isRegisteredTool" label="Host description" v-model="instance.host_label" editor="text" placeholder="Where the software is installed"/>
        <PropertyGroup v-if="!isRegisteredTool" :title="uiText('common.parameters')">
          <div v-if="!parameterRows.length">No parameters declared.</div>
          <div v-for="p in parameterRows" :key="p.name">
            <PropertyRow :label="p.label" :unit="p.unit" :hint="p.description || p.binding">
              <select v-if="p.name==='mesh_rotation_model' && isTurbomachinery" :aria-label="p.label" :value="instance.values[p.name] ?? 'mrf'" @change="fieldValue(p,$event)">
                <option value="mrf">{{uiText('project.turboMrf')}}</option><option value="ami">{{uiText('project.turboAmi')}}</option>
              </select>
              <select v-else-if="p.name==='mesh_extent_mode' && isTurbomachinery" :aria-label="p.label" :value="instance.values[p.name] ?? 'full-annulus'" @change="fieldValue(p,$event)">
                <option value="full-annulus">{{uiText('project.turboFullAnnulus')}}</option><option value="periodic-sector">{{uiText('project.turboPeriodicSector')}}</option>
              </select>
              <input v-else :type="p.kind==='boolean'?'checkbox':p.kind==='number'?'number':'text'" :aria-label="p.label" :value="parameterValue(p.name)" :checked="Boolean(instance.values[p.name])" :min="p.minimum" :max="p.maximum" :readonly="isSolverPlan" :placeholder="p.name === 'cad_tool' ? 'NX / UG, FreeCAD, SolidWorks…' : undefined" step="any" @input="fieldValue(p,$event)"/>
            </PropertyRow>
            <label v-if="isDesignVariable(p)" class="design-variable"><input type="checkbox" :aria-label="`Use ${p.label} as design variable`" :checked="instance.design_variables.includes(p.name)" @change="variable(p.name,$event)"/>Design variable</label>
          </div>
        </PropertyGroup>
        <PropertyRow :label="uiText('common.notes')" v-model="instance.notes" editor="text"/>
      </template>
      <template v-else-if="tab==='files'">
        <SectionHelp v-if="isExternalCad" :label="uiText('project.cadReviewExport')" :summary="uiText('project.cadRevisionWorkflow')" />
        <PropertyRow label="Output port" v-model="portId" editor="select" :options="outputs.map(p=>({value:p.id,label:p.label+' · '+p.data_type}))"/>
        <PropertyRow label="Source units" v-model="units" editor="select" :options="['mm','cm','m','unspecified']"/>
        <label class="confirmation"><input v-model="confirmed" type="checkbox"/>The exported file reflects the saved parameter values</label>
        <label class="file-upload">Register exported file<input type="file" aria-label="Register exported file" :accept="isFluent ? '.msh' : undefined" :disabled="locked || library.dirty.value || library.state.conflict || !portId" @change="upload"/></label>
        <p v-if="library.dirty.value">Save settings before registering files.</p>
        <div v-for="file in files" :key="file.id" class="system-file">
          <strong>{{file.filename}}</strong><span>{{library.state.artifactStates[file.id] || 'unverified'}} · {{file.units}} · {{file.size}} bytes</span>
          <div class="system-buttons">
            <a :href="downloadUrl(file)" download>{{ uiText('common.download') }}</a>
            <button v-if="/\.(step|stp|brep|iges|igs|stl|obj|ply|3mf|vtk|vtu)$/i.test(file.filename)" type="button"
              :disabled="locked || library.dirty.value || library.state.conflict || file.units === 'unspecified'"
              @click="studio(file)">{{ isExternalCad ? uiText('project.cadReviewExport') : 'Open geometry draft' }}</button>
          </div>
          <FluentMeshReview v-if="isFluent && /\.msh$/i.test(file.filename)" :case-path="casePath" :library="library" :artifact="file" @adopted="emit('inputs-changed', casePath)" />
          <small>SHA256 {{file.sha256}}</small>
        </div>
        <p v-if="!files.length">No exported files registered.</p>
      </template>
      <template v-else>
        <PropertyRow label="Type ID" :model-value="plugin?.manifest.id"/><PropertyRow label="Instance ID" :model-value="instance.id"/><PropertyRow label="Plugin source" :model-value="plugin?.origin"/><PropertyRow label="Pinned commit" :model-value="plugin?.commit || 'Local definition'"/>
        <p>{{plugin?.manifest.description}}</p><details><summary>Plugin notes (reference content)</summary><pre>{{plugin?.manifest.agent_notes}}</pre></details>
        <div class="system-buttons"><button type="button" :disabled="locked || library.dirty.value" @click="request">Export exchange request</button><button type="button" :disabled="locked || library.dirty.value" @click="agent">Copy agent request</button><button type="button" @click="downloadSystemJson(plugin.manifest,'system.json')">Export plugin manifest</button></div>
      </template>
    </div>
    <div class="system-buttons"><button type="button" :disabled="locked || library.state.conflict || !library.dirty.value" @click="library.save()">Save System</button><button type="button" @click="library.exportDraft()">{{ uiText('common.exportDraft') }}</button></div>
    <p role="status">{{library.dirty.value?'Unsaved System draft':'Saved System'}}. {{library.state.message}}</p>
  </template>
  <p v-else>System instance is unavailable. Refresh the saved project or select another instance.</p>
  <div v-if="library.state.conflict" class="system-error">Saved Systems changed. Your local draft is retained.<div class="system-buttons"><button type="button" @click="library.exportDraft()">{{ uiText('common.exportDraft') }}</button><button type="button" @click="library.load(true)">{{ uiText('project.replaceSystems') }}</button></div></div>
</section>
</template>
<style scoped>
.system-panel{display:grid;gap:12px;color:#172033;font-size:13px;max-width:1000px}.system-panel h2{font-size:17px;font-weight:600}.system-panel p{font-size:12px;color:#64748b}.system-panel button,.system-panel a.file-upload{border:1px solid #cbd5e1;border-radius:4px;padding:6px 10px;background:white;color:#2456a0}.system-panel button:disabled{color:#94a3b8}.system-buttons{display:flex;gap:7px;flex-wrap:wrap}.system-error{color:#9f1239}.system-upgrade{display:grid;gap:7px;padding:10px;border:1px solid #cbd5e1;border-radius:4px;background:#f8fafc}.system-panel textarea{width:100%;font:12px ui-monospace,monospace;border:1px solid #cbd5e1;padding:8px}.parameter-definition{display:grid;grid-template-columns:1fr 1fr 90px 60px 1fr auto;gap:6px;margin-bottom:8px}.parameter-definition input,.parameter-definition select{border:1px solid #cbd5e1;min-width:0;padding:5px}.design-variable{display:flex;align-items:center;gap:6px;margin:2px 8px 10px;color:#64748b;font-size:11px}.system-file{display:grid;gap:7px;border:1px solid #e2e8f0;padding:10px;border-radius:4px}.system-file small{overflow-wrap:anywhere;color:#64748b}.system-file a{color:#2456a0}.confirmation{display:flex;gap:7px}.file-upload{display:grid;gap:7px}.system-panel pre{white-space:pre-wrap;overflow-wrap:anywhere}@media(max-width:700px){.parameter-definition{grid-template-columns:1fr 1fr}}
</style>

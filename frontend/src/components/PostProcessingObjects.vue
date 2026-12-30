<script setup>
import SettingsPage from './SettingsPage.vue'
import {computed,nextTick,onBeforeUnmount,onMounted,ref,watch} from 'vue'
import {setupText as tr} from '../utils/guidedSetup'
import {uiText} from '../i18n/index.js'
import {finitePoint,locationSourceState,samplingIssue,quantityTable,validNormal} from '../utils/postProcessingObjects.js'
import PropertyRow from './PropertyRow.vue'
import PropertyGroup from './PropertyGroup.vue'
const props=defineProps({document:Object,sources:Array,locationId:String,quantityId:String,visible:Boolean,dirty:Boolean,section:String})
const emit=defineEmits(['update:locationId','update:quantityId','update:visible','add-quantity','remove-location','remove-quantity','locate','curve'])
const location=computed(()=>props.document.locations.find(l=>l.id===props.locationId))
const quantity=computed(()=>props.document.quantities.find(q=>q.id===props.quantityId))
const regionOptions=computed(()=>(props.sources.find(s=>s.id===location.value?.source_id)?.regions || []).map(value=>({value,label:value || 'region0'})))
const linked=computed(()=>props.document.quantities.filter(q=>q.location_id===props.locationId && props.locationId))
const unlinked=computed(()=>props.document.quantities.filter(q=>!q.location_id))
const showLocations=computed(()=>props.section!=='quantities')
const quantityList=computed(()=>props.section==='quantities'?props.document.quantities:props.section==='locations'?[]:unlinked.value)
const editableQuantity=computed(()=>quantity.value && (props.section==='quantities' || !quantity.value.location_id || quantity.value.location_id===props.locationId))
const operationChoices=computed(()=>[{value:'',label:uiText('results.customOperation')},...['areaAverage','areaIntegrate','pointValue'].map(value=>({value,label:uiText('results.'+value)}))])
const objectMenu=ref(null),propertiesDialog=ref(null),propertiesTarget=ref(null)
const propertiesObject=computed(()=>props.document[propertiesTarget.value?.kind==='location'?'locations':'quantities'].find(row=>row.id===propertiesTarget.value?.id))
const dialogTitleId='post-object-properties-'+crypto.randomUUID()
let propertiesTrigger=null
function chooseKind(kind) {
  const row = location.value
  if (kind === 'patch' && !finitePoint(row.origin)) row.origin = [0,0,0]
  if (kind !== 'patch' && row.kind === 'patch') row.origin = kind === 'plane' ? ['',0,0] : ['','','']
  if (kind !== 'plane' && !validNormal(row.normal)) row.normal = [1,0,0]
  row.kind = kind
}
function chooseSource(row, id, region) {
  row.source_id = id
  row.region = region
  row.mesh_basis = props.sources.find(s => s.id === id)?.mesh_bases?.[region] || ''
}
function select(row){emit('update:locationId',row.id);emit('update:quantityId','');emit('update:visible',true)}
function patchText(value){location.value.patches=value.split(',').map(s=>s.trim()).filter(Boolean)}
function operationLabel(value){return ['areaAverage','areaIntegrate','pointValue'].includes(value)?uiText('results.'+value):value || '—'}
function openObjectMenu(event,kind,id){
  event.preventDefault();event.stopPropagation()
  const rect=event.currentTarget.getBoundingClientRect()
  objectMenu.value={kind,id,element:event.currentTarget,x:Math.max(8,Math.min(window.innerWidth-180,event.clientX || rect.left)),y:Math.max(8,Math.min(window.innerHeight-52,event.clientY || rect.bottom))}
  nextTick(()=>window.document.querySelector('[data-testid="post-object-menu"] button')?.focus())
}
function objectMenuKey(event,kind,id){if(event.key==='ContextMenu' || (event.shiftKey && event.key==='F10'))openObjectMenu(event,kind,id)}
async function showProperties(kind,id,element){
  propertiesTrigger=element;propertiesTarget.value={kind,id};objectMenu.value=null
  await nextTick()
  if(propertiesObject.value && !propertiesDialog.value.open)propertiesDialog.value.show()
}
function openMenuProperties(){const target=objectMenu.value;void showProperties(target.kind,target.id,target.element)}
function closeProperties(){propertiesDialog.value?.close()}
function propertiesClosed(){propertiesTarget.value=null;propertiesTrigger?.focus();propertiesTrigger=null}
function dismissObjectMenu(event){if(!event.target.closest('[data-testid="post-object-menu"]'))objectMenu.value=null}
function removeObject(){const kind=propertiesTarget.value.kind,id=propertiesTarget.value.id;closeProperties();emit(kind==='location'?'update:locationId':'update:quantityId',id);emit('remove-'+kind)}
watch(()=>props.document,()=>{objectMenu.value=null;closeProperties()})
onMounted(()=>window.document.addEventListener('pointerdown',dismissObjectMenu))
onBeforeUnmount(()=>window.document.removeEventListener('pointerdown',dismissObjectMenu))
</script>
<template>
  <div class="post-objects">
    <div v-if="showLocations" class="post-list" :aria-label="uiText('results.objects')">
      <button v-for="l in document.locations" :key="l.id" type="button" class="post-object" :aria-pressed="locationId===l.id" aria-haspopup="menu" @click="select(l)" @contextmenu="openObjectMenu($event,'location',l.id)" @keydown="objectMenuKey($event,'location',l.id)"><strong>{{l.name}}</strong><span v-if="locationId!==l.id && samplingIssue(l)">{{ uiText('results.'+samplingIssue(l)) }}</span><span v-else>{{l.kind}} · {{l.region || 'region0'}} · {{document.quantities.filter(q=>q.location_id===l.id).length}} {{uiText('results.statistics')}}</span></button>
    </div>
    <section v-if="showLocations && location" data-testid="post-object-editor">
      <div class="post-editor-heading"><strong>{{location.name}}</strong><button type="button" @click="showProperties('location',location.id,$event.currentTarget)">{{uiText('results.properties')}}</button></div>
      <div data-testid="post-location-settings">
      <PropertyRow :label="uiText('results.objectName')" v-model="location.name" editor="text"/>
      <PropertyRow :label="uiText('results.kind')" :model-value="location.kind" @update:model-value="chooseKind" editor="select" :options="['patch','point','plane']"/>
      <PropertyRow v-if="sources.length > 1" :label="uiText('results.source')" :model-value="location.source_id"
        editor="select" :options="sources.map(s=>({value:s.id,label:s.label}))"
        @update:model-value="chooseSource(location,$event,location.region)"/>
      <PropertyRow :label="uiText('results.region')" :model-value="location.region" :editor="regionOptions.length > 1 ? 'select' : 'text'" :options="regionOptions"
        @update:model-value="chooseSource(location,location.source_id,$event)"/>
      <PropertyRow v-if="location.kind==='patch'" :label="uiText('results.nativePatches')" :model-value="location.patches.join(', ')" editor="text" @update:model-value="patchText"/>
      <template v-else><PropertyRow :label="uiText('results.position')" v-model="location.origin" editor="vector" unit="m"/><PropertyRow v-if="location.kind==='plane'" :label="uiText('results.normal')" v-model="location.normal" editor="vector"/></template>
      </div>
      <p v-if="samplingIssue(location)" role="status">{{uiText('results.'+samplingIssue(location))}}</p>
      <slot name="sampling-warning"/>
      <div class="post-actions"><button type="button" @click="emit('locate','geometry')">{{uiText('results.viewGeometry')}}</button>
        <button v-if="location.kind!=='patch' && !samplingIssue(location)" type="button" @click="emit('locate','relocate')">{{tr('Relocate','重新定位')}}</button>
        <button type="button" @click="emit('locate','results')">{{uiText('results.viewResults')}}</button><button type="button" :aria-pressed="visible" @click="emit('update:visible',!visible)">{{uiText(visible?'results.hideLocation':'results.showLocation')}}</button></div>
      <slot name="section" />
      <PropertyGroup :title="uiText('results.statistics')">
        <button type="button" @click="emit('add-quantity')">{{uiText('results.addQuantity')}}</button>
        <p v-if="!linked.length">{{uiText('results.noStatistics')}}</p>
        <button v-for="q in linked" :key="q.id" type="button" class="post-object" :aria-pressed="quantityId===q.id" aria-haspopup="menu" @click="emit('update:quantityId',q.id)" @contextmenu="openObjectMenu($event,'quantity',q.id)" @keydown="objectMenuKey($event,'quantity',q.id)"><strong>{{q.name}}</strong><span>{{q.expression ? [q.expression.left,q.expression.right].map(id=>document.quantities.find(r=>r.id===id)?.name || '?').join(' '+q.expression.op+' ') : q.residual?.field || [q.field || '—',operationLabel(q.operation)].join(' · ')}} · {{q.unit || '—'}}</span></button>
      </PropertyGroup>
    </section>
    <PropertyGroup v-if="section==='quantities' || quantityList.length" :title="uiText(section==='quantities'?'results.quantities':'results.unassigned')">
      <button v-if="section==='quantities'" type="button" @click="emit('add-quantity')">{{uiText('results.addQuantity')}}</button>
      <button v-for="q in quantityList" :key="q.id" type="button" class="post-object" :aria-pressed="quantityId===q.id" aria-haspopup="menu" @click="emit('update:quantityId',q.id)" @contextmenu="openObjectMenu($event,'quantity',q.id)" @keydown="objectMenuKey($event,'quantity',q.id)"><strong>{{q.name}}</strong><span>{{q.expression ? [q.expression.left,q.expression.right].map(id=>document.quantities.find(r=>r.id===id)?.name || '?').join(' '+q.expression.op+' ') : q.residual?.field || [q.field || '—',operationLabel(q.operation)].join(' · ')}} · {{q.unit || '—'}}</span></button>
    </PropertyGroup>
    <section v-if="editableQuantity" data-testid="post-quantity-editor">
      <div class="post-editor-heading"><strong>{{quantity.name}}</strong><button type="button" @click="showProperties('quantity',quantity.id,$event.currentTarget)">{{uiText('results.properties')}}</button></div>
      <PropertyRow :label="uiText('results.quantityName')" v-model="quantity.name" editor="text"/>
      <slot name="metric" />
      <template v-if="!quantity.expression && !quantity.residual">
      <PropertyRow :label="uiText('results.location')" v-model="quantity.location_id" editor="select" :options="[{value:'',label:uiText('results.notLinked')},...document.locations.map(l=>({value:l.id,label:l.name}))]"/>
      <PropertyRow :label="uiText('results.field')" v-model="quantity.field" editor="text"/>
      <PropertyRow :label="uiText('results.operation')" v-model="quantity.operation" editor="select" :options="operationChoices"/>
      <PropertyRow :label="uiText('results.unit')" v-model="quantity.unit" editor="text"/>
      <button v-if="quantityTable(quantity,document.locations,sources)" type="button" @click="emit('curve')">{{uiText('results.curve')}}</button>
      </template>
    </section>
    <Teleport to="body">
      <div v-if="objectMenu" data-testid="post-object-menu" role="menu" :aria-label="uiText('results.properties')" class="post-object-menu" :style="{left:objectMenu.x+'px',top:objectMenu.y+'px'}" @keydown.esc.stop.prevent="objectMenu.element.focus();objectMenu=null" @pointerdown.stop>
        <button type="button" role="menuitem" @click="openMenuProperties">{{uiText('results.properties')}}</button>
      </div>
      <SettingsPage ref="propertiesDialog" data-testid="post-object-properties" class="post-properties-dialog" :aria-labelledby="dialogTitleId" @cancel.prevent="closeProperties" @close="propertiesClosed">
        <template v-if="propertiesObject">
          <header><h3 :id="dialogTitleId">{{uiText('results.properties')}} · {{propertiesObject.name}}</h3><button type="button" autofocus @click="closeProperties">{{uiText('common.close')}}</button></header>
          <template v-if="propertiesTarget.kind==='location'">
            <PropertyRow :label="uiText('results.source')" :model-value="propertiesObject.source_id" editor="select"
              :options="sources.map(s=>({value:s.id,label:s.label}))"
              @update:model-value="chooseSource(propertiesObject,$event,propertiesObject.region)"/>
            <PropertyRow :label="uiText('results.meshBinding')" :model-value="propertiesObject.mesh_basis || '—'"/>
            <p role="status">{{uiText('results.'+locationSourceState(propertiesObject,sources))}}</p>
            <button type="button" @click="removeObject">{{uiText('results.removeLocation')}}</button>
          </template>
          <template v-else>
            <PropertyRow :label="uiText('results.nativeOperation')" v-model="propertiesObject.operation" editor="text"/>
            <PropertyRow :label="uiText('results.object')" v-model="propertiesObject.native_object" editor="text"/>
            <PropertyRow :label="uiText('results.column')" v-model="propertiesObject.series" editor="text"/>
            <label class="post-table-label">{{uiText('results.table')}}<select v-model="propertiesObject.table_id"><option value="">{{uiText('results.notLinked')}}</option><optgroup v-for="s in sources" :key="s.id" :label="s.label"><option v-for="t in s.tables" :key="t.id" :value="t.id">{{t.name}} · {{t.file}}</option></optgroup></select></label>
            <PropertyRow :label="uiText('results.notes')" v-model="propertiesObject.notes" editor="text"/>
            <p role="status">{{uiText(quantityTable(propertiesObject,document.locations,sources)?'results.dataAvailable':'results.intentOnly')}}</p>
            <button type="button" @click="removeObject">{{uiText('results.removeQuantity')}}</button>
          </template>
        </template>
      </SettingsPage>
    </Teleport>
  </div>
</template>
<style scoped>
.post-objects{display:grid;gap:10px;min-width:0;container-type:inline-size}.post-actions{display:flex;flex-wrap:wrap;gap:6px}.post-list{display:grid;gap:5px}.post-object{display:grid;gap:3px;text-align:left;width:100%;margin:5px 0;overflow-wrap:anywhere}.post-object strong{font-weight:500}.post-object span,p{font-size:12px;color:#52647a;overflow-wrap:anywhere}.post-object[aria-pressed=true]{border-color:#2563eb;background:#eff6ff}button{font:inherit;padding:6px 8px;background:white;border:1px solid #cbd5e1;border-radius:3px;color:#2456a0}select{width:100%;max-width:100%;font:inherit;padding:5px;border:1px solid #cbd5e1;background:white}section{min-width:0}.post-editor-heading{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:10px 0}.post-editor-heading strong{font-weight:500;overflow-wrap:anywhere}.post-editor-heading button{font-size:11px}.post-object-menu{position:fixed;z-index:120;width:172px;padding:4px;border:1px solid #cbd5e1;border-radius:4px;background:white;box-shadow:0 8px 24px #0f172a26}.post-object-menu button{width:100%;text-align:left;border:0}.post-object-menu button:hover{background:#eff6ff}.post-properties-dialog{width:min(620px,calc(100vw - 32px));max-height:calc(100vh - 32px);overflow:auto;padding:16px;border:1px solid #cbd5e1;border-radius:6px;background:white;color:#0f172a}.post-properties-dialog::backdrop{background:#0f172a40}.post-properties-dialog header{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:12px}.post-properties-dialog h3{font-size:14px;font-weight:600;overflow-wrap:anywhere}.post-table-label{display:grid;gap:6px;margin:10px 0;font-size:12px;font-weight:500}@container(max-width:280px){:deep(.property-row){grid-template-columns:minmax(0,1fr)}}
</style>

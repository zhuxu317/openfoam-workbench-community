<script setup>
import SettingsPage from './SettingsPage.vue'
import MetricEditor from './MetricEditor.vue'
import SavedGoals from './SavedGoals.vue'
import { Download, RefreshCw, Sparkles } from '@lucide/vue'
import SectionHelp from './SectionHelp.vue'
import { uiText, labelById, locale } from '../i18n/index.js'
import {computed,nextTick,onBeforeUnmount,onMounted,ref,watch} from 'vue'
import axios from 'axios'
import PropertyTabs from './PropertyTabs.vue'
import GuidedTaskPanel from './GuidedTaskPanel.vue'
import {domainBlocks,samplingValidity} from '../utils/samplingPicking.js'
import {plannedDomain} from '../lib/blockDomain.js'
import SectionVelocity from './SectionVelocity.vue'
import PostProcessingObjects from './PostProcessingObjects.vue'
import {locationSourceState, samplingIssue, quantityTable} from '../utils/postProcessingObjects.js'
import PropertyGroup from './PropertyGroup.vue'
import PropertyRow from './PropertyRow.vue'
import PropertyNotice from './PropertyNotice.vue'
import ResultSectionOverview from './ResultSectionOverview.vue'
import {sourcePaths} from '../utils/postProcessingObjects'
import ResultCurve from './ResultCurve.vue'
const props=defineProps({casePath:String,selected:String,inputRevision:String,workflow:Object})
const emit=defineEmits(['reference','export-vtk','plan-observed','preview-location','locate-location'])
const data=ref(null),sourceId=ref('case'),busy=ref(false),error=ref(''),message=ref(''),form=ref(null),base=ref(''),saved=ref(''),conflict=ref(false)
const serialize=value=>JSON.stringify(value,(_,v)=>v && typeof v==='object' && !Array.isArray(v)?Object.fromEntries(Object.entries(v).sort(([a],[b])=>a.localeCompare(b))):v)
const page=ref('overview'),tableId=ref(''),table=ref(null),evidence=ref(null),loadingTable=ref(false),preview=ref(''),locationId=ref(''),quantityId=ref(''),fieldTime=ref(''),curveSeries=ref('')
const detailsDialog=ref(null),detailsPage=ref('overview'),detailsOpen=ref(false)
const detailPages=[{id:'overview',label:'Overview'},{id:'sources',label:'Sources'}]
function openProperties(tab){
  detailsOpen.value=true
  detailsPage.value=tab==='sources'?'sources':'overview'
  if(tab==='sources'){
    evidence.value=null
    evidenceSequence++
    if(!source.value || !sourcePaths(source.value).length)sourceId.value=data.value?.sources.find(s=>sourcePaths(s).length)?.id || sourceId.value
  }
  if(!detailsDialog.value?.open)detailsDialog.value?.show()
}
const objectsRequested=ref(false)
const objectMode=computed(()=>objectsRequested.value || ['locations','quantities'].includes(section.value))
const metricPreview=ref(null)
const convergenceView=computed(()=>section.value==='convergence')
const metricProps=computed(()=>({
  plan:form.value,dirty:dirty.value,review:data.value?.metric_review,
  input:data.value?.input_revision,base:base.value,casePath:props.casePath,
  disabled:Boolean(conflict.value||busy.value||inputChanged.value),source:source.value,sources:data.value?.sources,
  observations:conflict.value||inputChanged.value?null:dirty.value?(preview.value===serialize(form.value)?metricPreview.value:null):data.value?.observations
}))
const locationVisible=ref(false)
const inspectedSampling=ref(null)
const locationReview=ref(null)
const source=computed(()=>data.value?.sources.find(s=>s.id===sourceId.value))
const dirty=computed(()=>form.value && serialize(form.value)!==saved.value)
const location=computed(()=>form.value?.locations.find(l=>l.id===locationId.value))
const samplingBlocks=computed(()=>{
  const configured=domainBlocks(props.workflow && plannedDomain(props.workflow))
  return configured.length ? configured : props.workflow?.caseStatus?.boundary_review?.blocks || []
})
function locationIssue(row){
  if (!row || row.kind==='patch') return ''
  const source=data.value?.sources.find(s=>s.id===row.source_id)
  if (!source || source.current===false || !(row.source_id==='case' || row.source_id.startsWith('native:'))) return samplingIssue(row)
  if (source.regions?.length && !source.regions.includes(row.region || '')) return 'differentRegion'
  return samplingValidity(row,samplingBlocks.value)
}
const invalidLocations=computed(()=>form.value?.locations.some(row=>samplingIssue(row) ||
  (locationIssue(row) && serialize(row)!==serialize(savedLocations.value.find(l=>l.id===row.id)))))
const spatialWarning=computed(()=>{
  const issue=locationIssue(location.value)
  if (issue==='outside')return samplingText('Point outside this region. Choose a new position.','采样点在所选区域外，请重新定位。')
  if (issue==='noIntersection')return samplingText('The plane misses this region. Adjust its position or normal.','截面与该区域不相交，请调整位置或法向。')
  return issue==='differentRegion' ? samplingText('Select a region from this source.','请选择当前数据源的区域。') : ''
})
watch(()=>[location.value?.id,location.value?.source_id],()=>{
  if(data.value?.sources.some(s=>s.id===location.value?.source_id))sourceId.value=location.value.source_id
})
const quantity=computed(()=>form.value?.quantities.find(q=>q.id===quantityId.value))
const section=computed(()=>props.selected?.replace('results_','') || 'fields')
const sourceTables=computed(()=>source.value?.tables || [])
const fieldTimes=computed(()=>[...new Set((source.value?.fields || []).map(f=>f.time))])
const activeTable=computed(()=>sourceTables.value.find(t=>t.id===tableId.value))
const title=computed(()=>labelById('project', 'navigation_results_'+section.value, ({fields:'Fields & Regions',locations:'Sampling Locations',quantities:'Engineering Quantities',convergence:'Convergence',scenes:'Scenes',compare:'Compare Results',logs:'Execution History & Logs'}[section.value] || uiText('results.objects'))))
const linkedTable=computed(()=>quantityTable(quantity.value,form.value?.locations || [],data.value?.sources || []))
const samplingView=computed(()=>section.value==='locations')
const samplingText=(en,zh)=>locale.value==='zh-CN'?zh:en
const samplingEditor = ref(null)
async function manualAction(kind, openAdvanced) {
  if (busy.value || !form.value) return
  openAdvanced()
  addLocation(kind)
  await nextTick()
  samplingEditor.value?.querySelector('[data-testid="post-location-settings"] input')?.focus()
}
const savedLocations=computed(()=>data.value?.plan.document.locations || [])
const inputChanged=computed(()=>props.inputRevision && data.value?.input_revision && props.inputRevision!==data.value.input_revision)
const pendingReview=computed(()=>{
  const review=locationReview.value
  if(!review?.location || review.status!=='pending' || inputChanged.value
    || review.input_revision!==data.value?.input_revision || review.document_revision!==data.value?.plan.revision)return null
  return review
})
const samplingTaskProps=computed(()=>{
  if(!samplingView.value)return {}
  const actions=[
    { id:'sampling_section', kind:'plane', label:uiText('results.addPlane') },
    { id:'sampling_point', kind:'point', label:uiText('results.addPoint') },
  ].map(action=>({
    id:action.id,
    kind:'results',
    label:action.label,
    source:'post_processing',
    prompt:samplingText(
      `OpenFOAM Workbench · ${action.kind==='plane'?'Add section':'Add point'}. If I give no location, ask me in this chat: coordinates, screenshot, model feature, or skip.`,
      `OpenFOAM Workbench · ${action.kind==='plane'?'添加截面':'添加采样点'}。如果没给位置，请先在当前聊天用可选问答：坐标、截图、模型特征或跳过。`,
    ),
    details:{location_kind:action.kind,document_revision:data.value?.plan.revision},
    disabled:!data.value || inputChanged.value,
  }))
  const quantities=data.value?.plan.document.quantities || []
  const sources=data.value?.sources || []
  const currentRows=savedLocations.value.map(row=>{
    const kind={
      plane:samplingText('Section','截面'), point:samplingText('Point','采样点'), patch:samplingText('Boundary patches','边界面'),
    }[row.kind] || row.kind
    const region=samplingText('Region','区域')+' '+(row.region || 'region0')
    const origin=samplingText('Position','位置')+' ('+(row.origin || []).join(', ')+') m'
    const normal=samplingText('Normal','法向')+' ('+(row.normal || []).join(', ')+')'
    const geometry=row.kind==='patch'?(row.patches || []).join(', '):row.kind==='plane'?origin+' · '+normal:origin
    const hasOutput=!inputChanged.value && quantities.some(q=>q.location_id===row.id && quantityTable(q,savedLocations.value,sources))
    const status=uiText(hasOutput?'results.dataAvailable':'results.intentOnly')
    const originSource=sources.find(source=>source.id===row.source_id)
    const source=originSource?.current===false?originSource.label:''
    return {id:row.id,label:row.name || row.id,inspect:true,detail:[kind,region,geometry,source,status].filter(Boolean).join(' · ')}
  })
  const templateRows=[
    {
      label:samplingText('Cross-section','截面'),
      detail:samplingText(
        'Specify a region, an origin (x, y, z) in metres, and a non-zero normal. For example, (0.1, 0, 0) and (1, 0, 0) define a YZ section. A selected planar face can also locate a section.',
        '指定区域、以米为单位的原点 (x, y, z) 和非零法向。例如，(0.1, 0, 0) 配合 (1, 0, 0) 定义一个 YZ 截面。也可以用选中的平面定位截面。',
      ),
    },
    {
      label:samplingText('Probe point','采样点'),
      detail:samplingText(
        'Specify a region and the point’s (x, y, z) coordinates in metres. Use the model to confirm depth when locating a point from a screenshot.',
        '指定区域和以米为单位的 (x, y, z) 坐标。依据截图定位时，请在模型中核对深度。',
      ),
    },
  ]
  return { title:title.value, casePath:props.casePath, actions, templateRows, currentRows, revision:data.value?.plan.revision, loading:busy.value }
})
const displayedLocation=computed(()=>{
  const inspection=inspectedSampling.value
  if(!inspection)return location.value
  if(inspection.kind==='saved')return savedLocations.value.find(row=>row.id===inspection.id)
  if(pendingReview.value?.revision===inspection.id)return pendingReview.value.location
})
function previewLocation(){
  const row=displayedLocation.value
  const status=inputChanged.value?'inputChanged':locationSourceState(row,data.value?.sources || [])
  const draft=inspectedSampling.value?inspectedSampling.value.kind==='review':dirty.value
  const source = data.value?.sources.find(s => s.id === row?.source_id)
  const sameInputs = source?.current === true && source.id.startsWith('native:') && status === 'locationIntent'
  emit('preview-location',{casePath:props.casePath,location:row?copy(row):null,visible:locationVisible.value,status,draft,sameInputs,spatialIssue:locationIssue(row)})
}
watch([displayedLocation,locationVisible,inputChanged,dirty,data],previewLocation,{deep:true})
function setLocationVisible(visible){locationVisible.value=visible;previewLocation()}
function locate(mode){setLocationVisible(true);emit('locate-location',{casePath:props.casePath,mode})}
function inspectSavedSamplingLocation(row){
  const savedLocation=savedLocations.value.find(location=>location.id===row.id)
  if(loadedPath!==props.casePath || !savedLocation)return
  inspectedSampling.value={kind:'saved',id:row.id}
  locate(savedLocation.source_id==='case' || savedLocation.source_id.startsWith('native:')?'geometry':'results')
}
function inspectPendingSamplingLocation(){
  if(loadedPath!==props.casePath || !pendingReview.value)return
  inspectedSampling.value={kind:'review',id:pendingReview.value.revision}
  locate('geometry')
}
function selectManualLocation(id){
  if(inspectionVisible.value)setLocationVisible(false)
  inspectedSampling.value=null
  locationId.value=id
}
function showManualLocation(visible){
  inspectedSampling.value=null
  setLocationVisible(visible)
}
function locateManual(mode){
  inspectedSampling.value=null
  const row=location.value
  if (!row || row.kind==='patch' || mode==='results' || (mode!=='relocate' && !locationIssue(row))) {
    locate(mode)
    return
  }
  setLocationVisible(true)
  const stamp=generation, snapshot=serialize(row), path=props.casePath, tab=props.selected
  const input=data.value.input_revision, revision=base.value
  const validSource=catalog=>{
    const source=catalog.sources.find(s=>s.id===row.source_id)
    return catalog.input_revision===input && catalog.plan.revision===revision &&
      (row.source_id==='case' || row.source_id.startsWith('native:') && source?.current===true) &&
      locationSourceState(row,catalog.sources)==='locationIntent' &&
      (source.mesh_bases?.[row.region] || '')===(row.mesh_basis || '') &&
      (!source.regions?.length || source.regions.includes(row.region || ''))
  }
  const current=()=>stamp===generation && tab===props.selected && props.casePath===path &&
    !conflict.value && !inputChanged.value && !busy.value && !inspectedSampling.value && locationVisible.value &&
    location.value===row && serialize(row)===snapshot && base.value===revision && validSource(data.value)
  if (!current()) {
    error.value=samplingText('Check the selected region and current source. Refresh and review changed inputs before locating.',
      '请核对所选区域与当前数据源。若输入已变化，请刷新并核对后重新定位。')
    return
  }
  error.value=''
  const pick={row:copy(row),revision,input,current,
    async verify(){
      const {data:catalog}=await axios.get('/api/results/catalog',{params:{case_path:path}})
      return current() && validSource(catalog)
    },
    apply(candidate){
      if(!current()) return false
      row.origin=[...candidate.origin]
      if (row.kind==='plane') row.normal=[...candidate.normal]
      return true
    }}
  emit('locate-location',{casePath:path,mode:'geometry',pick})
}
const inspectionVisible=computed(()=>inspectedSampling.value && displayedLocation.value && locationVisible.value)
function curve(){if(!linkedTable.value)return;sourceId.value=linkedTable.value.source_id;page.value='data';readTable(linkedTable.value.id,linkedTable.value.source_id,quantity.value.series)}

let generation=0,tableSequence=0,evidenceSequence=0,loadedPath='',pollTimer=null,polling=false
const key=path=>'ofw:post-processing:v1:'+encodeURIComponent(path)
const copy=v=>JSON.parse(JSON.stringify(v))
function retain(){if(!loadedPath || !form.value)return;try{if(dirty.value)sessionStorage.setItem(key(loadedPath),JSON.stringify({revision:base.value,document:form.value}));else sessionStorage.removeItem(key(loadedPath))}catch{message.value='Browser recovery is unavailable. Export the draft before leaving.'}}
watch(form,()=>{preview.value='';retain()},{deep:true,flush:'sync'})
async function load(discard=false){
  retain()
  detailsDialog.value?.close()
  const stamp=++generation,path=props.casePath,sameCase=loadedPath===props.casePath,selectedLocation=locationId.value,selectedQuantity=quantityId.value
  if(!sameCase){locationVisible.value=false;inspectedSampling.value=null;locationReview.value=null}
  tableSequence++;evidenceSequence++
  loadedPath='';data.value=null;form.value=null;table.value=null;evidence.value=null
  loadingTable.value=false;fieldTime.value='';busy.value=true;error.value='';conflict.value=false
  if(!path){busy.value=false;return}
  try{
    const {data:observed}=await axios.get('/api/results/catalog',{params:{case_path:path}})
    if(stamp!==generation)return
    data.value=observed;locationReview.value=observed.location_review || null
    base.value=observed.plan.revision;saved.value=serialize(observed.plan.document)
    let document=copy(observed.plan.document)
    try{
      const draft=discard?null:JSON.parse(sessionStorage.getItem(key(path)) || 'null')
      if(draft?.document){document=draft.document;base.value=draft.revision;conflict.value=base.value!==observed.plan.revision}
      if(discard)sessionStorage.removeItem(key(path))
    }catch{message.value='Local recovery is unreadable; saved definitions were loaded.'}
    form.value=document;loadedPath=path;emit('plan-observed',observed.plan)
    const savedSource=observed.sources.find(s=>s.id===sourceId.value)
    if(!savedSource || (savedSource.id==='case' && !savedSource.tables.length && !savedSource.fields.some(f=>!f.initial)))
      sourceId.value=observed.sources.find(s=>s.current!==false && s.times.some(t=>Number(t)>0))?.id || observed.sources.find(s=>s.times.some(t=>Number(t)>0))?.id || 'case'
    if(detailsOpen.value && detailsPage.value==='sources' && !sourcePaths(source.value || {}).length){
      sourceId.value=observed.sources.find(s=>sourcePaths(s).length)?.id || sourceId.value
    }
    locationId.value=(sameCase && document.locations.find(l=>l.id===selectedLocation)?.id) || document.locations[0]?.id || '';quantityId.value=(sameCase && document.quantities.find(q=>q.id===selectedQuantity)?.id) || ''
  }catch(e){if(stamp===generation)error.value=String(e.response?.data?.detail || e.message)}
  finally{if(stamp===generation)busy.value=false}
}
watch(()=>props.casePath,()=>load(),{immediate:true})
watch(()=>props.selected,()=>{page.value=props.selected==='results_sources'?'sources':'overview';objectsRequested.value=false;evidence.value=null;detailsDialog.value?.close()},{immediate:true})
watch(sourceId,()=>{tableId.value='';table.value=null;evidence.value=null;loadingTable.value=false;fieldTime.value='';tableSequence++;evidenceSequence++},{flush:'sync'})
async function observeSavedPlan(){
  if(polling || busy.value || !loadedPath || document.visibilityState==='hidden')return
  polling=true
  const stamp=generation,path=loadedPath,readBase=base.value
  try{
    const {data:observed}=await axios.get('/api/results/definitions',{params:{case_path:path}})
    if(stamp!==generation || path!==props.casePath || readBase!==base.value)return
    locationReview.value=observed.location_review || null
    if(data.value)data.value.metric_review=observed.metric_review
    if(observed.revision===data.value?.plan.revision && observed.input_revision===data.value?.input_revision)return
    if(dirty.value){
      data.value.plan=observed
      conflict.value=true;error.value=uiText('results.conflict')
    }
    else await load()
  }catch{}finally{polling=false}
}
onMounted(()=>{pollTimer=setInterval(observeSavedPlan,5000)})
watch(()=>props.inputRevision,(value,previous)=>{
  if(!previous || value===previous || !loadedPath)return
  preview.value=''
  if(dirty.value){conflict.value=true;error.value=uiText('results.conflict')}
  else if(!busy.value)void load()
})
onBeforeUnmount(()=>{clearInterval(pollTimer);retain();generation++;tableSequence++;evidenceSequence++;emit('preview-location',{casePath:props.casePath,location:null})})
async function readTable(id=tableId.value,from=sourceId.value,column=''){
  const stamp=generation,seq=++tableSequence
  tableId.value=id;table.value=null;loadingTable.value=true;error.value=''
  try{
    const {data:observed}=await axios.get('/api/results/table',{params:{case_path:props.casePath,source_id:from,table_id:id}})
    if(stamp!==generation || seq!==tableSequence)return
    if(column && !observed.series.some(s=>s.name===column)){
      error.value='The linked native column is not available in this bounded output. Review the saved definition.'
      return
    }
    table.value=observed;curveSeries.value=column || observed.series[0]?.name || ''
  }catch(e){if(stamp===generation && seq===tableSequence)error.value=String(e.response?.data?.detail || e.message)}
  finally{if(stamp===generation && seq===tableSequence)loadingTable.value=false}
}
async function inspect(path){const stamp=generation,seq=++evidenceSequence;evidence.value=null;openProperties();detailsPage.value='sources';error.value='';try{const r=await axios.get('/api/results/evidence',{params:{case_path:props.casePath,source_id:sourceId.value,path}});if(stamp===generation && seq===evidenceSequence)evidence.value=r.data}catch(e){if(stamp===generation && seq===evidenceSequence)error.value=String(e.response?.data?.detail || e.message)}}
function newId(prefix){return prefix+'_'+crypto.randomUUID().replaceAll('-','').slice(0,12)}
function addLocation(kind='plane'){
  if(form.value.locations.length>=100){error.value=uiText('results.objectsLimit');return}
  const patch=source.value?.patches[0],region=patch?.region || source.value?.regions[0] || '',id=newId('location')
  const row={id,name:uiText(kind==='point'?'results.newPoint':'results.newPlane'),kind,source_id:sourceId.value,region,patches:[],origin:kind==='plane'?['',0,0]:['','',''],normal:[1,0,0],mesh_basis:source.value?.mesh_bases?.[region] || ''}
  form.value.locations.push(row);selectManualLocation(id);quantityId.value='';page.value='overview';locationVisible.value=true
}
function addQuantity(){
  if(form.value.quantities.length>=100){error.value=uiText('results.objectsLimit');return}
  const t=page.value==='data'?activeTable.value:null,id=newId('quantity')
  form.value.quantities.push({id,name:t?.name || uiText('results.newQuantity'),location_id:t?'':locationId.value,field:'',operation:'',unit:'',table_id:t?.id || '',series:t && table.value?curveSeries.value:'',native_object:t?.native_object || '',notes:''})
  quantityId.value=id;page.value='overview';objectsRequested.value=true
}

function removeLocation(){const id=locationId.value;form.value.locations=form.value.locations.filter(l=>l.id!==id);for(const row of [...form.value.quantities,...form.value.scenes])if(row.location_id===id)row.location_id='';selectManualLocation(form.value.locations[0]?.id || '')}
function removeQuantity(){
  const id=quantityId.value
  if(form.value.quantities.some(q=>q.expression && [q.expression.left,q.expression.right].includes(id)) || form.value.criteria?.some(c=>c.quantity_id===id)){
    error.value=samplingText('Change the referencing formula or criterion first.','请先修改引用此量的公式或判据。')
    return
  }
  form.value.quantities=form.value.quantities.filter(q=>q.id!==id);for(const row of form.value.scenes)if(row.quantity_id===id)row.quantity_id='';quantityId.value=form.value.quantities[0]?.id || ''}
function exportDraft(){const link=document.createElement('a'),url=URL.createObjectURL(new Blob([JSON.stringify({revision:base.value,document:form.value},null,2)],{type:'application/json'}));link.href=url;link.download='post-processing-draft.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
async function save(isPreview){if(busy.value || conflict.value)return;const stamp=generation,document=copy(form.value),snapshot=serialize(document);if(!isPreview && preview.value!==snapshot){error.value='Preview these exact definitions before saving.';return}busy.value=true;error.value='';try{const r=await axios.put('/api/results/definitions',{case_path:props.casePath,expected_revision:base.value,input_revision:data.value.input_revision,document,preview:isPreview});if(stamp!==generation)return;if(isPreview){
    if(serialize(form.value)!==snapshot)return
    metricPreview.value=r.data.observations
    preview.value=snapshot
    message.value=uiText('results.previewSaved')
  }else{
    data.value.observations=r.data.observations
    data.value.metric_review=null
    base.value=r.data.revision;saved.value=serialize(r.data.document);data.value.plan=r.data;if(serialize(form.value)===snapshot){form.value=copy(r.data.document);if(section.value!=='quantities')quantityId.value=''};preview.value='';retain();emit('plan-observed',r.data);message.value=uiText('results.definitionsSaved')}}
catch(e){if(stamp===generation){conflict.value=e.response?.status===409;error.value=String(typeof e.response?.data?.detail==='string'?e.response.data.detail:e.response?.data?.detail?.[0]?.msg || e.message)}}finally{if(stamp===generation)busy.value=false}}
function ask(event){emit('reference',{casePath:props.casePath,sourceElement:event.currentTarget,reference:{kind:'results',id:'post_processing',label:title.value,source:'Native results and saved definitions',details:{source_id:sourceId.value,source_current:source.value?.current,section:section.value,document_revision:base.value,quantity:quantity.value || null,location:location.value || null,table:activeTable.value || null,scope:'Review observed native evidence. Saved definitions are intent; native changes and execution require their existing reviewed actions.'}}})}
const fieldGroups = computed(() => {
  const groups = new Map()
  const time = fieldTime.value || fieldTimes.value.at(-1)
  for (const field of source.value?.fields || []) {
    if (field.time !== time) continue
    const region = field.region || 'region0'
    if (!groups.has(region)) groups.set(region, [])
    groups.get(region).push(field)
  }
  return [...groups].map(([region, fields]) => ({ region, fields }))
})
const multiRegion = computed(() => new Set(source.value?.fields.map(field => field.region || 'region0')).size > 1)
function fieldLabel(field) {
  return [field.name + ' ' + (field.region || 'region0'), field.class,
    uiText(field.initial ? 'results.initial' : 'results.written'), field.dimensions, field.path].filter(Boolean).join(' · ')
}
function timeLabel(value) {
  return value + (Number(value) === 0 ? ' · ' + uiText('results.initial') : '')
}
function syncScenePlan(plan){
  if(!form.value || loadedPath!==props.casePath)return
  const previous=JSON.parse(saved.value)
  const inputs=document=>({locations:document.locations,quantities:document.quantities,criteria:document.criteria||[]})
  const localInputs=serialize(inputs(form.value))!==serialize(inputs(previous))
  if(serialize(form.value.scenes)!==serialize(previous.scenes) || (localInputs && serialize(inputs(plan.document))!==serialize(inputs(previous)))){
    data.value.plan=plan
    conflict.value=true;error.value='Scene definitions changed while local references were edited. Export the draft before replacing it.';return
  }
  base.value=plan.revision;saved.value=serialize(plan.document)
  data.value.plan=plan;data.value.input_revision=plan.input_revision
  if(localInputs)form.value.scenes=copy(plan.document.scenes)
  else form.value=copy(plan.document)
  retain()
}
defineExpose({syncScenePlan,openProperties,setLocationVisible})
</script>
<template>
<section class="results-properties" data-testid="results-properties" data-local-plan>
  <SavedGoals v-if="section==='quantities'" :key="casePath" :path="casePath" :revision="inputRevision"/>
  <p v-if="samplingView && error" class="result-error" role="alert">{{ error }}</p>
  <component :is="samplingView ? GuidedTaskPanel : 'div'" v-bind="samplingTaskProps"
    @reference="emit('reference', $event)" @inspect="inspectSavedSamplingLocation">
  <template #action="{action,request,openAdvanced}">
    <span class="sampling-action">
      <button type="button" :disabled="action.disabled || busy" @click="manualAction(action.details.location_kind,openAdvanced)">{{ action.label }}</button>
      <button type="button" :data-testid="'guided-'+action.id" :disabled="action.disabled"
        :title="uiText('project.askCodex')+' · '+action.label" :aria-label="uiText('project.askCodex')+' · '+action.label"
        @click="request(action,$event)"><Sparkles :size="14" aria-hidden="true"/></button>
    </span>
  </template>
  <template #pending>
    <button v-if="pendingReview && !(inspectionVisible && inspectedSampling.kind==='review')"
      type="button" data-testid="sampling-codex-preview" @click="inspectPendingSamplingLocation">
      {{ samplingText('Preview Codex draft', '预览 Codex 草稿') }}
    </button>
    <button v-if="inspectionVisible" type="button" @click="setLocationVisible(false)">
      {{ samplingText('Hide preview', '隐藏预览') }}
    </button>
  </template>
  <div ref="samplingEditor" class="result-panel-content" :data-testid="samplingView ? 'sampling-location-editor' : undefined">
  <div class="result-toolbar subject-tools"><strong :title="title">{{title}}</strong><SectionHelp v-if="section==='convergence'" :label="title" :summary="uiText('project.helpConvergence')" :details="[uiText('results.convergenceHelp')]" /><button type="button" :disabled="busy" :aria-label="uiText('common.refresh')" :title="uiText('common.refresh')" @click="load()"><RefreshCw :size="14" aria-hidden="true"/></button>
    <button type="button" @click="openProperties()">{{ uiText('results.properties') }}</button>
  </div>
  <p v-if="!samplingView && error" class="result-error" role="alert">{{error}}</p><p v-if="busy" role="status">{{ uiText('results.reading') }}</p>
  <template v-if="data && form">
    <label v-if="!objectMode && data.sources.length>1" class="result-label">{{ uiText('results.source') }}<select v-model="sourceId"><option v-for="s in data.sources" :key="s.id" :value="s.id">{{s.id==='case'&&s.label==='Saved Case'?samplingText('Saved Case','已保存算例'):s.label}}{{s.current===false?samplingText(' · historical inputs',' · 历史输入'):''}}</option></select></label>
    <PropertyNotice v-if="(!objectMode || page==='data') && source?.current===false">{{ uiText('results.historical') }}</PropertyNotice>
    <div class="result-toolbar">
      <button v-if="page==='overview'" type="button" @click="page='data'">{{uiText('results.viewData')}}</button>
      <button v-if="page!=='overview'" type="button" @click="page='overview'">{{uiText(objectMode?'results.backObjects':'results.backOverview')}}</button>
    </div>
    <div id="post-processing-panel">
    <MetricEditor v-if="convergenceView && page==='overview'" v-bind="metricProps" rule @output="page='data'" @reference="emit('reference',$event)" />
    <PostProcessingObjects v-if="page==='overview' && objectMode && (!convergenceView || quantityId)" :section="section" :document="form" :sources="data.sources" :dirty="dirty"
      :location-id="locationId" v-model:quantity-id="quantityId" :visible="!inspectedSampling && locationVisible"
      @update:location-id="selectManualLocation" @update:visible="showManualLocation"
      @add-quantity="addQuantity" @remove-location="removeLocation" @remove-quantity="removeQuantity" @locate="locateManual" @curve="curve">
      <template #metric>
        <MetricEditor v-if="section==='quantities' && quantity" v-bind="metricProps" :quantity="quantity" @select="quantityId=$event" @reference="emit('reference',$event)" />
      </template>
      <template #sampling-warning><p v-if="spatialWarning" role="alert">{{spatialWarning}}</p></template>
      <template #section>
        <SectionVelocity v-if="location?.kind==='plane' && !dirty && !conflict && !inputChanged"
          :key="[casePath,base,data.input_revision,location.id].join(':')" :case-path="casePath"
          :revision="base" :input-revision="data.input_revision" :location-id="location.id"/>
      </template>
    </PostProcessingObjects>
    <template v-else-if="page==='overview' && source">
      <template v-if="section==='fields'">
        <PropertyNotice v-if="!source.fields.some(f=>!f.initial)">{{ uiText('results.noFields') }}</PropertyNotice>
        <label v-if="fieldTimes.length > 1" class="field-time">{{ uiText('results.fieldTime') }}
          <select v-model="fieldTime">
            <option value="">{{ uiText('results.latest') }} · {{ timeLabel(fieldTimes.at(-1)) }}</option>
            <option v-for="time in fieldTimes" :key="time" :value="time">{{ timeLabel(time) }}</option>
          </select>
        </label>
        <div v-else-if="fieldTimes.length" class="field-time">{{ uiText('results.fieldTime') }} · {{ timeLabel(fieldTimes[0]) }}</div>
        <div v-for="group in fieldGroups" :key="group.region" class="field-group" role="group" :aria-label="group.region">
          <h4 v-if="multiRegion">{{ group.region }}</h4>
          <button v-for="f in group.fields" :key="f.path" type="button" class="field-row"
                  :aria-label="fieldLabel(f)" :title="fieldLabel(f)" aria-haspopup="dialog" @click="inspect(f.path)">
            {{ f.name }}
            <span v-if="f.class.startsWith('surface')" class="surface-field">{{ uiText('results.faceField') }}</span>
          </button>
        </div>
      </template>
      <template v-else-if="section==='logs' || section==='convergence'">
        <button v-for="log in source.logs" :key="log" type="button" class="result-item" @click="inspect(log)" @dblclick="inspect(log)">{{log.replace(/^log\./,'')}}</button>
        <PropertyNotice v-if="!source.logs.length">{{ uiText('results.noLogs') }}</PropertyNotice>
      </template>
    </template>
    <template v-else-if="page==='data'">
      <label class="result-label">{{ uiText('results.output') }}<select v-model="tableId" @change="readTable()"><option value="">{{ uiText('results.selectTable') }}</option><option v-for="t in sourceTables" :key="t.id" :value="t.id">{{t.name}} · {{t.file}}</option></select></label>
      <p v-if="!sourceTables.length">{{ uiText('results.noTables') }}</p><p v-if="loadingTable" role="status">{{ uiText('results.readingSamples') }}</p>
      <template v-if="table"><ResultCurve v-model:series-name="curveSeries" :series="table.series" :axis="table.axis"/><PropertyNotice>{{table.unit}}. {{table.tail_only?'Only the bounded tail is displayed.':''}} {{table.omitted_or_invalid_rows?'Some rows could not be interpreted.':''}}</PropertyNotice><button type="button" @click="addQuantity">{{ uiText('results.nameOutput') }}</button><button type="button" @click="inspect(table.table.path)">{{ uiText('results.nativeSource') }}</button></template>
      <PropertyNotice v-if="table?.head_only">{{ uiText('results.prefix') }}</PropertyNotice>
      <PropertyNotice v-if="table?.omitted_series">{{table.omitted_series}} additional series omitted from this bounded view.</PropertyNotice>
    </template>

    </div>
    <footer v-if="objectMode || convergenceView" class="result-actions"><button type="button" :disabled="busy || conflict || !dirty || invalidLocations" @click="save(true)">{{ uiText('results.preview') }}</button><button type="button" :disabled="busy || conflict || !dirty || invalidLocations || preview!==serialize(form)" @click="save(false)">{{ uiText('results.save') }}</button><button type="button" :title="uiText('common.exportDraft')" :aria-label="uiText('common.exportDraft')" @click="exportDraft"><Download :size="14" aria-hidden="true"/><span>{{ uiText('common.exportDraft') }}</span></button>
      <button v-if="!convergenceView && section!=='quantities'" type="button" :title="uiText('project.askCodex')" :aria-label="uiText('project.askCodex')" @click="ask"><Sparkles :size="14" aria-hidden="true"/><span>{{ uiText('project.askCodex') }}</span></button>
    </footer>
    <p v-if="objectMode || convergenceView" role="status">{{uiText(dirty?'results.unsavedDefinitions':'results.savedDefinitions')}} {{message}}</p><div v-if="conflict" class="result-error">{{ uiText('results.conflict') }}<button type="button" @click="load(true)">{{ uiText('results.replace') }}</button></div>
  </template>
  </div>
  </component>
  <SettingsPage ref="detailsDialog" @close="detailsOpen=!!detailsDialog?.open" class="result-properties-dialog" :aria-label="title+' · '+uiText('results.properties')">
    <div class="result-toolbar"><strong>{{title}} · {{ uiText('results.properties') }}</strong><button type="button" @click="detailsDialog.close()">{{ uiText('common.close') }}</button></div>
    <p v-if="error" class="result-error" role="alert">{{error}}</p>
    <p v-if="busy" role="status">{{ uiText('results.reading') }}</p>
    <template v-if="detailsOpen && data && source">
      <label class="result-label">{{ uiText('results.source') }}<select v-model="sourceId"><option v-for="s in data.sources" :key="s.id" :value="s.id">{{s.id==='case'&&s.label==='Saved Case'?samplingText('Saved Case','已保存算例'):s.label}}{{s.current===false?samplingText(' · historical inputs',' · 历史输入'):''}}</option></select></label>
      <PropertyTabs v-model="detailsPage" :items="detailPages" id="post-processing" panel-id="result-detail-panel" :label="uiText('results.pages')"/>
      <div id="result-detail-panel" role="tabpanel" :aria-labelledby="`post-processing-tab-${detailsPage}`">
        <PropertyNotice v-if="source.current===false">{{ uiText('results.historical') }}</PropertyNotice>
          <PropertyNotice v-else-if="source.provenance">{{source.provenance==='Input-to-output provenance unverified'?uiText('results.provenanceUnknown'):source.provenance}}</PropertyNotice>
        <template v-if="detailsPage==='overview'">
          <ResultSectionOverview v-model:time="fieldTime" :section="section" :source="source" :sources="data.sources" :form="form"
            :dirty="dirty" :input-changed="Boolean(inputChanged)" @inspect="inspect"/>
      <PropertyGroup :title="uiText('results.data')">
        <PropertyRow :label="uiText('run.application')" :model-value="source.application || 'Not prepared'" />
        <PropertyRow :label="uiText('results.savedTimes')" :model-value="source.times.length>8?`${source.times.length} directories · ${source.times[0]} → ${source.times.at(-1)}`:source.times.join(', ') || 'No written fields'" />
        <PropertyRow :label="uiText('results.regions')" :model-value="source.regions.map(r=>r || 'region0').join(', ') || 'Not observed'" />
      </PropertyGroup>
      <details v-if="section!=='quantities'" class="result-details"><summary>{{ uiText('results.observedObjects') }} · {{source.objects.length}}</summary><button v-for="o in source.objects" :key="o.id" type="button" class="result-item" @click="inspect(o.source)"><strong>{{o.name}}</strong><span>{{o.type}} · {{o.operation || o.fields}} · {{o.enabled?'Enabled':'Disabled'}}</span></button><p v-if="!source.objects.length">{{ uiText('results.noDefinitions') }}</p></details>
      <PropertyNotice v-if="source.unresolved.length">{{ uiText('results.unresolved') }}</PropertyNotice>
      <PropertyNotice v-if="source.truncated">{{ uiText('results.inventoryBounded') }}</PropertyNotice>
        </template>
    <template v-else-if="detailsPage==='sources'"><pre v-if="evidence" class="result-evidence">{{ evidence.path + '\n' + evidence.text }}</pre><p v-else>{{ uiText('results.inspectHelp') }}</p><details open class="result-details"><summary>{{ uiText('results.sources') }}</summary><button v-for="path in sourcePaths(source)" :key="path" type="button" class="result-item" @click="inspect(path)">{{path}}</button></details></template>
      </div>
    </template>
  </SettingsPage>
</section>
</template>
<style scoped>
.sampling-action {display:inline-flex}
.sampling-action button {display:inline-flex;align-items:center;padding:4px 7px;border:1px solid #c6d6f5;color:#1e4b95;background:#f4f7ff;min-height:28px}
.sampling-action button:disabled {opacity:.5}
.sampling-action button:first-child {border-radius:4px 0 0 4px}
.sampling-action button:last-child {border-left:0;border-radius:0 4px 4px 0}
.sampling-action button:is(:hover,:focus-visible) {background:#eff6ff}
.field-time { display:flex; flex-wrap:wrap; align-items:center; gap:6px; font-size:12px; color:#475569; margin-bottom:6px }
.results-properties .field-time select { width:auto; padding:3px 6px }
.field-group h4 { padding:3px 8px; background:#f1f5f9; color:#475569; font-size:12px; font-weight:600; overflow-wrap:anywhere }
.results-properties .field-row { display:flex; align-items:center; gap:8px; width:100%; min-height:30px; text-align:start;
  font:13px/18px ui-monospace,monospace; color:#1e3a5f; padding:4px 8px; border:0; border-radius:0;
  border-bottom:1px solid #e2e8f0; overflow-wrap:anywhere }
.results-properties .field-row:is(:hover,:focus-visible) { background:#eff6ff; color:#1d4ed8 }
.surface-field { color:#475569; font:11px/1.3 system-ui,sans-serif; margin-inline-start:auto }
.result-panel-content{display:grid;gap:10px;min-width:0}
.results-properties{display:grid;gap:10px;min-width:0}.result-toolbar,.result-actions{display:flex;gap:6px;align-items:center;flex-wrap:wrap}.result-toolbar strong{font-weight:500;margin-right:auto}.results-properties button{font:inherit;padding:5px 8px;background:white;border:1px solid #cbd5e1;border-radius:3px;color:#2456a0}.results-properties button:disabled{color:#94a3b8;cursor:default}.result-properties-dialog{width:min(720px,calc(100vw - 32px));max-height:calc(100vh - 48px);padding:18px;border:1px solid #cbd5e1;border-radius:6px;overflow:auto}.result-properties-dialog::backdrop{background:#0f172a55}.result-properties-dialog .property-tabs{margin:12px 0}.result-label{display:grid;gap:5px;font-weight:500;margin:8px 0}.results-properties select{font:inherit;font-weight:400;background:white;border:1px solid #cbd5e1;padding:5px;max-width:100%;width:100%}.result-item{display:grid!important;gap:3px;text-align:left;width:100%;margin:5px 0;overflow-wrap:anywhere}.result-item strong{font-weight:500}.result-item span{font-size:11px;color:#64748b}.result-details{margin:12px 0}.result-details summary{font-weight:500;margin:8px 0;cursor:pointer}.result-error{color:#9f1239;overflow-wrap:anywhere}.result-evidence{white-space:pre-wrap;overflow-wrap:anywhere;font:11px/1.5 ui-monospace,monospace;background:#0f172a;color:#e2e8f0;padding:10px;max-height:450px;overflow:auto}.result-actions{padding-top:10px;border-top:1px solid #e2e8f0}p{font-size:11px;color:#52647a;overflow-wrap:anywhere}
.result-panel-content,.results-properties {container-type:inline-size}
.result-actions button {display:inline-flex;gap:4px;align-items:center}
@container (max-width:290px){
  .subject-tools strong { display:none }
  .subject-tools {gap:4px; flex-wrap:nowrap}
  .result-actions button span {display:none}
  .result-actions {gap:4px}
  .result-actions button { padding:4px 6px; min-height:26px }
  .result-toolbar button {padding:3px 6px}
  .results-properties :deep(.guided-actions button),.results-properties :deep(.guided-documents button){padding-inline:5px;gap:3px}
  .results-properties :deep(.guided-documents button svg){display:none}
}
</style>

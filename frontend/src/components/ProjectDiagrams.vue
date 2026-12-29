<script setup>
import SectionHelp from './SectionHelp.vue'
import { uiText } from '../i18n/index.js'
import { computed, inject, onBeforeUnmount, ref, watch } from 'vue'
import axios from 'axios'
import { interactionReference } from '../utils/interactionReferences.js'
import { compactSuggestionReference, requestSuggestionAnnotation, suggestionAnnotationContext } from '../lib/suggestionAnnotation.js'

const props=defineProps({casePath:{type:String,default:''},saved:{type:Object,default:null},active:{type:Boolean,default:true},createRequest:{type:Function,default:null},contextRevision:{type:String,default:''}})
const delivery=ref(null),busy=ref(false),error=ref(''),reviewer=ref(''),reference=ref(''),referenceReady=ref(false),transport=ref('')
let generation=0,session
const captureFigures = inject('captureDocumentFigures', null)
const plane = ref('xy'), source = ref('geometry')
const labels={waiting_geometry:'Waiting for geometry',not_generated:'Not generated',needs_review:'Review needed',reviewed:'Reviewed',stale:'Update needed'}
const savedScope=computed(()=>props.saved?.case_id && props.saved.case_path===props.casePath)
const generated=computed(()=>delivery.value?.bundle && delivery.value.views.every(view=>['needs_review','reviewed'].includes(view.status)))
const ready=computed(()=>savedScope.value && delivery.value?.views.every(view=>view.status!=='waiting_geometry'))
const failureText=failure=>typeof failure.response?.data?.detail==='string'?failure.response.data.detail:failure.response?.data?.detail?.message || failure.message
const artifact=name=>'/api/case/diagrams/artifact?'+new URLSearchParams({case_path:props.casePath,name})
async function load() {
  const token=++generation,path=props.casePath
  if(!props.active || !path)return
  busy.value=true;error.value='';delivery.value=null;reference.value='';referenceReady.value=false;session=null
  try { const {data}=await axios.get('/api/case/diagrams',{params:{case_path:path}});if(token===generation){delivery.value=data;if(data.capture_recipe){source.value=data.capture_recipe.source || 'geometry';plane.value=data.capture_recipe.plane || 'xy'}} }
  catch(failure){if(token===generation)error.value=failureText(failure)}
  finally{if(token===generation)busy.value=false}
}
watch([()=>props.casePath,()=>props.active,()=>props.saved?.revision,()=>props.contextRevision],load,{immediate:true})
onBeforeUnmount(()=>{generation++})
async function command(mode) {
  if(!savedScope.value || !delivery.value || busy.value)return
  const token=generation,path=props.casePath
  busy.value=true;error.value=''
  try {
    const {data}=await axios.post('/api/case/diagrams',{case_path:path,expected_revision:props.saved.revision,
      command:{mode,document_revision:delivery.value.document_revision,reviewer:mode==='review'?reviewer.value:'',allow_envelope:mode==='generate'}})
    if(token===generation)delivery.value=data.documentation
  }catch(failure){if(token===generation)error.value=failureText(failure)}
  finally{if(token===generation)busy.value=false}
}
async function generateRendered() {
  if (!ready.value || busy.value || !captureFigures) return
  const token = generation, path = props.casePath, revision = props.saved.revision
  busy.value = true; error.value = ''
  try {
    const { data: schematic } = await axios.get('/api/case/schematic', { params: { case_path: path } })
    if (token !== generation) return
    const captures = await captureFigures({ casePath: path, expectedRevision: revision, schematic, plane: plane.value, source: source.value,
      sourceBasis: Object.fromEntries(delivery.value.views.map(view => [view.id, view.source_basis])) })
    if (token !== generation) return
    const { data } = await axios.post('/api/case/diagrams', { case_path: path, expected_revision: revision,
      command: { mode: 'generate', document_revision: delivery.value.document_revision, captures } })
    if (token === generation) delivery.value = data.documentation
  } catch (failure) { if (token === generation) error.value = failureText(failure) }
  finally { if (token === generation) busy.value = false }
}
async function persist(selected) {
  const token=generation;busy.value=true;error.value=''
  try {
    await props.createRequest(selected.target,selected.context.initialComment,selected.id,
      {preparedPayload:selected.payload,onPreparedPayload:value=>{selected.payload=value}})
    if(token===generation && session===selected)referenceReady.value=true
  }catch(failure){if(token===generation)error.value=failureText(failure)}
  finally{if(token===generation)busy.value=false}
}
function ask(event) {
  if(!savedScope.value || !props.createRequest || busy.value)return
  const target=interactionReference({kind:'parameter',id:'project_diagrams',label:'Project diagrams',source:'Simulation Plan',details:{deliverables:delivery.value?.views}},
    {caseName:props.casePath.split('/').at(-1),geometry:{case_path:props.casePath}},props.saved)
  const id=crypto.randomUUID(),context=suggestionAnnotationContext(target,id)
  session={id,context,target};reference.value=compactSuggestionReference(target,id);referenceReady.value=false
  transport.value=requestSuggestionAnnotation(event.currentTarget,context).status
  void persist(session)
}
async function copy() {
  try{await navigator.clipboard.writeText(reference.value);transport.value='copied'}
  catch{transport.value='manual_copy'}
}
</script>

<template>
  <section v-if="casePath" data-local-plan aria-label="Project diagram deliverables" class="project-diagrams" data-testid="project-diagrams">
    <header><div class="flex items-center gap-1"><h3>Project diagrams</h3><SectionHelp :label="uiText('project.helpDiagramsTitle')" :summary="uiText('project.helpDiagrams')" :details="[uiText('project.helpDiagramsDetail')]" /></div><button type="button" :disabled="busy" @click="load">Refresh status</button></header>
    <p v-if="!delivery && busy" role="status">Loading diagram tasks…</p>
    <ul v-if="delivery"><li v-for="view in delivery.views" :key="view.id"><span><strong>{{ view.title }}</strong><small>{{ view.purpose }}</small></span><span :class="['diagram-state',view.status]">{{ labels[view.status] || view.status }}</span></li></ul>

    <p v-if="delivery?.capture_recipe?.status==='waiting_for_surfaces'" role="status" class="diagram-note">Waiting for surfaces: no saved geometry preview or existing mesh is available. Envelope drafts remain approximate.</p>
    <p v-if="!savedScope" class="diagram-note" role="status">Waiting for this Case's saved identity. Reopen the Case if the connection is unavailable.</p>
    <div class="diagram-actions">
      <label>Source <select v-model="source" :disabled="busy"><option value="geometry">Geometry</option><option value="mesh">Mesh surface</option></select></label>
      <label>Plan view <select v-model="plane" :disabled="busy"><option value="xy">XY · top</option><option value="xz">XZ · front</option><option value="yz">YZ · side</option></select></label>
      <button type="button" :disabled="busy || !ready || !captureFigures" @click="generateRendered">Generate from real surfaces</button>
      <button type="button" :disabled="busy || !savedScope || !createRequest" @click="ask">Generate in Codex</button>
      <button type="button" :disabled="busy || !ready" @click="command('generate')">Generate envelope draft</button>
      <a v-if="delivery?.bundle" :href="artifact('source.drawio')">Editable draw.io source</a>
      <a v-if="delivery?.bundle" :href="artifact('engineering_plan.svg')">Engineering SVG</a>
      <a v-if="delivery?.bundle" :href="artifact('spatial_overview.svg')">Spatial SVG</a>
    </div>

    <div v-if="reference" class="diagram-reference">
      <p v-if="referenceReady" role="status">{{ transport==='accepted'?'Browser annotation opened; submit it in Codex.':transport==='copied'?'Reference copied; paste it into Codex.':'Copy this prepared reference into Codex.' }}</p>
      <p v-else role="status">Preparing exact Case reference…</p>
      <code>{{ reference }}</code><button v-if="referenceReady" type="button" @click="copy">Copy diagram reference</button>
      <button v-if="error && !referenceReady" type="button" @click="persist(session)">Retry reference</button>
    </div>
    <details v-if="generated"><summary>Record document review</summary><label>Reviewer<input v-model="reviewer" maxlength="160" placeholder="Name of the person who reviewed both figures" /></label><button type="button" :disabled="busy || !reviewer.trim()" @click="command('review')">Mark diagrams reviewed</button><small v-if="delivery?.review">Recorded reviewer: {{ delivery.review.reviewer }}</small></details>
    <p v-if="error" role="alert" class="diagram-error">{{ error }}</p>
  </section>
</template>

<style scoped>
.project-diagrams{margin:16px 0;padding:12px;border:1px solid #d4deea;border-radius:5px;background:#fff;color:#26364a;font-size:12px}.project-diagrams header{display:flex;justify-content:space-between;gap:10px;align-items:center}.project-diagrams h3{font-size:14px;font-weight:600}.project-diagrams ul{list-style:none;margin:10px 0;padding:0}.project-diagrams li{display:flex;gap:10px;align-items:center;justify-content:space-between;border-top:1px solid #e4eaf1;padding:9px 0}.project-diagrams strong{font-weight:600}.project-diagrams small{display:block;color:#64748b;font-size:11px;margin-top:3px}.diagram-state{white-space:nowrap;color:#64748b}.diagram-state.stale,.diagram-state.needs_review{color:#96630c}.diagram-state.reviewed{color:#18714f}.diagram-note{font-size:11px;line-height:1.5;color:#64748b}.project-diagrams button{border:1px solid #c8d4e2;background:#fff;padding:5px 8px;border-radius:4px;font-size:11px;white-space:nowrap}.project-diagrams button:disabled{opacity:.45}.diagram-actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}.project-diagrams a{font-size:11px;color:#275dc4}.project-diagrams details{margin-top:12px}.project-diagrams label{display:flex;flex-direction:column;gap:6px;margin:10px 0}.project-diagrams input{font-size:13px;padding:6px;border:1px solid #c8d4e2;border-radius:4px;min-width:0;width:100%}.diagram-reference{margin-top:12px}.diagram-reference code{display:block;white-space:normal;overflow-wrap:anywhere;margin-bottom:8px;font-size:11px}.diagram-error{color:#a13f37;margin-top:9px;overflow-wrap:anywhere}@media(max-width:380px){.project-diagrams li{align-items:flex-start;flex-direction:column}.project-diagrams header{flex-wrap:wrap}}
</style>

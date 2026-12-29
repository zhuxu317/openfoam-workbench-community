import {computed,onBeforeUnmount,reactive,watch} from 'vue'
import axios from 'axios'
export const systemJson=value=>JSON.stringify(value,(_,v)=>v && typeof v==='object' && !Array.isArray(v)?Object.fromEntries(Object.entries(v).sort(([a],[b])=>a.localeCompare(b))):v)
export const copySystem=value=>JSON.parse(JSON.stringify(value))
export const emptySystems=()=>({schema_version:1,hidden_systems:[],plugins:[],instances:[],links:[],positions:{},artifacts:[],solver_bindings:{}})
const normalizeSystems=document=>({...emptySystems(),...copySystem(document)})
export const systemLinkTouches=(link,id)=>[link.source,link.target].some(port=>port.startsWith(id+':') || port.startsWith(id+'-'))
export function systemError(error){const value=error.response?.data?.detail;return typeof value==='string'?value:Array.isArray(value)?value.map(v=>v.msg).join('; '):value?.message || error.message || 'System operation failed'}
export function downloadSystemJson(value,name){const url=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
export function customManifest(name='Custom Geometry',software=''){
  return {schema_version:1,id:'local.geometry',version:'1.0.0',name,description:'Exchange geometry with an external tool.',category:'geometry',icon:'geometry',adapter:'file_exchange',software,min_workbench:'0.11.9',
    ports:[{id:'source',label:'Source geometry',direction:'in',data_type:'geometry'},{id:'geometry',label:'Exported geometry',direction:'out',data_type:'geometry'}],parameters:[],agent_notes:'Inspect the exchange request. Operate the installed external software, export a neutral geometry file and return it. Native files remain authoritative.',license:''}
}
export function externalCadSystem() {
  const manifest = customManifest('External CAD')
  manifest.id = 'workbench.external-cad'
  manifest.parameters = [{ name: 'cad_tool', label: 'CAD software', kind: 'string' }]
  manifest.agent_notes = 'Use the CAD software selected for this instance on the user’s desktop. Verify the host and available interface, preserve the native model and register a neutral export with its units for geometry and boundary review in Workbench.'
  return { manifest, origin: 'Workbench', commit: '' }
}
export function registeredToolSystem(profile) {
  const mesh = profile.product === 'fluent'
  const manifest = customManifest(mesh ? 'Fluent Meshing' : 'FreeCAD', mesh ? 'Ansys Fluent Meshing' : 'FreeCAD')
  manifest.id = mesh ? 'workbench.fluent-meshing' : 'workbench.freecad'
  manifest.icon = mesh ? 'mesh' : 'geometry'
  manifest.category = 'tools'
  manifest.description = mesh ? 'Register and validate a Fluent ASCII mesh.' : 'Review STEP exports from a registered FreeCAD host.'
  manifest.parameters = [{ name: 'tool_profile', label: 'Registered tool', kind: 'string' }]
  if (mesh) manifest.ports = [
    { id: 'source', label: 'Source geometry', direction: 'in', data_type: 'geometry' },
    { id: 'mesh', label: 'Fluent mesh', direction: 'out', data_type: 'mesh' },
  ]
  return { manifest, origin: 'Workbench', commit: '' }
}

export function solverPlanSystem() {
  return {
    origin: 'Workbench',
    commit: '',
    manifest: {
      schema_version: 1, id: 'workbench.solver-plan', version: '1.0.0', name: 'Solver plan',
      description: 'A solver choice for project planning. Open a matching Case to configure or run the solver.',
      category: 'solvers', icon: 'analysis', adapter: 'file_exchange',
      ports: [
        { id: 'geometry', label: 'Geometry', direction: 'in', data_type: 'geometry' },
        { id: 'results', label: 'Results', direction: 'out', data_type: 'results' },
      ],
      parameters: [
        { name: 'application', label: 'Solver', kind: 'string' },
        { name: 'runtime', label: 'Observed runtime', kind: 'string' },
      ],
    },
  }
}
export function useCustomSystems(casePath,client=axios){
  const state=reactive({path:'',document:emptySystems(),saved:'',revision:'',inputRevision:'',artifactStates:{},surfaceLoads:null,busy:false,error:'',message:'',conflict:false,ready:false,undoRemoval:null})
  let generation=0, surfaceObservation=0
  const key=path=>'ofw:systems:v1:'+encodeURIComponent(path)
  const dirty=computed(()=>state.ready && systemJson(state.document)!==state.saved)
  const canUndoRemove=computed(()=>Boolean(state.undoRemoval && state.undoRemoval.revision===state.revision && !state.busy && !state.conflict))
  function retain(){if(!state.path || !state.ready)return;try{if(dirty.value)sessionStorage.setItem(key(state.path),JSON.stringify({document:state.document,revision:state.revision,conflict:state.conflict}));else sessionStorage.removeItem(key(state.path))}catch{state.message='Export your System draft; browser recovery is unavailable.'}}
  watch(()=>state.document,retain,{deep:true,flush:'sync'})
  async function load(replace=false){
    retain();const path=casePath(),stamp=++generation
    state.path='';state.ready=false;state.document=emptySystems();state.surfaceLoads=null;state.error='';state.conflict=false;state.busy=Boolean(path);state.undoRemoval=null
    if(!path)return
    try{
      const {data}=await client.get('/api/systems/project',{params:{case_path:path}})
      if(stamp!==generation || path!==casePath())return
      const observed=data.project
      observed.document=normalizeSystems(observed.document)
      state.saved=systemJson(observed.document);state.revision=observed.revision;state.inputRevision=observed.input_revision;state.artifactStates=observed.artifact_states || {}
      let document=copySystem(observed.document)
      try{const draft=replace?null:JSON.parse(sessionStorage.getItem(key(path)) || 'null');if(draft?.document){document=normalizeSystems(draft.document);if(systemJson(document)!==state.saved){state.conflict=draft.conflict || draft.revision!==observed.revision;state.revision=draft.revision}}}catch{state.message='Saved Systems loaded; local recovery could not be read.'}
      state.document=document;state.surfaceLoads=data.surface_loads || null;state.path=path;state.ready=true;retain()
    }catch(error){if(stamp===generation)state.error=systemError(error)}finally{if(stamp===generation)state.busy=false}
  }
  async function refreshSurfaceLoads(){
    if(!state.ready || !state.surfaceLoads || state.path!==casePath())return
    const path=state.path,stamp=generation,observation=++surfaceObservation
    const current=()=>stamp===generation && observation===surfaceObservation && path===casePath()
    try{
      const {data}=await client.get('/api/systems/project',{params:{case_path:path},timeout:10000})
      if(current())state.surfaceLoads=data.surface_loads || null
    }catch{
      if(current() && state.surfaceLoads)state.surfaceLoads={...state.surfaceLoads,unverified:true}
    }
  }
  async function save(){
    if(state.busy || state.conflict || !state.ready || state.path!==casePath() || !dirty.value)return false
    const path=state.path,stamp=generation,document=copySystem(state.document),submitted=systemJson(document)
    state.busy=true;state.error=''
    try{
      const {data}=await client.put('/api/systems/project',{case_path:path,document,expected_revision:state.revision,input_revision:state.inputRevision})
      if(stamp!==generation || path!==casePath())return false
      const saved=normalizeSystems(data.document)
      state.saved=systemJson(saved);state.revision=data.revision;state.inputRevision=data.input_revision;state.artifactStates=data.artifact_states || {}
      if(systemJson(state.document)===submitted)state.document=saved
      state.message='Systems saved. Native inputs are unchanged.';retain();return true
    }catch(error){if(stamp===generation){state.error=systemError(error);state.conflict=error.response?.status===409}return false}finally{if(stamp===generation)state.busy=false}
  }
  function add(plugin,title,position){
    if(!state.ready || state.conflict || state.busy)return null
    const existing=state.document.plugins.find(p=>p.manifest.id===plugin.manifest.id)
    if(existing && systemJson(existing.manifest)!==systemJson(plugin.manifest)){state.error='This type ID is already installed with a different definition.';return null}
    if(!existing)state.document.plugins.push(copySystem(plugin))
    const id='sys_'+crypto.randomUUID().replaceAll('-','').slice(0,16)
    const row={id,type_id:plugin.manifest.id,title:title || plugin.manifest.name,host:'manual',host_label:'',values:{},design_variables:[],notes:'',archived:false}
    state.document.instances.push(row);state.document.positions[id]=position || [16,70];return row
  }
  async function projectEdit(edit,message){
    if(!state.ready || state.busy || state.conflict)return false
    const path=state.path,stamp=generation,before=systemJson(state.document),pristine=before===state.saved,document=JSON.parse(state.saved)
    edit(document);state.busy=true;state.error=''
    try{
      const {data}=await client.put('/api/systems/project',{case_path:path,document,expected_revision:state.revision,input_revision:state.inputRevision})
      if(stamp!==generation || path!==casePath())return false
      const saved=normalizeSystems(data.document)
      if(pristine && systemJson(state.document)===before)state.document=copySystem(saved)
      else edit(state.document)
      state.saved=systemJson(saved);state.revision=data.revision;state.inputRevision=data.input_revision;state.artifactStates=data.artifact_states || {}
      state.message=message;retain();return true
    }catch(error){if(stamp===generation){state.error=systemError(error);state.conflict=error.response?.status===409}return false}
    finally{if(stamp===generation)state.busy=false}
  }
  async function remove(id,builtin=false){
    const row=state.document.instances.find(i=>i.id===id)
    if(!builtin && (!row || row.archived))return false
    const links=copySystem(state.document.links.filter(l=>systemLinkTouches(l,id)))
    const saved=await projectEdit(document=>{
      if(builtin)document.hidden_systems=[...new Set([...document.hidden_systems,id])]
      else {const row=document.instances.find(i=>i.id===id);if(row)row.archived=true}
      document.links=document.links.filter(l=>!systemLinkTouches(l,id))
    },'System deleted from Project. Files are retained; you can restore it.')
    if(saved)state.undoRemoval={id,builtin,links,revision:state.revision}
    return saved
  }
  async function restore(id,builtin=false,links=[]){
    const saved=await projectEdit(document=>{
      if(builtin)document.hidden_systems=document.hidden_systems.filter(value=>value!==id)
      else {const row=document.instances.find(i=>i.id===id);if(row)row.archived=false}
      const targets=new Set(document.links.map(l=>l.target))
      document.links.push(...copySystem(links).filter(l=>!targets.has(l.target)))
    },'System restored to Project.')
    if(saved)state.undoRemoval=null
    return saved
  }
  async function undoRemove(){
    if(!canUndoRemove.value)return false
    const {id,builtin,links}=state.undoRemoval
    return restore(id,builtin,links)
  }
  async function receive(id,port,file,units,confirmed){
    if(dirty.value || state.busy || state.conflict){state.error='Save System settings before registering an exported file.';return false}
    const path=state.path,stamp=generation;state.busy=true;state.error=''
    const form=new FormData();for(const [k,v] of Object.entries({case_path:path,instance_id:id,port_id:port,expected_revision:state.revision,input_revision:state.inputRevision,units,parameters_confirmed:confirmed}))form.append(k,String(v));form.append('file',file)
    try{const {data}=await client.post('/api/systems/artifacts',form,{timeout:300000});if(stamp!==generation || path!==casePath())return false
      // Preserve edits made while the file was uploading.
      if(!dirty.value)state.document=copySystem(data.document)
      else state.document.artifacts=copySystem(data.document.artifacts)
      state.saved=systemJson(data.document);state.revision=data.revision;state.inputRevision=data.input_revision;state.artifactStates=data.artifact_states || {};state.message='Export registered. Geometry adoption remains separate.';retain();return true
    }catch(error){if(stamp===generation){state.error=systemError(error);state.conflict=error.response?.status===409}return false}finally{if(stamp===generation)state.busy=false}
  }
  function layout(positions,links,visibleIds){
    if(!state.ready || state.path!==casePath())return
    const ids=new Set([...visibleIds,...state.document.instances.filter(i=>!i.archived).map(i=>i.id)])
    const next={...state.document.positions, ...Object.fromEntries(Object.entries(positions).filter(([id])=>ids.has(id)))}
    if(systemJson(state.document.positions)!==systemJson(next))state.document.positions=copySystem(next)
    if(systemJson(state.document.links)!==systemJson(links))state.document.links=copySystem(links)
  }
  watch(casePath,()=>load(),{immediate:true})
  onBeforeUnmount(()=>{retain();generation++})
  return {state,dirty,load,refreshSurfaceLoads,save,add,remove,restore,undoRemove,canUndoRemove,receive,layout,exportDraft:()=>downloadSystemJson({revision:state.revision,document:state.document},'system-project-draft.json')}
}

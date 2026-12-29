import {computed,onBeforeUnmount,reactive,watch} from 'vue'
import axios from 'axios'

export const sceneNode=id=>'results_scene:'+id
export const sceneId=node=>node?.startsWith('results_scene:')?node.slice(14):''
export const sceneJson=value=>JSON.stringify(value,(_,v)=>v && typeof v==='object' && !Array.isArray(v)?Object.fromEntries(Object.entries(v).sort(([a],[b])=>a.localeCompare(b))):v)
const copy=value=>JSON.parse(JSON.stringify(value))
const errorText=error=>typeof error.response?.data?.detail==='string'?error.response.data.detail:error.message || 'Scene operation failed'

export function useSceneLibrary(casePath,onSaved=()=>{},client=axios){
  const state=reactive({path:'',items:[],plan:null,revision:'',inputRevision:'',busy:false,error:'',message:'',conflict:false,lastRemoved:null})
  let generation=0
  const key=path=>'ofw:scenes:v1:'+encodeURIComponent(path)
  const saved=id=>state.plan?.document.scenes.find(row=>row.id===id)
  const dirty=id=>sceneJson(state.items.find(row=>row.id===id) || null)!==sceneJson(saved(id) || null)
  function retain(){
    if(!state.path || !state.plan)return
    try{
      if(state.items.some(row=>dirty(row.id)))sessionStorage.setItem(key(state.path),JSON.stringify({revision:state.revision,items:state.items}))
      else sessionStorage.removeItem(key(state.path))
    }catch{state.message='Export the scene draft before leaving; browser recovery is unavailable.'}
  }
  watch(()=>state.items,retain,{deep:true,flush:'sync'})
  async function load(replace=false){
    retain()
    const path=casePath(),stamp=++generation
    state.path='';state.items=[];state.plan=null;state.revision='';state.error='';state.conflict=false;state.lastRemoved=null
    if(!path){state.busy=false;return}
    state.busy=true
    try{
      const {data}=await client.get('/api/results/definitions',{params:{case_path:path}})
      if(stamp!==generation || path!==casePath())return
      state.plan=data;state.revision=data.revision;state.inputRevision=data.input_revision
      let items=copy(data.document.scenes)
      try{
        const recovery=replace?null:JSON.parse(sessionStorage.getItem(key(path)) || 'null')
        if(recovery?.items){items=recovery.items;state.conflict=recovery.revision!==data.revision;state.revision=recovery.revision}
      }catch{state.message='Saved scenes loaded; local recovery could not be read.'}
      state.items=items;state.path=path;retain()
    }catch(error){if(stamp===generation)state.error=errorText(error)}
    finally{if(stamp===generation)state.busy=false}
  }
  function adopt(plan,identity,submitted){
    const local=state.items.find(row=>row.id===identity)
    const canonical=plan.document.scenes.find(row=>row.id===identity)
    state.plan=plan;state.revision=plan.revision;state.inputRevision=plan.input_revision
    if(submitted===null)state.items=state.items.filter(row=>row.id!==identity)
    else if(local && sceneJson(local)===sceneJson(submitted))state.items.splice(state.items.indexOf(local),1,copy(canonical))
    onSaved(plan);retain()
  }
  async function persist(identity,remove=false){
    if(state.busy || state.conflict || !state.path)return false
    const stamp=generation,path=state.path,scene=copy(state.items.find(row=>row.id===identity) || null)
    if(!scene)return false
    if(remove && !saved(identity)){state.lastRemoved=scene;state.items=state.items.filter(row=>row.id!==identity);return true}
    state.busy=true;state.error=''
    try{
      const {data}=await client.put('/api/results/scenes',{case_path:path,expected_revision:state.revision,input_revision:state.inputRevision,scene:remove?null:scene,remove_id:remove?identity:''})
      if(stamp!==generation || path!==casePath())return false
      if(remove)state.lastRemoved=copy(state.items.find(row=>row.id===identity) || scene)
      adopt(data,identity,remove?null:scene)
      state.message=remove?'Scene removed. Undo is available.':'Scene saved.'
      return true
    }catch(error){if(stamp===generation){state.error=errorText(error);state.conflict=error.response?.status===409}return false}
    finally{if(stamp===generation)state.busy=false}
  }
  function create(view,name='Scene'){
    if(!state.plan || state.busy || state.conflict)return null
    const id='scene_'+crypto.randomUUID().replaceAll('-','').slice(0,12)
    let suffix=1;while(state.items.some(row=>row.name===`${name} ${suffix}`))suffix++
    const row={id,name:`${name} ${suffix}`,field:view?.settings?.field || '',location_id:'',quantity_id:'',notes:'',view:copy(view || null)}
    state.items.push(row);state.message='New scene · save to keep it.';return row
  }
  function duplicate(id){const row=state.items.find(row=>row.id===id);if(!row)return null;const next=create(row.view,row.name+' copy');if(next)Object.assign(next,copy(row),{id:next.id,name:next.name});return next}
  function undo(){if(state.lastRemoved && !state.items.some(row=>row.id===state.lastRemoved.id)){state.items.push(copy(state.lastRemoved));state.lastRemoved=null;state.message='Scene restored as a draft. Save to keep it.'}}
  function observe(plan){
    if(!plan || state.busy || !state.path)return
    if(state.items.some(row=>dirty(row.id))){state.conflict=plan.revision!==state.revision;return}
    state.plan=plan;state.revision=plan.revision;state.inputRevision=plan.input_revision;state.items=copy(plan.document.scenes);retain()
  }
  function exportDraft(){
    const url=URL.createObjectURL(new Blob([JSON.stringify({revision:state.revision,scenes:state.items},null,2)],{type:'application/json'}))
    const link=document.createElement('a');link.href=url;link.download='scene-drafts.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000)
  }
  watch(casePath,()=>load(),{immediate:true})
  onBeforeUnmount(()=>{retain();generation++})
  return {state,dirty,load,persist,create,duplicate,undo,observe,exportDraft,locations:computed(()=>state.plan?.document.locations || [])}
}

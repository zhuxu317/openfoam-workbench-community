import { computed, ref, watch, onBeforeUnmount } from 'vue'
import axios from 'axios'
import { simulationPlanClient } from './simulationPlan'
import { copy, planDiff, issues } from './planDesign'
import { setupText as tr } from '../utils/guidedSetup'

const headers = {'X-Workbench-UI':'1'}
const eq = (a,b) => JSON.stringify(a)===JSON.stringify(b)
const conflict = () => tr('The Plan, inputs or shared draft changed. Export your draft before reloading.', '方案、输入或共享草稿已更新，请先导出本地草稿再重新加载。')
function message(e) {
  const d=e.response?.data?.detail
  return e.response?.status===409 ? conflict() : typeof d==='string'?d:d?.[0]?.msg || d?.message || e.message
}
export function usePlanDraft(props,emit,label) {
  const path=props.context.case_path, key='ofw:plan-design:v1:'+path
  const ctx=ref(props.context), busy=ref(false), error=ref(''), notice=ref(''), blocked=ref(false)
  const base=computed(()=>({...ctx.value.plan.document,design:ctx.value.plan.document.design || ctx.value.observed.initial}))
  const local=ref(copy(base.value)), dirty=computed(()=>!eq(local.value,base.value))
  const preview=ref(null), review=ref(false), doc=computed(()=>preview.value?.doc||local.value)
  const design=computed(()=>doc.value.design)
  const catalog=ctx.value.catalog
  const invalid=computed(()=>issues(design.value,catalog,label,tr))
  const differences=computed(()=>planDiff(base.value,doc.value,catalog,label,tr))
  const savedDifferences=computed(()=>planDiff(ctx.value.plan.document,doc.value,catalog,label,tr))
  const pending=computed(()=>ctx.value.review.changes.filter(r=>r.status==='pending'&&!r.stale&&!r.external_flow))
  const shared=computed(()=>ctx.value.shared.design)
  const snapshot=()=>({plan:ctx.value.plan.revision,case:ctx.value.case_revision,shared:ctx.value.shared.revision})
  let last=null, ownBase=snapshot(), updating=false
  const storageProblem=()=>{notice.value=tr('Local draft storage unavailable. Export before closing.','暂存不可用，请在关闭前导出。')}
  function stop(){blocked.value=true;error.value=conflict()}
  function current(){
    try{if(localStorage.getItem(key)!==last){stop();return false}}catch{storageProblem()}
    return true
  }
  function retain(){
    if(updating || blocked.value || !current()) return
    try {
      const value=dirty.value?JSON.stringify({base:ownBase,document:local.value}):null
      if(value) localStorage.setItem(key,value)
      else localStorage.removeItem(key)
      last=value
    } catch { storageProblem() }
  }
  try {
    last=localStorage.getItem(key)
    if(last) {
      const retained=JSON.parse(last)
      ownBase=retained.base
      if(!catalog.models[retained.document?.design?.model]) throw Error()
      local.value=retained.document
      if(!eq(ownBase,snapshot())) stop()
    }
  } catch { if(last) stop(); else storageProblem() }
  watch(local,()=>{review.value=false;notice.value='';retain()}, {deep:true,flush:'sync'})
  function elsewhere(event){ if(event.key===key && event.newValue!==last) stop() }
  window.addEventListener('storage',elsewhere)
  onBeforeUnmount(()=>window.removeEventListener('storage',elsewhere))
  async function run(call){
    if(busy.value) return
    busy.value=true;error.value='';notice.value=''
    try{await call()}catch(e){if(e.response?.status===409)stop();else error.value=message(e)}
    finally{busy.value=false}
  }
  function refresh(){
    return run(async()=>{
      const {data}=await simulationPlanClient.changes(path)
      ctx.value.review=data
      if(!pending.value.length)notice.value=tr('No current suggestions.','暂无有效建议。')
    })
  }
  function show(row){
    return run(async()=>{
      const {data:c}=await simulationPlanClient.change(path,row.id)
      if(c.status!=='pending'||c.stale||c.base_revision!==ctx.value.plan.revision||c.revision!==row.revision)throw Error(conflict())
      const next=copy(local.value)
      for(const [k,diff] of Object.entries(c.changes)){
        if(k==='design'){
          if((c.draft_revision||null)!==(shared.value?ctx.value.shared.revision:null))throw Error(conflict())
          if(!eq(next.design,base.value.design)&&!eq(next.design,shared.value))
            throw Error(tr('Your design differs. Share the latest draft or save your changes first.','本地参数已有修改。请先共享最新草稿或保存。'))
          next.design=JSON.parse(diff.after)
        }else{
          if(typeof base.value[k]!=='string'||next[k]!==base.value[k])throw Error(conflict())
          next[k]=diff.after
        }
      }
      preview.value={change:c,doc:next}
      review.value=true
    })
  }
  function cancel(){preview.value=null;review.value=false}
  function edit(){
    const next=copy(preview.value.doc)
    cancel();local.value=next
  }
  function dismiss(){
    return run(async()=>{
      const row=preview.value.change
      await simulationPlanClient.decide(path,row,'dismiss')
      ctx.value.review.changes=ctx.value.review.changes.filter(r=>r.id!==row.id)
      cancel()
    })
  }
  function share(){
    return run(async()=>{
      if(!current()||blocked.value||invalid.value.length||preview.value)return
      const {data}=await axios.put('/api/case/plan/share',{case_path:path,plan_revision:ownBase.plan,case_revision:ownBase.case,
        expected_revision:ownBase.shared,design:design.value},{headers})
      ctx.value.shared=data;ownBase=snapshot();retain()
      notice.value=tr('Shared parameters and study only. The Plan is still unconfirmed.','已共享参数与工况草稿，尚未保存方案。')
    })
  }
  const exactProposal=computed(()=>preview.value&&Object.keys(local.value).every(k=>
    eq(base.value[k],local.value[k]) || k in preview.value.change.changes))
  function confirm(){
    return run(async()=>{
      if(!review.value||!current()||blocked.value||invalid.value.length||props.locked)return
      if(preview.value){
        if(!exactProposal.value)return
        await simulationPlanClient.decide(path,preview.value.change,'confirm')
      }else{
        await axios.put('/api/case/plan',{case_path:path,expected_revision:ownBase.plan,case_revision:ownBase.case,
          shared_revision:ownBase.shared,document:local.value})
      }
      if(!current())return
      try{localStorage.removeItem(key);last=null}catch{storageProblem()}
      cancel()
      updating=true
      try {
        const {data}=await axios.get('/api/case/plan/interactive',{params:{case_path:path}})
        ctx.value=data;ownBase=snapshot();local.value=copy(base.value)
        emit('saved',data)
        notice.value=tr('Plan saved. No inputs written or jobs started.','方案已保存，未写入原生输入，未启动任务。')
      }catch{blocked.value=true;error.value=tr('Plan saved. Reopen to read it.','保存成功，请重新打开查看。')}
      finally{updating=false}
    })
  }
  function reset(){
    if(!window.confirm(tr('Discard this local draft and reopen the saved Plan?','放弃此本地草稿并重新打开已保存的方案？')))return
    try { if(localStorage.getItem(key)===last)localStorage.removeItem(key) }catch{storageProblem()}
    window.location.reload()
  }
  function download(){
    const a=document.createElement('a')
    a.href=URL.createObjectURL(new Blob([JSON.stringify({case_path:path,base:ownBase,document:local.value},null,2)],{type:'application/json'}))
    a.download='simulation-plan-draft.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
  }
  watch(()=>props.context.plan.revision,revision=>{
    if(revision===ownBase.plan)return
    if(dirty.value||preview.value||busy.value)return stop()
    updating=true;ctx.value=props.context;ownBase=snapshot();local.value=copy(base.value);updating=false
  })
  return {ctx,base,local,doc,design,preview,dirty,blocked,busy,error,notice,invalid,review,differences,savedDifferences,pending,shared,
    exactProposal,show,refresh,cancel,confirm,edit,dismiss,reset,download,share}
}

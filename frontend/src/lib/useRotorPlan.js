import {computed, ref, watch, onBeforeUnmount} from 'vue'
import {setupText as tr} from '../utils/guidedSetup'
import {sectionAxes,sectionValue,sectionKey,sectionPrompt,withSectionValues} from './sectionParameters'
import {rotorSource} from './sectionExample'
import {parameterSession} from './bladeSession'
import {bladeAxes,bladeMilestone,bladeValues,different,groupTarget,matchesReference,sectionFor,validValues,validOffset,withBladeValues,designPrompt} from './rotorDesign'

export function useRotorPlan(plan,attachment,reviewing,events,changes,preview,store){
  const section=ref('design'), rendered=ref(false)
  const gallery=p=>p?.targets.some(t=>t.id==='reconstruction_tp1337'&&t.detail===rotorSource)
  const viewer=computed(()=>{
    if(plan.value?.dimension!=='3D')return null
    return attachment.value?.viewer||(gallery(plan.value)?'tp1337':null)
  })
  const controls=computed(()=>viewer.value?bladeAxes:sectionAxes(plan.value))
  const profile=computed(()=>!viewer.value&&controls.value.length>0)
  const key=computed(()=>viewer.value||(profile.value?sectionKey(plan.value,controls.value):''))
  const baseline=computed(()=>viewer.value?bladeValues(plan.value):controls.value.map(a=>a.value))
  const supported=computed(()=>profile.value||!!viewer.value&&validValues(baseline.value)&&matchesReference(plan.value,viewer.value==='tp1337' ? .356 : .4))
  const valid=(n,a)=>a.role?sectionValue(n,a):validOffset(n,a)
  const activityEvents=computed(()=>!profile.value?events.value:events.value.map(event=>{
    const move=bladeMilestone(event,controls.value,valid)
    if(!move)return event
    const a=controls.value[move.i]
    return {...event,message:a.label+' → '+move.value+' '+a.unit}
  }))
  const trial=parameterSession(()=>controls.value,valid)
  const s=trial.state
  const guide=()=>viewer.value?designPrompt(tr):sectionPrompt(controls.value,tr)
  const adjusted=()=>viewer.value?withBladeValues(plan.value,s.values,tr):withSectionValues(plan.value,controls.value,s.values)
  const moving=computed(()=>!!s.cursor||s.queued.length>0&&!s.paused)
  const modified=computed(()=>!reviewing.value&&supported.value&&different(s.values,baseline.value))
  const blocked=computed(()=>!!viewer.value&&!validValues(baseline.value)||modified.value||moving.value)
  const axes=new Set(bladeAxes.map(a=>a.id))
  const keySection=key=>{
    if(key.startsWith('parameters.')&&!axes.has(key.slice(11)))
      return plan.value.parameters.find(p=>p.id===key.slice(11))?.group==='geometry'?'geometry':'flow'
    return sectionFor(key)
  }
  const tabs=computed(()=>{
    if(!viewer.value)return []
    const p=plan.value
    const open=new Set(p.parameters.filter(a=>a.value===null).map(a=>keySection('parameters.'+a.id)))
    if(!supported.value)open.add('geometry')
    const edits=new Set(changes.value.map(c=>keySection(c.key)))
    if(modified.value)edits.add('design')
    return [
      ['goal',tr('Objective','研究目标'),true],
      ['geometry',tr('Geometry','几何参数'),p.parameters.some(a=>a.group==='geometry')],
      ['flow',tr('Flow & models','工况与模型'),p.boundaries.length>0],
      ['design',tr('Optimization','优化设计'),p.targets.some(a=>groupTarget(a.id)==='design')],
      ['outputs',tr('Post-processing','后处理'),p.targets.some(a=>groupTarget(a.id)==='outputs')],
      ['review',tr('Review','方案核对'),!p.questions.length],
    ].map(([id,label,present])=>({
      id,label,status:id==='review'&&p.questions.length?'questions':open.has(id)||!present?'missing':
        edits.has(id)?'change':'planned'
    }))
  })
  function select(id){
    if(id!=='design'&&moving.value)trial.pause()
    section.value=id
    preview.value=false
  }
  function reset(){
    trial.reset(baseline.value)
  }
  function restore(saved,pending){
    if(!key.value)return
    if(saved&&supported.value&&(saved.key===key.value||(!saved.key&&viewer.value&&viewer.value!=='tp1337'))){
      trial.restore(saved,baseline.value)
      if(pending)trial.stage(baseline.value)
    }
    else reset()
  }
  function snapshot(){
    if(!key.value)return null
    return s.locks.length||s.paused||different(s.values,baseline.value)?{...trial.snapshot(),key:key.value}:null
  }
  function reveal(){
    if(viewer.value&&!s.paused)select('design')
  }
  function canReceive(next){
    if(!key.value||(!snapshot()&&!moving.value))return true
    if(profile.value)return next.dimension==='2D'&&!!next.section&&key.value===sectionKey(next,sectionAxes(next))
    if(viewer.value==='tp1337')return next.dimension==='3D'&&gallery(next)&&!next.targets.some(t=>t.id==='geometry_view')&&matchesReference(next,.356)&&validValues(bladeValues(next))
    const url=next.targets.find(t=>t.id==='geometry_view')?.detail.split(/\s/)[0]
    return next.dimension==='3D'&&url===attachment.value.url&&matchesReference(next)&&validValues(bladeValues(next))
  }
  function proposal(previousKey,codex){
    if(!key.value||previousKey!==key.value||!codex){reset();return}
    if(!supported.value){reset();return}
    if(different(s.values,baseline.value))reveal()
    trial.stage(baseline.value)
  }
  watch(events,(log,prior)=>{
    if(!supported.value||reviewing.value||log.at(-1)?.kind==='received')return
    const seen=new Set(prior.map(e=>e.at+'|'+e.kind+'|'+e.message))
    for(const event of log){
      if(seen.has(event.at+'|'+event.kind+'|'+event.message))continue
      const move=bladeMilestone(event,controls.value,valid)
      if(!move)continue
      reveal()
      trial.queue(move.i,move.value)
    }
  },{flush:'sync'})
  watch(()=>[...s.values,...s.locks,s.paused],()=>{if(key.value&&!reviewing.value)store()})
  watch(reviewing,()=>{if(moving.value)trial.pause()})
  onBeforeUnmount(()=>trial.discard())
  return {trial,key,activityEvents,controls,profile,guide,adjusted,section,viewer,baseline,supported,blocked,modified,moving,tabs,axes,rendered,select,reset,restore,snapshot,canReceive,proposal}
}

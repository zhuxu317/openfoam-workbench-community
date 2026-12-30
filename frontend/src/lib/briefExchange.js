import { onBeforeUnmount, onMounted, ref } from 'vue'
import { setupText as tr } from '../utils/guidedSetup'
import { requestSuggestionAnnotation } from './suggestionAnnotation'
import { briefRequest as send } from './briefReview'

export function useBriefExchange(workspace, receive) {
  let tracking=false, active=null, timer, tick, pollIndex=0, offset=0
  const sharing=ref(false), state=ref(''), handoff=ref(''), events=ref([]), now=ref(Date.now())
  const checking=ref(false), checked=ref(false), offline=ref(false)
  function disconnect(clear=true) {
    clearTimeout(timer)
    pollIndex++
    if(active)send('close',active).catch(()=>{})
    active=null
    sharing.value=offline.value=checking.value=checked.value=false
    state.value=handoff.value=''
    if(clear)events.value=[]
  }
  function check() {
    if(active&&!checking.value){
      checking.value=true
      poll(active,true)
    }
  }
  function later(address,delay) {
    clearTimeout(timer)
    timer=setTimeout(()=>poll(address),delay)
  }
  function visible(){if(!document.hidden&&active&&sharing.value&&!checking.value)poll(active)}
  async function poll(address, manual=false) {
    if(active!==address||!sharing.value)return
    clearTimeout(timer)
    const stamp=++pollIndex
    try {
      const result=await send('poll',address)
      if(active!==address||stamp!==pollIndex||result.revision!==address.revision)return
      offline.value=false
      if(result.now)offset=result.now-Date.now()
      now.value=Date.now()+offset
      if(result.events?.length){
        if(result.events.at(-1).at!==events.value.at(-1)?.at)checked.value=false
        events.value=result.events
      }
      if(manual)checked.value=true
      if(result.plan){
        state.value='review'
        sharing.value=false
        handoff.value=''
        receive(result.plan)
        return
      }
      if(result.connected)state.value='waiting'
      later(address,document.hidden?6000:state.value==='linked'?3000:tracking&&result.connected?600:1400)
    }catch(e){
      if(active!==address||stamp!==pollIndex)return
      if([403,409,410,422].includes(e.response?.status)){
        disconnect(false)
        state.value='expired'
      }else{
        offline.value=true
        checked.value=false
        later(address,5000)
      }
    }finally{
      if(stamp===pollIndex)checking.value=false
    }
  }
  async function share(address,previous,brief,plan,linked=false) {
    active=address
    events.value=[]
    checked.value=offline.value=checking.value=false
    pollIndex++
    clearTimeout(timer)
    sharing.value=false
    if(linked)state.value='linked'
    try {
      await send('share',{...address,previous,brief,plan})
      if(active!==address){send('close',address).catch(()=>{});return}
      sharing.value=true
      events.value=[{kind:'shared',at:Date.now()+offset}]
      later(address,500)
    }catch{
      if(active===address){
        active=null
        state.value='expired'
      }
    }
  }
  const withGuide=(brief,guide)=>guide&&brief.length+guide.length<2000?brief+'\n'+guide:brief
  function advance(brief,plan,guide) {
    if(!active){disconnect();return}
    share({...active,revision:crypto.randomUUID()},active.revision,withGuide(brief,guide),plan,true)
  }
  function ask(event,brief,plan,guide) {
    disconnect()
    tracking=!!guide
    const address={workspace_id:workspace.value,page_id:crypto.randomUUID(),revision:crypto.randomUUID()}
    const meta={intent:'project_brief',browser_origin:location.origin,...address}
    const note=tr('Plan only. Read via workbench_read_project_draft. Report milestones via workbench_report_project_progress. Return workbench_stage_project_draft. No Case or jobs.',
      '只规划。用 workbench_read_project_draft 读本页，阶段进度用 workbench_report_project_progress，预览用 workbench_stage_project_draft。不要建例或执行。')
    if(workspace.value)share(address,null,withGuide(brief,guide),plan)
    const comment=note+' '+brief
    const result=requestSuggestionAnnotation(event.currentTarget,{mode:'default',initialComment:comment.slice(0,240).replace(/[\uD800-\uDBFF]$/,''),metadata:meta,omitScreenshot:true})
    state.value=workspace.value&&result.status==='accepted'?'sent':'chat'
    handoff.value=[note,withGuide(brief,guide),JSON.stringify(meta),plan?JSON.stringify(plan):'',
      tr('If not connected, return a Plan JSON for manual import.','若无法连接，请返回可手动导入的 Plan JSON。'),
      'Plan JSON: {title,dimension:"2D"|"3D"|"unknown",parameters:[{id,label,value:number|null,unit,group:"geometry"|"flow"|"material"|"other"}],boundaries:[{id,label,detail}],targets:[{id,label,detail}],questions:[string],next_step,section?:{label,length:parameterId,points:[[x,y],...],direction_deg?:parameterId,speed?:parameterId}}. Distinct ASCII IDs. Normalized section and length in m/mm/cm. Angles from +X.'].join('\n')
  }
  onMounted(()=>{
    document.addEventListener('visibilitychange',visible)
    tick=setInterval(()=>{if(sharing.value)now.value=Date.now()+offset},1000)
  })
  onBeforeUnmount(()=>{
    clearInterval(tick)
    document.removeEventListener('visibilitychange',visible)
    disconnect()
  })
  return {ask,check,advance,disconnect,sharing,state,handoff,events,now,checking,checked,offline}
}

import axios from 'axios'
import { bladeMilestone,bladeAxes } from './rotorDesign.js'

const headers = { 'X-Workbench-UI': '1' }
export const savedId = () => {
  const id = new URLSearchParams(location.search).get('saved_plan')
  return /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(id || '') ? id : ''
}
export const libraryUrl = id => '?plan=tutorials&saved_plan=' + encodeURIComponent(id)
export const draftKey = () => 'ofw:unbound-plan:v1' + (savedId() ? ':'+savedId() : '')
export const reviewKey = workspace => 'ofw:brief-review:1'+workspace+(savedId()?':'+savedId():'')

export async function briefRequest(action, data) {
  const base = import.meta.env.VITE_PLAN_API || ''
  return (await axios.post(base+'/api/codex-bridge/project-drafts/'+action,data,{headers,timeout:9000})).data
}

export const clone = value => JSON.parse(JSON.stringify(value))
export function diffPlan(oldPlan, nextPlan, tr) {
  if (!oldPlan || !nextPlan) return []
  const changes=[]
  function add(key,label,from,to) {
    if (from!==to) changes.push({key,label,from:from??'—',to:to??'—'})
  }
  add('title',tr('Title','名称'),oldPlan.title,nextPlan.title)
  add('dimension',tr('Dimension','维度'),oldPlan.dimension,nextPlan.dimension)
  for(const key of ['parameters','boundaries','targets']) {
    const map = p => new Map(p[key].map(item=>[item.id,item]))
    const before=map(oldPlan), after=map(nextPlan)
    for(const id of new Set([...before.keys(),...after.keys()])) {
      const a=before.get(id), b=after.get(id)
      const fmt=item=>item ? (item.detail??((item.value??'—')+' '+item.unit).trim()) : undefined
      const k=key+'.'+id
      if(a && b) {
        add(k,tr('Name','名称'),a.label,b.label)
        add(k,tr('Group','分组'),a.group,b.group)
      }
      add(k,b?.label||a.label,fmt(a),fmt(b))
    }
  }
  add('questions',tr('Open questions','待核对'),oldPlan.questions.join(' · '),nextPlan.questions.join(' · '))
  add('next_step',tr('Next step','下一步'),oldPlan.next_step,nextPlan.next_step)
  if(JSON.stringify(oldPlan.section??null)!==JSON.stringify(nextPlan.section??null))
    changes.push({key:'section',label:tr('Section','剖面'),from:tr('Previous','上一版'),to:tr('Definition changed','定义已变更')})
  return changes
}

export function progressLabel(event,tr) {
  if(!event)return ''
  const move=bladeMilestone(event)
  if(move){
    const a=bladeAxes[move.i]
    return tr(a.en,a.zh)+' → '+(move.value>0?'+':'')+move.value+' '+a.unit
  }
  if(event.message)return event.message
  return ({
    shared:tr('Waiting for Codex to read this page','等待 Codex 读取本页需求'),
    read:tr('Codex read the draft. Waiting for a proposal','Codex 已读取草稿，等待方案回传'),
    received:tr('Proposal ready for review','已收到方案，等你核对'),
  })[event.kind]||''
}

export function progressState(events,now) {
  const last=events.at(-1)
  if (!last) return null
  const since = Math.max(0,Math.floor((now-last.at)/1000))
  const duration=Math.max(0,Math.floor(((last.kind==='received'?last.at:now)-events[0].at)/1000))
  return {last,since,duration,quiet:since>=60&&['shared','working','read'].includes(last.kind)}
}

export function clock(seconds) {
  return [Math.floor(seconds/60),seconds%60].map(i=>String(i).padStart(2,'0')).join(':')
}

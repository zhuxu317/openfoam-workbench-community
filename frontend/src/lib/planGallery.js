import { setupText as tr } from '../utils/guidedSetup.js'

export const sketchIds = plan => [plan?.sketch_id,...(plan?.extra_sketch_ids||[])].filter(Boolean)
export const padKey = (path,id) => JSON.stringify([path,id||''])
export function attachDrawing(plan,previous,id){
  const ids=sketchIds(plan)
  const i=previous?ids.indexOf(previous):ids.length
  if(i<0||i>=8||ids.includes(id)) return false
  ids[i]=id
  plan.sketch_id=ids[0]
  plan.extra_sketch_ids=ids.slice(1)
  return true
}
export function sourceLabel(value){
  return ({
    geometry:tr('Geometry','几何'),heat_source:tr('Heater','加热面'),field:tr('Trial field','试算场'),
    blocks:tr('Planned mesh','预计网格'),diagram:tr('Schematic','示意图'),
    image:tr('Imported image','导入图片'),blank:tr('Whiteboard','白板'),
  })[value]||tr('Plan sketch','方案图稿')
}
export function openPads(){
  return new Promise((resolve,reject)=>{
    const req=indexedDB.open('ofw-plan-pad',1)
    req.onupgradeneeded=()=>req.result.createObjectStore('sketch')
    req.onsuccess=()=>resolve(req.result)
    req.onerror=()=>reject(req.error)
  })
}
export async function localPads(path,ids){
  const db=await openPads()
  try{
    const store=db.transaction('sketch','readonly').objectStore('sketch')
    const all=await Promise.all(['',...ids].map(id=>new Promise((resolve,reject)=>{
      const req=store.get(padKey(path,id))
      req.onsuccess=()=>resolve(req.result?{id,token:req.result.token,source:req.result.source}:null)
      req.onerror=()=>reject(req.error)
    })))
    return all.filter(Boolean)
  }finally{db.close()}
}

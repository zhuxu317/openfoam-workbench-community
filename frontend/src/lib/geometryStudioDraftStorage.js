const prefix='ofw:studio-edits:v1:'
export function studioTabId(host=globalThis){
  const key='ofw:studio-tab:v1'
  try{
    let id=host.sessionStorage?.getItem(key)
    if(!id){id=host.crypto.randomUUID();host.sessionStorage?.setItem(key,id)}
    return id
  }catch{return host.crypto.randomUUID()}
}
export function readStudioDrafts(storage,casePath){
  const records=[]
  if(!storage || !casePath)return records
  for(let index=0;index<storage.length;index++){
    const key=storage.key(index)
    if(!key?.startsWith(prefix))continue
    try{
      const text=storage.getItem(key)
      if(!text || text.length>180000)continue
      const value=JSON.parse(text)
      if(value.schema_version!==1 || value.casePath!==casePath || !/^gs_[a-f0-9]{32}$/.test(value.sessionId)
        || !Number.isSafeInteger(value.version) || value.version<1 || !value.tabId || !value.parameters)continue
      records.push({...value,key})
    }catch{}
  }
  return records.sort((a,b)=>(b.updatedAt||0)-(a.updatedAt||0))
}
export function writeStudioDraft(storage,draft){
  if(!storage)return 'Local recovery storage is unavailable.'
  const value={...draft,schema_version:1,updatedAt:Date.now()}
  const text=JSON.stringify(value)
  if(text.length>180000)return 'Local edits exceed recovery storage limits. Keep this tab open until they are applied.'
  const key=prefix+encodeURIComponent(draft.casePath)+':'+draft.sessionId+':'+draft.tabId
  try{storage.setItem(key,text);return ''}catch{return 'Local edits could not be retained. Keep this tab open until they are applied.'}
}
export function dropStudioDraft(storage,key){
  if(!key?.startsWith(prefix))return
  storage?.removeItem(key)
}

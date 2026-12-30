// Stable plan IDs are the only link to a writer. A word in the brief is never enough.
export const channelId='channel-teaching'
const cooling='electronics-cooling-ventola', mixer='simple-rotor-tutorial'
export const families={
  channel:{template:channelId,fields:{
    length_m:'m',width_m:'m',height_m:'m',flow_m3_s:'m³/s',outlet_m2_s2:'m²/s²'
  }},
  cooling:{template:cooling,fields:{
    heat_source_power_w:'W',inlet_speed_m_s:'m/s',inlet_temperature_k:'K'
  }},
  mixer:{template:mixer,fields:{omega_rad_s:'rad/s'}}
}
const goals=['aluminium_limit_c','heat_source_limit_c']
const uid=/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i
const key=path=>'ofw:confirmed-transfer:v1:'+path
const positive=new Set(['length_m','width_m','height_m','flow_m3_s','inlet_speed_m_s','inlet_temperature_k','heat_source_power_w'])
const conversions={
  'mm:m':n=>n*.001,'cm:m':n=>n*.01,'L/min:m³/s':n=>n/60000,'m3/s:m³/s':n=>n,
  'm2/s2:m²/s²':n=>n,'°C:K':n=>n+273.15,'K:°C':n=>n-273.15,'rpm:rad/s':n=>n*Math.PI/30
}
function normalized(p,unit){
  if(!p||!Number.isFinite(p.value))return
  const value=p.unit===unit?p.value:conversions[p.unit+':'+unit]?.(p.value)
  if(Number.isFinite(value)&&Math.abs(value)<=1e12&&(!positive.has(p.id)||value>0))return value
}

export function handoff({plan,version,planId,brief}){
  const rows=new Map(plan.parameters.map(p=>[p.id,p]))
  const boundary=plan.boundaries.length===1 && plan.boundaries[0]
  const model=Object.keys(families).find(key=>families[key].template===boundary?.id)
  const spec=families[model]
  if(!spec||plan.dimension!=='3D'||plan.section||plan.targets.length!==1||plan.targets[0].id!=='monitor')
    return {issue:'model'}
  const fields={},missing=[]
  for(const [id,unit] of Object.entries(spec.fields)){
    const value=normalized(rows.get(id),unit)
    if(value==null)missing.push(rows.get(id)?.label||id)
    else fields[id]=value
  }
  const known=new Set(Object.keys(spec.fields))
  let goal=null
  if(model==='cooling'){
    const selected=goals.filter(id=>rows.has(id))
    if(selected.length!==1)return {issue:'scope'}
    const [id]=selected
    known.add(id)
    const limit=normalized(rows.get(id),'°C')
    if(limit==null||limit<= -273.15)missing.push(rows.get(id).label)
    else goal={target:goals.indexOf(id),limit}
  }
  if(missing.length)return {issue:'fields',missing}
  const extra=plan.parameters.filter(p=>!known.has(p.id)).map(p=>p.label)
  if(extra.length)return {issue:'extra',missing:extra}
  if(plan.questions.length)return {issue:'questions',missing:plan.questions}
  const speed=model==='channel'?fields.flow_m3_s/(fields.width_m*fields.height_m):null
  if(model==='channel'&&(!Number.isFinite(speed)||speed<=0||speed>10))return {issue:'speed'}
  if(!uid.test(planId)||!Number.isSafeInteger(version)||version<1||!brief?.trim()||brief.length>2000)return {issue:'version'}
  return {seed:{template:spec.template,model,version,planId,brief,fields,goal},speed}
}

export function writeConfirmedSeed(path,seed,storage=globalThis.localStorage){
  if(!path||!seed)throw Error('Missing destination')
  const data=JSON.stringify({path,seed,expires:Date.now()+30*60*1000})
  storage.setItem(key(path),data)
}
export function readConfirmedSeed(path,storage){
  try{
    storage??=globalThis.localStorage
    const data=JSON.parse(storage.getItem(key(path))||'null')
    if(!data||data.path!==path)return null
    if(!Number.isFinite(data.expires)||data.expires<=Date.now()){
      storage.removeItem(key(path))
      return null
    }
    const s=data.seed, spec=families[s?.model]
    if(!spec?.fields||s.template!==spec.template||!uid.test(s.planId)||!Number.isSafeInteger(s.version)||s.version<1||
      typeof s.brief!=='string'||!s.brief.trim()||s.brief.length>2000||!s.fields||
      Object.keys(s.fields).length!==Object.keys(spec.fields).length||
      !Object.keys(spec.fields).every(k=>Number.isFinite(s.fields[k])&&(!positive.has(k)||s.fields[k]>0)))return null
    if(s.model==='cooling'?(![0,1].includes(s.goal?.target)||!Number.isFinite(s.goal.limit)||s.goal.limit<=-273.15):s.goal!=null)return null
    return s
  }catch{return null}
}
export function clearConfirmedSeed(path,storage){
  try{(storage??globalThis.localStorage).removeItem(key(path))}catch{}
}
export function creationInput(name,preset){
  return preset===channelId?{name,preset,teaching_variant:'constant_uniform'}:{name,preset}
}

export function startingPlan(model,tr,flowLpm=.6){
  const field=(id,en,zh,value,unit,group='flow')=>({id,label:tr(en,zh),value,unit,group})
  const coolingPlan=model==='cooling'
  const title=coolingPlan?tr('Ventola · thermal limit','Ventola · 散热限温'):
    model==='channel'?tr('Channel · volume flow','通道 · 体积流量'):tr('Mixer · rotation','搅拌器 · 旋转方向')
  const parameters=coolingPlan?[
    field('heat_source_power_w','Total heater power','加热面总功率',70,'W'),
    field('inlet_speed_m_s','Air speed','空气入口速度',5.530922465685235,'m/s'),
    field('inlet_temperature_k','Air temperature','空气入口温度',296.95,'K'),
    field('aluminium_limit_c','Upper limit · entire aluminium region','整个铝件温度上限',85,'°C','other')
  ]:model==='channel'?[
    field('length_m','Length','通道长度',300,'mm','geometry'),
    field('width_m','Width','宽度',40,'mm','geometry'),
    field('height_m','Height','高度',10,'mm','geometry'),
    field('flow_m3_s','Volume flow','入口流量',flowLpm,'L/min'),
    field('outlet_m2_s2','Outlet kinematic pressure','出口运动学压力',0,'m²/s²')
  ]:[field('omega_rad_s','Signed rotor speed','有向转速',-60,'rpm')]
  const boundary=coolingPlan?tr('Uniform inlet, heated underside, coupled air and aluminium.','均匀来流，底面加热，空气与铝件耦合传热。'):
    model==='channel'?tr('Uniform +X inlet, fixed outlet pressure and four stationary walls.','均匀 +X 入口，出口定压，四个静止壁面。'):tr('Four-blade rotor, fixed tank and sliding interface.','四叶转子，固定容器，滑移交界面。')
  const goal=coolingPlan?tr('Maximum temperature over the entire aluminium region.','读取整个铝件的最高温度。'):
    model==='channel'?tr('Compare flow and pressure drop at three inlet speeds.','比较三个入口速度的流量和压降。'):tr('Compare the velocities near the blade tips.','比较叶尖附近的速度。')
  return {title,dimension:'3D',parameters,boundaries:[{id:families[model].template,label:tr('Boundary assumptions','边界假设'),detail:boundary}],
    targets:[{id:'monitor',label:tr('Monitor','监测量'),detail:goal}],questions:[],
    next_step:tr('Review the parameters before preparing a working copy.','核对参数后再准备独立算例。')}
}

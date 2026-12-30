// Offsets from the reference sections. Missing offsets mean the original blade.
export const bladeAxes = [
  ['delta_beta1_90', '90% · Leading edge', '90% 叶高 · 前缘角', '°', 1, .05, 18],
  ['delta_camber_90', '90% · Aft camber', '90% 叶高 · 后段弯度', '%c', .3, .01, 18],
  ['delta_camber_50', '50% · Mid camber', '50% 叶高 · 中段弯度', '%c', .3, .01, 10],
  ['delta_sweep_tip', 'Tip · Axial sweep', '叶尖 · 轴向偏移', '%cₓ,tip', 2, .05, 20],
].map(([id,en,zh,unit,max,step,station])=>({id,en,zh,unit,max,step,station}))

export function bladeValues(plan) {
  return bladeAxes.map(axis=>{
    const p=plan.parameters.find(p=>p.id===axis.id)
    if(!p)return 0
    return p.group==='geometry' && p.unit===axis.unit && validOffset(p.value,axis) ? p.value : null
  })
}
export const validOffset=(n,a)=>Number.isFinite(n)&&Math.abs(n)<=a.max&&Math.abs(n/a.step-Math.round(n/a.step))<1e-7
export const validValues=v=>Array.isArray(v)&&v.length===4&&v.every((n,i)=>validOffset(n,bladeAxes[i]))
export const different=(a,b)=>a.length!==b.length||a.some((v,i)=>v!==b[i])
export function withBladeValues(plan,values,tr){
  if(!validValues(values)||!validValues(bladeValues(plan)))throw Error('Invalid blade offsets')
  const parameters=plan.parameters.map(p=>({...p}))
  bladeAxes.forEach(({id,unit,en,zh},i)=>{
    const p=parameters.find(p=>p.id===id)
    const value=values[i]
    if(p)p.value=value
    else if(value)parameters.push({id,label:tr(en,zh),unit,group:'geometry',value})
  })
  return {...plan,parameters}
}

// Only explicit working milestones in a revision-checked exchange move the cursor.
export function bladeMilestone(event,axes=bladeAxes,accept=validOffset){
  if(event?.kind!=='working')return null
  const hit=/^@([a-zA-Z][a-zA-Z_0-9-]{0,47})=([+-]?(?:\d+(?:\.\d+)?|\.\d+))$/.exec(event.message?.trim())
  if(!hit)return null
  const i=axes.findIndex(a=>a.id===hit[1]),value=Number(hit[2])
  return i>=0&&accept(value,axes[i])?{i,value}:null
}
export function designPrompt(tr) {
  return tr('Rotor 37 preview. For each requested change report working with exactly @id=value before staging. Use group geometry and these IDs, units, ±limits and steps. Keep other fields and geometry_view.',
    'Rotor 37 叶型预览。每个要调的参数先单独用 working 回传 @参数ID=数值（如 @delta_beta1_90=0.6，不带单位），最后提交完整提案。保留 geometry_view 和其他字段。参数用 geometry，以下为 ID、单位、双向限值和步长。')+
    ' '+bladeAxes.map(a=>[a.id,a.unit,a.max,a.step].join(' ')).join(' / ')
}
export function groupTarget(id){
  if(id==='geometry_view'||id==='reconstruction_tp1337')return 'geometry'
  if(['optimization','performance'].includes(id))return 'design'
  if(['mesh_study','steady_gate','speedline_100','speed_lines'].includes(id))return 'flow'
  if(['reference_100','validation'].includes(id))return 'goal'
  return 'outputs'
}
export function sectionFor(key){
  const [name,id]=key.split('.')
  if(name==='parameters'&&bladeAxes.some(a=>a.id===id))return 'design'
  if(name==='targets')return groupTarget(id)
  if(name==='boundaries')return 'flow'
  if(['brief','title','dimension'].includes(name))return 'goal'
  return 'review'
}
export function matchesReference(plan,gap=.4){
  return [['blade_count',36],['pitch',10],['tip_gap',gap]].every(([id,n])=>{
    const p=plan.parameters.find(x=>x.id===id)
    return p?.value===n&&(id!=='tip_gap'||p.unit==='mm')&&(id!=='pitch'||['°','deg'].includes(p.unit))
  })
}

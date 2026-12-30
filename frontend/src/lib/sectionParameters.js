const keys=['length','speed','direction_deg']

// Slider limits are viewing ranges. The numeric entries keep the original precision and units.
export function sectionAxes(plan) {
  if(plan?.dimension!=='2D'||!plan.section)return []
  const used=new Set()
  const axes=[]
  for(const role of keys){
    const id=plan.section[role]
    if(!id||used.has(id))continue
    const p=plan.parameters.find(p=>p.id===id)
    if(!p||!Number.isFinite(p.value))continue
    used.add(id)
    const angle=role==='direction_deg'
    const magnitude=Math.abs(p.value)
    const limit=angle ? Math.max(30,Math.ceil(magnitude/30)*30) : 2*(magnitude||1)
    const step=angle ? .25 : 10**Math.floor(Math.log10(limit/100))
    const min=role==='length'?step:p.value<0||angle?-limit:0
    if(!Number.isFinite(limit)||!Number.isFinite(step)||step<=0||p.value<min)continue
    axes.push({id,label:p.label,role,unit:p.unit,min:Math.max(-1e12,min),max:Math.min(1e12,limit),step,value:p.value})
  }
  return axes
}

export const sectionValue=(value,axis)=>Number.isFinite(value)&&Math.abs(value)<=1e12&&(axis.role!=='length'||value>0)
export const sectionKey=(plan,axes)=>JSON.stringify([
  plan.section.points,
  ...axes.map(({id,role,unit})=>[id,role,unit])
])

export function withSectionValues(plan,axes,values){
  if(!axes.length||values.length!==axes.length||!values.every((n,i)=>sectionValue(n,axes[i])))throw Error('Invalid section parameters')
  const pairs=new Map(axes.map((a,i)=>[a.id,values[i]]))
  return {...plan,parameters:plan.parameters.map(p=>pairs.has(p.id)?{...p,value:pairs.get(p.id)}:{...p})}
}
export function sectionPrompt(axes,tr){
  if(!axes.length)return ''
  return tr('For a requested section parameter change report working with @id=value (no unit) before staging the full proposal. Keep section points, units and other parameters unless requested.',
    '修改剖面参数时先用 working 逐个回传 @参数ID=数值（不带单位），最后提交完整提案。保留未要求变更的坐标、单位与其他参数。')+
    ' '+axes.map(a=>[a.id,a.unit].join(' ')).join(' / ')
}

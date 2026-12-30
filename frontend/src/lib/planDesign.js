import { goalIssues, goalText } from './engineeringGoals.js'

export const copy = value => JSON.parse(JSON.stringify(value))
// JSON object order can change when the server validates and returns the Plan.
export function samePlan(a,b) {
  if (a===b) return true
  if (!a || !b || typeof a!=='object' || typeof b!=='object' || Array.isArray(a)!==Array.isArray(b)) return false
  const keys=Object.keys(a)
  return keys.length===Object.keys(b).length && keys.every(k=>Object.hasOwn(b,k)&&samePlan(a[k],b[k]))
}
export const coords = ['x_m', 'y_m', 'z_m']
export const numberText = n => Number.isFinite(n) ? String(Number(n.toPrecision(10))) : '—'
export const modelDesign = model => ({ model, values:{}, objects:[], materials:'', boundaries:'', physics:'', sweep:null })

// Unit selection is view state. Never round-trip the stored SI value when toggling units.
export function toSI(value, unit) {
  if (unit === 'L/min') return value / 60 / 1000
  return unit === 'mm' ? value / 1000 : value
}
export function displayValue(value, unit) {
  if (value == null || !['mm','L/min'].includes(unit)) return value
  const scaled = unit === 'mm' ? value * 1000 : value * 1000 * 60
  const compact = Number(scaled.toPrecision(15))
  return toSI(compact,unit) === value ? compact : scaled
}
export const rpmText = rpm => Number.isFinite(rpm) ? rpm.toFixed(2) : '—'

export function addObject(design, kind, label) {
  let index = 1
  while (design.objects.some(row=>row.id === kind+'_'+index)) index++
  const item = { id:kind+'_'+index, kind, name:label+' '+index, values:{}, note:'' }
  design.objects.push(item)
  return item.id
}

export function chartMetrics(design) {
  const values = design.values
  const area = values.width_m * values.height_m
  const feeds = design.objects.filter(obj=>obj.kind === 'feed')
  const known = feeds.length && feeds.every(obj=>Number.isFinite(obj.values.flow_m3_s))
  const total = known ? feeds.reduce((sum,obj)=>sum+obj.values.flow_m3_s,0) : 0
  return {
    velocity:area>0 ? values.flow_m3_s/area : NaN,
    rpm:values.omega_rad_s*30/Math.PI,
    fractions:total>0 ? feeds.map(obj=>({name:obj.name, fraction:100*obj.values.flow_m3_s/total})) : [],
  }
}

export function studyOptions(design, catalog, label) {
  const list = (target, fields, name='') => fields.filter(k=>!coords.includes(k)).map(field=>({
    target,field,id:(target || '')+'.'+field,unit:catalog.fields[field].unit,
    title:(name ? name+' · ' : '') + label(catalog.fields[field])
  }))
  return [...list(null,catalog.models[design.model].fields), ...design.objects.flatMap(obj=>
    list(obj.id,catalog.objects[obj.kind].fields,obj.name))]
}

export function issues(design, catalog, label, tr) {
  const errors = goalIssues(design.goals, tr)
  function check(k,n,name,allowed) {
    const field = catalog.fields[k]
    if (!allowed.includes(k)) {
      errors.push(name+' · '+(field?label(field):k)+' '+tr('is unavailable in this scenario','不适用于此场景'))
      return
    }
    if (!field || !Number.isFinite(n) || Math.abs(n)>1e12 || (field.above!=null && n<=field.above)
      || (field.min!=null && n<field.min) || (field.max!=null && n>field.max))
      errors.push(name+' · '+(field?label(field):k)+' '+tr('is outside the valid range','超出有效范围'))
  }
  const model = catalog.models[design.model]
  for(const [k,v] of Object.entries(design.values)) check(k,v,label(model),model.fields)
  const seen = new Set()
  for(const obj of design.objects) {
    if (seen.has(obj.id) || !model.kinds.includes(obj.kind)) {
      errors.push(obj.id+tr(' must have a distinct ID and supported object type',' 需要唯一 ID 和适用的对象类型'))
      continue
    }
    seen.add(obj.id)
    if (!obj.name.trim()) errors.push(obj.id+tr(' needs a name',' 需要名称'))
    for(const [k,v] of Object.entries(obj.values)) check(k,v,obj.name,catalog.objects[obj.kind].fields)
  }
  const s = design.sweep
  if (s) {
    if (!studyOptions(design,catalog,label).some(t=>t.target===s.target && t.field===s.field))
      errors.push(tr('Select a parameter for the study','请选择研究参数'))
    if(!Number.isInteger(s.count) || s.count<2 || s.count>50 ||
      (s.values.length && (s.values.length!==s.count || new Set(s.values).size!==s.count)))
      errors.push(tr('Use 2–50 points. Enter distinct values for all points or leave them all open.','请设置 2–50 个工况，数值需全部留空或各不相同。'))
    for(const n of s.values) check(s.field,n,tr('Study','研究'),[s.field])
  }
  return errors
}

export function planDiff(before, after, catalog, label, tr) {
  function flatten(doc) {
    const result = new Map()
    const put = (id,name,value,unit='')=>result.set(id,{name,value:String(value ?? '')+(unit?' '+unit:'')})
    const d = doc.design
    for(const [k,v] of Object.entries(doc)) if (typeof v==='string') put('text/'+k,k.replaceAll('_',' '),v)
    if (!d) return result
    put('model',tr('Scenario','场景'),label(catalog.models[d.model]))
    put('brief',tr('Engineering request','工程需求'),d.brief)
    for(const [i,id] of [d.sketch_id,...(d.extra_sketch_ids||[])].entries())
      if(id)put('sketch/'+i,tr('Plan sketch','方案图稿')+' '+(i+1),id)
    for (const g of d.goals || []) {
      const key = 'goal/'+g.name.trim()
      put(key,tr('Goal','目标')+' · '+g.name,goalText(g,tr))
      if(g.source) put(key+'/source',g.name+' · '+tr('Source','来源'),
        g.source.study+'/'+g.source.metric+' @ '+g.source.revision)
    }
    const values = (prefix,name,group)=>{
      for(const [k,n] of Object.entries(group)) put(prefix+'/'+k,name+label(catalog.fields[k]),n,catalog.fields[k].unit)
    }
    values('parameters','',d.values)
    for (const [k,title] of [['materials',tr('Materials','材料')],['boundaries',tr('Boundary conditions','边界条件')],['physics',tr('Physics','物理模型')]]) put(k,title,d[k])
    for (const obj of d.objects) {
      const prefix='object/'+obj.id
      put(prefix,obj.id,label(catalog.objects[obj.kind])+' · '+obj.name)
      put(prefix+'/note',obj.name+' · '+tr('Note','备注'),obj.note)
      values(prefix,obj.name+' · ',obj.values)
    }
    if(d.sweep) {
      const s=d.sweep, f=catalog.fields[s.field]
      put('study',tr('Study','参数研究'),(s.target||label(catalog.models[d.model]))+' · '+label(f)+' × '+s.count)
      put('study/values',tr('Points','工况'),s.values.join(', ')||'—',f.unit)
      put('study/goal',tr('Objective','目标'),s.objective)
      put('study/limit',tr('Constraint','约束'),s.constraint)
    }
    return result
  }
  const old=flatten(before), next=flatten(after)
  return [...new Set([...old.keys(),...next.keys()])].filter(k=>(old.get(k)?.value||'')!==(next.get(k)?.value||''))
    .map(k=>({key:k,name:(next.get(k)||old.get(k)).name,before:old.get(k)?.value||'—',after:next.get(k)?.value||'—'}))
}

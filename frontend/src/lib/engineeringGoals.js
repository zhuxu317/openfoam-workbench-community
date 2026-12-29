export const comparisons = {lt:'<', lte:'≤', gt:'>', gte:'≥'}
export function goalModes(tr) {
  return {observe:tr('Observe','观察'), minimize:tr('Minimize','越小越好'), maximize:tr('Maximize','越大越好'), ...comparisons}
}

export function goalText(goal, tr) {
  return [goalModes(tr)[goal.mode],goal.limit,goal.unit].filter(v=>v!=null && v!=='').join(' ')
}

export function readingText(row, goal, tr) {
  if (row.stale) return tr('Stale','已过期')
  if (row.value==null) return tr('Unavailable','不可用')
  const rounded=Number(row.value.toPrecision(6))
  // Do not display equality if rounding hides the side of a threshold.
  const showExact=rounded===goal.limit && rounded!==row.value
  return (showExact?row.value:rounded)+' '+goal.unit
}

export function goalIssues(goals = [], tr) {
  const names = new Set()
  for (const g of goals) {
    const name = g.name.trim().toLowerCase()
    if (!name || names.has(name)) return [tr('Give each goal a unique name','请为各目标填写不同的名称')]
    names.add(name)
    if (comparisons[g.mode] && (!Number.isFinite(g.limit) || Math.abs(g.limit)>1e12))
      return [g.name+' · '+tr('Enter a finite limit within ±10¹²','请填写 ±10¹² 范围内的阈值')]
  }
  return []
}

export function linkedGoal(study, metric) {
  const lowerOnly = metric.lower!=null && metric.upper==null
  const upperOnly = metric.upper!=null && metric.lower==null
  const mode = lowerOnly ? 'gte' : upperOnly ? 'lte' : metric.goal
  return {name:metric.name, unit:metric.unit, mode, limit:lowerOnly?metric.lower:upperOnly?metric.upper:null,
    source:{study:study.instance_id,metric:metric.id,revision:study.revision}}
}

// A display name, a numeric value or a completed run alone cannot identify comparable evidence.
export function readGoal(goal, study, path, revision) {
  const source = goal.source
  if (!source || !study || !path || !revision || !study.baseline_current ||
    study.requested_case_path!==path || study.case_path!==path || study.input_revision!==revision ||
    study.document_revision!==source.revision || study.instance_id!==source.study ||
    study.summary?.coordinate_mismatch || !study.definition?.metrics?.some(m=>m.id===source.metric && m.unit===goal.unit)) return []
  return study.rows.map(row=>{
    const m = row.metrics?.[source.metric]
    if (row.state!=='done' || !row.comparable || !m?.current || m.evidence!=='verified' || !Number.isFinite(m.value))
      return {id:row.id, name:row.name, value:null, stale:row.state==='stale'||m?.current===false}
    const v = m.value, t = goal.limit
    const met = Number.isFinite(t) ? {lt:v<t,lte:v<=t,gt:v>t,gte:v>=t}[goal.mode] : undefined
    return {id:row.id,name:row.name,value:v,met,screening:row.screening_only!==false}
  })
}

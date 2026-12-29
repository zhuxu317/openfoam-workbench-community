const normalize = text => text.trim().replace(/\s+/g, '').toLowerCase()
const rowName = row => normalize(row.name)
const operators = { '减去':'-', '减':'-', '加上':'+', '加':'+', '乘以':'*', '乘':'*', '除以':'/', '×':'*', '÷':'/', '−':'-' }
const exact = (name, rows) => {
  const matches = rows.filter(row => rowName(row) === normalize(name))
  return matches.length === 1 ? matches[0] : null
}

export function describeMetric(text, rows, current, isRule) {
  const phrase = normalize(text)
  if (isRule) {
    const match = phrase.match(/^(?:连续|last)(\d+)(?:个)?(?:采样步|次|samples)[,，]?(.+?)(相对极差|极差|relativerange|range)(?:小于|<|below)(\d*\.?\d+(?:e[-+]?\d+)?)(.+)$/)
    if (!match) return
    const q = exact(match[2], rows)
    const relative = ['相对极差','relativerange'].includes(match[3])
    const unit = relative ? '%' : q?.unit
    if (!q || !unit || normalize(unit)!==match[5] || !Number.isFinite(+match[4]) || +match[4]<=0 || +match[1]<2 || +match[1]>100000) return
    return { quantity_id:q.id, threshold:+match[4], window:+match[1], metric:relative?'relative_range':'range', unit }
  }
  const available = rows.filter(q=>q.id!==current?.id)
  if (/^(?:这两个量相乘|multiplythesetwo)$/.test(phrase)) {
    const {left,right} = current?.expression || {}
    const pair = left && right ? [left,right].map(id=>available.find(q=>q.id===id)) : available
    if (pair.length===2 && pair[0] && pair[1]) return {left:pair[0].id,op:'*',right:pair[1].id}
    return
  }
  const matches = []
  for (const row of available) {
    if (!rowName(row) || !phrase.startsWith(rowName(row))) continue
    const rest = phrase.slice(rowName(row).length)
    const token = rest.match(/^(减去|减|加上|加|乘以|乘|除以|[×÷−+*/-])/u)?.[0]
    const right = token && exact(rest.slice(token.length),available)
    if (right && exact(row.name,available)) matches.push({left:row.id,op:operators[token] || token,right:right.id})
  }
  if (matches.length===1) return matches[0]
}

export function metricRequest({row, rows, rule, dirty, description, revision, input, source, draftId, zh}) {
  const target = rule?'criterion':'quantity'
  const prompt = rule
    ? (zh?'帮我定义收敛判据。核对数据来源、窗口、阈值和单位，返回待确认草稿，不停算。':'Propose a convergence rule. Verify series, window, units and threshold. Stage a draft, never stop the solver.')
    : (zh?'帮我定义工程量。核对操作数、公式和单位，返回待确认草稿，不改原生输入。':'Help define this quantity. Resolve operands by ID and verify units. Stage a draft only, no native edits.')
  const {notes, ...item} = row
  const details = {metric_kind:target, draft_id:draftId, target_id:row.id, document_revision:revision,
    input_revision:input, source_id:source?.id, source_current:source?.current, browser_draft:dirty,
    item, description:description.trim().slice(0,400), quantities:[]}
  const bytes = () => new TextEncoder().encode(JSON.stringify(details)).length
  if(bytes()>6500) details.item={id:row.id,name:row.name,unit:row.unit}
  const linked = [row.quantity_id,row.expression?.left,row.expression?.right]
  for(const {id,name,unit} of [...rows].sort((a,b)=>Number(linked.includes(b.id))-Number(linked.includes(a.id)))){
    details.quantities.push({id,name,unit})
    if(bytes()>7400 || details.quantities.length>16) {details.quantities.pop();break}
  }
  details.omitted = rows.length-details.quantities.length
  return {prompt,details}
}

export function reviewMatches(review, ticket, rows, base, input, kind) {
  if (review?.status!=='pending' || !ticket || ticket.draftId!==review.draft_id ||
    ticket.base!==base || ticket.input!==input || ticket.kind!==kind || ticket.row.id!==review.item?.id ||
    (kind==='criterion')!==Object.hasOwn(review.item,'quantity_id')) return false
  const current=rows.find(row=>row.id===ticket.row.id)
  return JSON.stringify(current)===JSON.stringify(ticket.row)
}

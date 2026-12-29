import systemCatalog from '../generated/systemCatalog.json' with {type:'json'}
import { uiText } from '../i18n/index.js'
const analysisDefinitions = systemCatalog.systems.filter(s=>s.category==='solvers').map(s=>[s.id,s.label,s.application,s.accent,s.icon])

export const schematicPaletteGroups = systemCatalog.groups

export const schematicPositions = {
  'simulation-plan': [16, 3], geometry: [16, 30], parameters: [16, 57], simplefoam: [50, 3],
  firefoam: [50, 32], 'foam-generic': [50, 61], report: [84, 3],
}

// Coordinates are top-centres stored as percentages. Work in unscaled canvas
// pixels so zoom and a taller canvas cannot change the spacing between cards.
export function allocateSystemPosition(positions, bounds, width, height, drop, cardHeight=160) {
  const halfWidth=114, gap=24
  const occupied=bounds.map(({id,w,h})=>{
    const x=positions[id][0]/100*width, top=positions[id][1]/100*height
    return {left:x-w/2-halfWidth-gap, right:x+w/2+halfWidth+gap,
      above:top-cardHeight-gap, below:top+h+gap}
  })
  const free=(x,y)=>!occupied.some(b=>x>b.left && x<b.right && y>b.above && y<b.below)
  const place=(x,y)=>{
    const nextHeight=Math.max(height,y+cardHeight+24)
    return {point:[x/width*100,y/nextHeight*100],height:nextHeight,
      positions:Object.fromEntries(Object.entries(positions).map(([id,p])=>[id,[p[0],p[1]*height/nextHeight]]))}
  }
  if(drop){
    const x0=drop[0]/100*width, y0=drop[1]/100*height
    // The nearest free point is either the drop itself or lies on an
    // exclusion rectangle's edge (possibly at another edge's intersection).
    const xs=[x0,...occupied.flatMap(b=>[b.left,b.right])]
    const ys=[y0,...occupied.flatMap(b=>[b.above,b.below])]
    let best, distance=Infinity
    for(const x of xs)for(const y of ys){
      if(x<halfWidth+12 || x>width-halfWidth-12 || y<12)continue
      const d=(x-x0)**2+(y-y0)**2
      if(d<distance && free(x,y)){best=[x,y];distance=d}
    }
    if(best)return place(...best)
  }
  const columns=[halfWidth+28,width/2,width-halfWidth-28]
  for(let row=0;row<70;row++)for(const x of columns){
    const top=24+row*(cardHeight+gap)
    if(free(x,top))return place(x,top)
  }
  throw new Error('Arrange or archive existing Systems before adding another card.')
}

export function activeSchematicAnalysis(workflow = {}) {
  return analysisDefinitions.find(([, , application]) => application === workflow.solverConfig?.application)?.[0] || 'foam-generic'
}

export function defaultSchematicConnections(analysis = 'foam-generic', systemIds = ['simulation-plan', 'geometry', 'parameters', analysis, 'report']) {
  return [
    ...['simulation-plan', 'geometry', 'parameters'].map(source => ({
      id: `${source}-${analysis}`, source: `${source}-out`, target: `${analysis}-${source}-in`,
    })),
    { id: `${analysis}-report`, source: `${analysis}-results-out`, target: 'report-results-in' },
  ].filter(link => connectionMembersVisible(link, systemIds))
}

const nativePortOwners = new Map(systemCatalog.systems.flatMap(system =>
  system.ports.map(port => [port.id, system.id])))

function connectionMembersVisible(link, ids) {
  const owner = port => nativePortOwners.get(port) ?? port.split(':', 1)[0]
  return ids.includes(owner(link.source)) && ids.includes(owner(link.target))
}

export function schematicCanvasSystems(catalog, parametersPlaced = false) {
  return catalog.filter(system => system.bound && (system.id !== 'parameters' || system.parameterCount > 0 || parametersPlaced))
}

export function schematicConnectionValid(link, extraPorts=[]) {
  if(!Array.isArray(extraPorts))extraPorts=[]
  const ports=[...systemCatalog.systems.flatMap(s=>s.ports.map(p=>({...p,owner:s.id}))),...extraPorts]
  const a=ports.find(p=>p.id===link?.source),b=ports.find(p=>p.id===link?.target)
  return Boolean(a && b && a.kind==='out' && b.kind==='in' && a.data_type===b.data_type && a.owner!==b.owner)
}

export function restoreSchematicLayout(saved = {}, analysis = 'foam-generic', systemIds = Object.keys(schematicPositions), extraPorts=[]) {
  const positions = structuredClone(schematicPositions), collapsed = {}
  systemIds.forEach((id,index)=>{positions[id] ||= [20+(index%3)*28,10+Math.floor(index/3)*22]})
  for (const id of Object.keys(positions)) {
    const point = saved.positions?.[id]
    if (Array.isArray(point) && point.length === 2 && point.every(Number.isFinite)) {
      positions[id] = point.map(value => Math.max(0, Math.min(100, value)))
    }
    collapsed[id] = saved.collapsed?.[id] === true
  }
  const seen = new Set()
  const insertPlan = systemIds.includes('simulation-plan') && !saved.visibleSystems?.includes('simulation-plan') && !saved.positions?.['simulation-plan']
    && (Array.isArray(saved.visibleSystems) || Object.keys(saved.positions || {}).length > 0 || saved.connections?.length > 0)
  if (insertPlan && Object.keys(saved.positions || {}).length) {
    const occupied = systemIds.filter(id => id !== 'simulation-plan').map(id => positions[id])
    positions['simulation-plan'] = [[16, 3], [16, 30], [16, 57], [16, 82], [50, 80], [84, 45]]
      .find(point => occupied.every(other => Math.abs(point[0] - other[0]) >= 25 || Math.abs(point[1] - other[1]) >= 23)) || [16, 82]
  }
  const membershipChanged = Array.isArray(saved.visibleSystems)
    && saved.visibleSystems.filter(id => analysisDefinitions.some(([native])=>native===id)).join(',') !== systemIds.filter(id => analysisDefinitions.some(([native])=>native===id)).join(',')
  const candidates = membershipChanged ? [...(saved.connections || []).filter(link=>link.source.includes(':') || link.target.includes(':')), ...defaultSchematicConnections(analysis, systemIds)] : saved.connections
  const connections = Array.isArray(candidates) ? candidates.filter(link => {
    if (!schematicConnectionValid(link,extraPorts) || !connectionMembersVisible(link, systemIds) || seen.has(link.target)) return false
    seen.add(link.target)
    return true
  }).map(link => ({ id: `${link.source}:${link.target}`, source: link.source, target: link.target })) : defaultSchematicConnections(analysis, systemIds)
  if (insertPlan && !connections.some(link => link.source === 'simulation-plan-out')) {
    connections.push(...defaultSchematicConnections(analysis, systemIds).filter(link => link.source === 'simulation-plan-out'))
  }
  if(Array.isArray(saved.visibleSystems)){
    const restored=systemCatalog.systems.filter(s=>systemIds.includes(s.id) && !saved.visibleSystems.includes(s.id)).map(s=>s.id)
    for(const link of defaultSchematicConnections(analysis,systemIds))if(restored.some(id=>link.source.startsWith(id+'-') || link.target.startsWith(id+'-')) && !connections.some(existing=>existing.target===link.target))connections.push(link)
  }
  return { positions, collapsed, connections,
    zoom: Number.isFinite(saved.zoom) ? Math.max(.4, Math.min(1.65, saved.zoom)) : 1,
    panX: Number.isFinite(saved.panX) ? saved.panX : 0,
    panY: Number.isFinite(saved.panY) ? saved.panY : 0 }
}

const state = (key, label) => ({ key, label })
const waiting = label => state('waiting', label)
const complete = label => state('complete', label)
const update = label => state('update', label)
const stale = label => state('stale', label)
const conflict = label => state('conflict', label)
const cell = (label, icon, status) => ({ label, icon, status })
const port = (id, kind, row) => ({ id, kind, row })

// Icons describe observed inputs/artifacts, never solver qualification.
export function projectSchematicSystems(workflow = {}, evidence = {}, details = {}, fileNodes = [], editState = {}, planState = {}) {
  const geometry = workflow.geometry, params = geometry?.params || {}
  const linked = Boolean(geometry?.case_path)
  const saved = evidence.case_path === geometry?.case_path ? evidence : {}
  const edits = editState.casePath === geometry?.case_path ? editState : {}
  const status = saved.case_status || {}
  const application = workflow.solverConfig?.application || ''
  const revision = params.studio_revision || params.cad_revision_id || saved.revision || ''
  const parameters = (params.geometry_parameters || []).filter(row => row.declared === true)
  const hasGeometry = status.has_geometry ?? Boolean(params.studio_revision || params.cad_revision_id
    || workflow.configurationDraft?.geometry || workflow.configurationDraft?.backward_step
    || (params.source && params.source !== 'unknown'))
  const hasMesh = status.has_mesh ?? Boolean(geometry?.mesh_path || geometry?.tets || geometry?.cells)
  const meshPending = params.mesh_pending || params.mesh_freshness === 'stale'
    || ['stale', 'stale_or_pending'].includes(status.mesh_synchronization)
  const meshCurrent = ['current', 'recorded_inputs_current'].includes(status.mesh_synchronization)
    || params.managed_mesh?.status === 'current'
  const hasResults = status.has_native_results || (saved.has_results ?? details.has_results ?? workflow.caseStatus?.has_results ?? false)
  const nativeTask = status.native_startup_task
  const nativePreparation = saved.configuration?.preparation || {}
  const preparation = nativePreparation.status || workflow.configurationStatus?.dictionaries
  const setupConflict = edits.conflict || preparation === 'invalid_receipt'
    || (nativePreparation.changed_inputs || []).some(path => path.includes('/'))
  const meshConflict = status.mesh_synchronization === 'configuration_conflict'
  const outputsNeedReview = edits.dirty || setupConflict || meshConflict
    || (nativeTask && !nativeTask.current)
    || (status.has_native_results && status.native_results_current === false)
    || preparation === 'stale' || (hasMesh && meshPending)
  const geometryState = hasGeometry ? complete('Geometry source configured') : waiting('Choose a geometry source')
  const meshState = meshConflict ? conflict('Geometry and mesh configuration conflict; review the saved inputs')
    : !hasMesh ? waiting('Mesh not generated') : meshPending ? stale('Mesh inputs changed; regenerate the mesh')
    : status.mesh_quality === 'failed' ? conflict('Saved checkMesh reports failed checks; inspect Mesh Quality before running')
    : meshCurrent ? complete('Mesh inputs synchronized; quality and solver eligibility are separate')
      : state('review', 'Mesh present; freshness has not been verified')
  const setupState = setupConflict ? conflict('Input conflict detected; review settings and native files before applying')
    : !application ? waiting('Choose solver and physics')
      : edits.dirty ? update('Local inputs changed; review and save settings before preparing native files')
        : preparation === 'stale' ? stale('Prepared setup no longer matches current inputs; review and update native files')
    : ['native_generated', 'current'].includes(preparation) ? complete('Native setup generated; run eligibility is checked separately')
      : workflow.configurationDraft ? update('Settings selected; native preparation needs review')
        : state('review', 'Solver selected; inspect native setup')
  const solutionState = nativeTask?.status === 'running' ? update('Bounded native startup in progress; prior output is retained')
    : nativeTask?.status === 'failed' ? (/^Cancel/.test(nativeTask.error || '')
      ? state('review', 'Native startup stopped; prior output is retained')
      : conflict(nativeTask.error || 'Review the retained native startup log'))
    : !hasResults ? waiting('No saved solution output') : outputsNeedReview
    ? stale('Inputs changed; existing solution output needs review') : complete('Saved solution output present; convergence is not certified')
  const resultsState = !hasResults ? waiting('No saved results') : outputsNeedReview
    ? stale('Inputs changed; review existing results before using them') : complete('Saved results available')
  const reportsPresent = fileNodes.find(node => node.id === 'plots_reports')?.refs
    ?.some(ref => ['present', 'generated'].includes(ref.status))
  const reportState = !reportsPresent ? waiting('Inspect report files; no report artifact is recorded') : outputsNeedReview
    ? stale('Inputs changed; review existing report and post-processing files') : complete('Report or post-processing files present')
  const knowledgePresent = fileNodes.find(node => node.id === 'plots_reports')?.refs?.some(ref => (ref.path || ref.relative_path) === '.prepfoam/knowledge.json' && ['present','generated'].includes(ref.status))
  const knowledgeState = knowledgePresent ? complete('Knowledge document saved; review applicability and source evidence') : waiting('Write scoped knowledge from a frozen report')
  const unbound = waiting('Select a matching Case')
  const plan = planState?.casePath === geometry?.case_path ? planState : {}
  const planStatus = plan.error ? state('review', plan.error) : plan.dirty ? update('Unsaved plan draft retained in this tab')
    : plan.status === 'authored' ? complete('Study narrative saved; engineering validation is separate') : waiting('Write the study background, objectives and references')
  const planning = { id: 'simulation-plan', kind: 'document', paletteGroup: 'planning', label: 'Simulation Plan', icon: 'plan', accent: 'indigo', bound: linked,
    revision: plan.revision || '', status: plan.status === 'authored' ? 'Plan authored' : 'Not written', statusClass: plan.status === 'authored' ? 'ready' : 'draft',
    summary: plan.document?.summary || 'Define the background, objectives, reference Cases and modeling approach before configuring a solver.',
    cells: [cell('Document', 'plan', linked ? planStatus : unbound)], ports: [port('simulation-plan-out', 'out', 'Document')] }
  const components = [
    { id: 'geometry', label: 'Geometry', icon: 'geometry', accent: 'violet', revision,
      summary: 'Inspect geometry or edit it in Geometry Studio.',
      cells: [cell('Source', 'geometry', linked ? geometryState : unbound)],
      ports: [port('geometry-out', 'out', 'Source')] },
    { id: 'parameters', label: 'Parameter Set', icon: 'parameters', accent: 'slate', revision: `${parameters.length} parameters`, parameterCount: parameters.length,
      summary: 'Only explicitly declared design variables are included.',
      cells: [cell('Parameters', 'parameters', parameters.length ? complete(`${parameters.length} declared design variables`) : waiting('No design variables declared'))],
      ports: [port('parameters-out', 'out', 'Parameters')] },
  ].map(item => ({ ...item, kind: 'component', paletteGroup: 'geometry', bound: linked,
    status: linked ? 'Case linked' : 'No Case', statusClass: linked ? 'ready' : 'draft' }))
  const analyses = analysisDefinitions.map(([id, label, template, accent, icon]) => {
    const bound = linked && (template ? application === template : !['simpleFoam', 'fireFoam'].includes(application))
    return { id, kind: 'analysis', paletteGroup: 'solvers', label, template, icon, accent, bound,
      revision: bound ? saved.revision || '' : '',
      status: bound ? (!application ? 'Select physics' : hasMesh && meshPending ? 'Mesh stale' : 'Case linked') : 'Not linked',
      statusClass: bound ? (hasMesh && meshPending ? 'stale' : 'ready') : 'draft',
      summary: bound ? `${workflow.caseName || geometry.case_path} · ${application || 'Select physics'}` : 'Choose a Case with this solver.',
      cells: [cell('Plan', 'plan', bound ? planStatus : unbound), cell('Geometry', 'geometry', bound ? geometryState : unbound), cell('Mesh', 'mesh', bound ? meshState : unbound),
        cell('Setup', 'setup', bound ? setupState : unbound), cell('Solution', 'solution', bound ? solutionState : unbound),
        cell('Results', 'results', bound ? resultsState : unbound)],
      ports: [port(`${id}-simulation-plan-in`, 'in', 'Plan'), port(`${id}-geometry-in`, 'in', 'Geometry'), port(`${id}-parameters-in`, 'in', 'Setup'),
        port(`${id}-results-out`, 'out', 'Results')],
    }
  })
  const report = { id: 'report', kind: 'report', paletteGroup: 'reports', label: 'Report', icon: 'report', accent: 'teal', bound: linked,
    revision: saved.revision || '', status: hasResults ? 'Results available' : linked ? 'No result evidence' : 'No Case',
    statusClass: hasResults ? 'ready' : 'draft', summary: 'Browse saved reports, plots and solution history.',
    cells: [cell('Reports', 'report', linked ? reportState : unbound), cell('Knowledge', 'report', linked ? knowledgeState : unbound), cell('Plots', 'results', linked ? resultsState : unbound),
      cell('History', 'history', linked ? solutionState : unbound)], ports: [port('report-results-in', 'in', 'Reports')] }
  return [planning, ...components, ...analyses, report].map(system => ({ ...system,
    ...Object.fromEntries(Object.entries(systemCatalog.systems.find(s=>s.id===system.id) || {}).filter(([k])=>['label','icon','accent','ports'].includes(k))),
    attention: ['conflict', 'stale', 'update'].map(key => system.cells.find(row => row.status.key === key)?.status).find(Boolean),
  }))
}

export function customSchematicSystems(project,artifactStates={},dirty=false,solverStates={},studyStates={},surfaceLoads=null){
  const types=Object.fromEntries(project.plugins.map(p=>[p.manifest.id,p.manifest]))
  return project.instances.filter(i=>!i.archived).map(instance=>{
    if (instance.type_id === 'workbench.parameter-study') {
      const observed = studyStates[instance.id], summary = observed?.summary
      const state = observed?.error ? {key:'conflict',label:observed.error} : observed?.baseline_current===false ? {key:'stale',label:'Baseline inputs changed'} : summary?.active ? {key:'update',label:'Design point tasks are active'} : {key:summary?.total?'complete':'waiting',label:'Open the parameter study'}
      return {id:instance.id,type_id:instance.type_id,custom:true,kind:'study',paletteGroup:'planning',label:observed?.name || instance.title,icon:'parameters',accent:'indigo',bound:true,
        summary:summary ? `${summary.done} / ${summary.total} · ${summary.active} active · ${summary.failed} failed` : types[instance.type_id]?.description,
        revision:observed?.revision || '',status:'Parameter study',attention:state.key==='complete'?null:state,
        cells:[{label:'Baseline',icon:'analysis',status:{key:observed?.baseline_current===false?'stale':'review',label:'Inspect the frozen baseline Case'}},{label:'Design points',icon:'parameters',status:state},{label:'Comparison',icon:'results',status:{key:'review',label:'Inspect native metric evidence and comparable design points'}}],
        ports:(types[instance.type_id]?.ports || []).map(p=>({id:instance.id+':'+p.id,kind:p.direction,row:p.direction==='out'?'Comparison':p.id==='case'?'Baseline':'Design points',data_type:p.data_type,owner:instance.id,label:p.label}))}
    }
    if (instance.type_id === 'workbench.solver-plan') {
      const observed = solverStates[instance.id]
      const pending = { key: 'waiting', label: 'Configure or link a matching solver Case' }
      const stages = [['Plan','plan'],['Geometry','geometry'],['Mesh','mesh'],['Setup','setup'],['Solution','solution'],['Results','results']]
      return { id: instance.id, type_id: instance.type_id, custom: true, kind: 'analysis', paletteGroup: 'solvers',
        label: instance.title, application: instance.values.application, icon: instance.values.application === 'fireFoam' ? 'fire' : 'analysis', accent: 'blue', bound: true,
        summary: observed?.case_path || 'Configure an independent Case for this solver.', revision: observed?.revision || '',
        status: observed?.status || 'Solver setup pending', solverCase: observed,
        cells: stages.map(([label,icon]) => ({ label, icon, status: observed?.stages?.[label] || pending })),
        attention: observed?.error ? { key: 'conflict', label: observed.error } : undefined,
        ports: (types[instance.type_id]?.ports || []).map(p => ({ id: instance.id+':'+p.id, kind:p.direction,
          row:p.direction==='in'?'Geometry':'Results', data_type:p.data_type, owner:instance.id, label:p.label })) }
    }
    const type=types[instance.type_id],files=project.artifacts.filter(a=>a.instance_id===instance.id)
    const participant = surfaceLoads && [surfaceLoads.source, surfaceLoads.target].find(item => item.port.startsWith(instance.id + ':'))
    if (participant) {
      const input = participant === surfaceLoads.target
      const recorded = { key:'review', label:uiText('project.surfaceLoadRecorded') }
      const outdated = participant.input_current === false || (input && surfaceLoads.source.input_current === false)
      const results = outdated ? { key:'stale', label:uiText('project.surfaceLoadOutdated') } : recorded
      return {
        id:instance.id, type_id:instance.type_id, custom:true, kind:'coupling-participant', paletteGroup:'solvers',
        label:instance.title, icon:type.icon, accent:input?'violet':'blue', bound:true, participant,
        status:results.label,
        cells:[['Plan', 'plan'], ['Geometry', 'geometry'], ['Mesh', 'mesh'], ['Setup', 'setup'],
          ['Solution', 'solution'], ['Results', 'results']].map(([label, icon]) => ({ label, icon, status: ['Solution', 'Results'].includes(label) ? results : recorded })),
        ports:type.ports.map(p=>({id:instance.id+':'+p.id,kind:p.direction,row:p.direction==='out'?'Results':'Setup',
          data_type:p.data_type,owner:instance.id,label:p.label})),
      }
    }
    const legacyFreeCad = instance.type_id === 'workbench.external-cad'
      && String(instance.values?.cad_tool ?? '').trim().toLowerCase() === 'freecad'
    const freeCad = legacyFreeCad || instance.type_id === 'workbench.freecad'
    const entry = legacyFreeCad ? 'Edit model' : 'Settings'
    const status=dirty?{key:'update',label:'Unsaved System settings'}:files.some(a=>['missing','stale'].includes(artifactStates[a.id]))?{key:'stale',label:'Exported file needs review'}:files.length?{key:'complete',label:'Exported file registered; native validity is separate'}:{key:'waiting',label:'Waiting for an external export'}
    return {id:instance.id,type_id:instance.type_id,custom:true,label:instance.title,kind:'custom',paletteGroup:type?.category || 'tools',icon:type?.icon || 'geometry',accent:'violet',bound:true,
      summary:type?.description || 'External System',revision:type?.version || '',status:instance.type_id==='workbench.solver-plan'?'Solver plan':'Manual file exchange',attention:['stale','update'].includes(status.key)?status:null,
      freeCad, launchFreeCad: legacyFreeCad, cadHost: legacyFreeCad ? instance.host_label : '',
      cells:[{label:entry,icon:'setup',status:dirty?status:{key:'complete',label:'System definition saved'}},{label:'Files',icon:'geometry',status}],
      ports:(type?.ports || []).map(p=>({id:instance.id+':'+p.id,kind:p.direction,row:p.direction==='in'?entry:'Files',data_type:p.data_type,owner:instance.id,label:p.label}))}
  })
}

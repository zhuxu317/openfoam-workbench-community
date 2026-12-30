import { channelId, rotorId, ventolaId, maximumGoal, maximums } from './projectIntent.js'

const kinds = new Map([[channelId,'channel'],[rotorId,'rotor'],[ventolaId,'ventola']])
const compact = n => Number(n.toPrecision(7))
const flow = n => compact(n * 60000) + ' L/min'
const count = n => Number.isInteger(n) && n > 0

export function trialTrace(kind, series, tr) {
  const rows = series?.samples
  const [length, dt] = ({channel:[8,.005], rotor:[25,.002], ventola:[10,1]})[kind] || []
  if (!length || series?.kind !== kind || !Array.isArray(rows) || rows.length !== length ||
      rows.some((r,i) => !Array.isArray(r) || r.length !== 3 || !r.every(Number.isFinite) ||
        Math.abs(r[0] - (i+1)*dt) > 1e-9 || (kind === 'ventola' && (r[1] <= 0 || r[2] < r[1])) ||
        (kind === 'channel' && (r[1] <= 0 || r[2] <= 0)))) return null
  const log = kind==='ventola'
  const samples = kind==='channel' ? rows.map(([t,a,b])=>[t,a*60000,b*60000]) : rows
  const numbers = samples.flatMap(r=>r.slice(1))
  if(!numbers.every(Number.isFinite))return null
  const min = Math.min(...numbers), max = Math.max(...numbers)
  // Even an almost perfectly balanced inlet/outlet pair can differ in the last few digits.
  const pad = kind==='channel' ? Math.max(0,(.01*max-(max-min))/2) : 0
  const low = min-pad, high = max+pad
  const x = i => 300*i/(samples.length-1)
  const y = n => high===low ? 45 : 6+78*(high-n)/(high-low)
  const lines = [1,2].map(k=>samples.map((r,i)=>x(i)+','+y(r[k])).join(' '))
  const title = log ? tr('Aluminium log (K)','铝区温度日志 (K)') : kind==='rotor'
    ? tr('Probe Uᵧ (m/s)','测点 Uᵧ (m/s)') : tr('Volume flow (L/min)','体积流量 (L/min)')
  const labels = log ? [tr('Min T','最低温'),tr('Max T','最高温')] : kind==='rotor'
    ? ['30 mm','42 mm'] : [tr('Inlet','入口'),tr('Outlet','出口')]
  const help = log
    ? tr('The aluminium log records each iteration. The final maximum comes from a separate monitor.',
        '曲线取自铝区各次迭代的日志。最终最高温度由单独的监测器统计。')
    : kind==='rotor'
      ? tr('Signed Y velocity at two fixed probes on +X. Select a sample with the pointer or arrow keys.',
        '两个固定测点沿 +X 排列。移动指针或按方向键，查看有正负方向的 Y 速度。')
      : tr('Integrated face fluxes converted to L/min. Both flows are positive along the channel.',
        '进出口面通量积分换算为 L/min，均以通道正向为正。')
  return {rows:samples,last:samples.length-1,min,max,low,high,x,y,lines,source:series.source,title,labels,help,
    precise: n=>String(Number(n.toPrecision(13))),
    reading: n=>log?n.toFixed(2):n.toPrecision(kind==='rotor'?5:7),
    position: n=>log?tr('Iteration ','迭代 ')+n:n.toFixed(3)+' s'}
}

function trialInputs(context,kind,tr) {
  const values = context.plan.document?.design?.values || {}
  const keys={
    ventola:['heat_source_power_w','inlet_speed_m_s','inlet_temperature_k'],
    rotor:['omega_rad_s'],
    channel:['length_m','width_m','height_m','flow_m3_s','outlet_m2_s2']
  }[kind]
  const inputs = []
  for(const key of keys){
    const n=values[key]
    const meta = context.catalog?.fields?.[key]
    if(!meta||!Number.isFinite(n))continue
    const value = key==='omega_rad_s' ? compact(n*30/Math.PI)+' rpm'
      : key==='flow_m3_s' ? flow(n) : compact(n)+' '+meta.unit
    inputs.push({label:tr(meta.en,meta.zh),value})
  }
  if(kind==='channel' && values.width_m>0 && values.height_m>0 && Number.isFinite(values.flow_m3_s)){
    inputs.push({label:tr('Uniform inlet speed','均匀入口速度'),value:compact(values.flow_m3_s/(values.width_m*values.height_m))+' m/s'})
  }
  return inputs
}

export function trialSummary(context,status,tr) {
  const kind = kinds.get(context.observed.template), s = status?.solve
  if (!kind || status?.state!=='complete' || !status.available || !s || status.prior_inputs ||
      status.kind && status.kind!==kind || !status.run_id || !status.ticket) return null
  const metrics = []
  const main = (label,value) => metrics.push({label,value,primary:true})
  const row = (label,value) => metrics.push({label,value})
  const courant = () => row(tr('Peak Courant number','最大库朗数'),s.max_courant.toPrecision(4))
  const sources = []
  let title,warning,support,fieldTitle
  if(kind==='ventola'){
    const scope = ['aluminium','aluminium/heat_source'].indexOf(s.monitor_scope)
    if(scope<0 || s.iterations!==10 || ![s.max_T_K,s.inlet_mass_kg_s,s.outlet_mass_kg_s].every(Number.isFinite) || s.max_T_K<=0) return null
    title=tr('Ventola heat sink','Ventola 散热器')
    support=scope===0 ? tr('All aluminium cells','铝件全部单元') : tr('Heated patch','加热面')
    main(support+' · '+tr('monitored peak','监测最高温度'),(s.max_T_K-273.15).toFixed(2)+' °C · '+s.max_T_K.toFixed(2)+' K')
    const goal=maximumGoal(context.plan.document?.design || {})
    if(goal && Number.isFinite(goal.limit)){
      const matching=goal.name===maximums[scope]
      row(tr('Plan target','方案目标'),(matching ? '' : tr('Different location · ','监测范围不同 · '))+goal.name+' < '+goal.limit+' °C')
    }
    row(tr('Iterations','迭代次数'),s.iterations)
    row(tr('Inlet (outward sign)','入口（外法向为正）'),s.inlet_mass_kg_s.toPrecision(7)+' kg/s')
    row(tr('Outlet (outward sign)','出口（外法向为正）'),s.outlet_mass_kg_s.toPrecision(7)+' kg/s')
    row(tr('Mass imbalance','质量流量差'),Math.abs(s.inlet_mass_kg_s+s.outlet_mass_kg_s).toExponential(3)+' kg/s')
    warning=tr('Short run only. Convergence and the temperature limit remain unverified.','仅为短试算，尚未验证收敛或温度达标。')
    fieldTitle=tr('Adjacent solid cells · iteration 10','近壁固体单元 · 第 10 次迭代')
    sources.push('postProcessing/aluminium/ofw_plan_max_T/0/'+(scope?'surface':'vol')+'FieldValue.dat',
      'postProcessing/air/{inlet_mass,outlet_mass}/0/surfaceFieldValue.dat')
  }else if(kind==='rotor'){
    if(s.steps!==250||s.end_time_s!==0.05||!Number.isFinite(s.max_courant)||!Array.isArray(s.probes)||
      s.probes.length!==2||s.probes.some((p,i)=>p?.x_m!==[.03,.042][i]||!Number.isFinite(p.U_m_s?.[1])))return null
    title=tr('Four-blade rotor','四叶转子')
    support=tr('Fixed probes on +X · signed Y velocity','+X 轴固定测点 · 有符号的 Y 速度')
    main(tr('Startup','启动阶段'),s.end_time_s+' s · '+s.steps+' '+tr('steps','步'))
    courant()
    if(Number.isFinite(s.cumulative_continuity_error))
      row(tr('Cumulative continuity error','累计连续性误差'),s.cumulative_continuity_error.toExponential(3))
    const peak=Math.max(1e-12,...s.probes.map(p=>Math.abs(p.U_m_s[1])))
    for(const p of s.probes){
      const y=p.U_m_s[1]
      metrics.push({label:'+X '+compact(p.x_m*1000)+' mm · Uᵧ',value:y.toPrecision(5)+' m/s',scale:y/peak})
    }
    if(s.probes.every(p=>Number.isFinite(p.p_m2_s2))){
      for(const p of s.probes)
        row('+X '+compact(p.x_m*1000)+' mm · p',compact(p.p_m2_s2)+' m²/s²')
      sources.push('postProcessing/velocity_samples/0/p')
    }
    fieldTitle=tr('Cell speed','单元速度大小')+' · '+s.end_time_s+' s'
    warning=tr('Startup only. Periodicity is unverified.','仅为启动过程，尚未验证周期稳定性。')
    sources.push('postProcessing/velocity_samples/0/U','log.pimpleFoam')
  }else{
    if(s.steps!==8||s.time_s!==0.04||s.inlet_flow_m3_s<=0||s.outlet_flow_m3_s<=0||
       ![s.inlet_flow_m3_s,s.outlet_flow_m3_s,s.pressure_drop_m2_s2,s.max_courant].every(Number.isFinite))return null
    title=tr('Channel flow','通道流')
    support=tr('Inlet minus outlet · area-averaged kinematic pressure','入口减出口 · 截面面积加权平均运动学压力')
    main(tr('Kinematic pressure drop','运动学压降'),compact(s.pressure_drop_m2_s2)+' m²/s²')
    row(tr('Startup','启动阶段'),s.time_s+' s · '+s.steps+' '+tr('steps','步'))
    row(tr('Inlet flow','入口流量'),flow(s.inlet_flow_m3_s))
    row(tr('Outlet flow','出口流量'),flow(s.outlet_flow_m3_s))
    row(tr('Flow imbalance','流量差'),Math.abs(s.inlet_flow_m3_s-s.outlet_flow_m3_s).toExponential(3)+' m³/s')
    courant()
    sources.push('postProcessing/{inletP,outletP}/0/surfaceFieldValue.dat','log.pimpleFoam')
    warning=tr('Stock v2306 trial copy only. The v2206 profile is unchanged. Steady pressure drop is unverified.',
      '仅在 v2306 副本中短试算，原 v2206 配置保持不变。尚未验证稳态压降。')
  }
  const trace=trialTrace(kind,s.series,tr)
  if(trace?.source && !sources.includes(trace.source))sources.push(trace.source)
  const mesh=status.mesh
  const grid=[]
  if(mesh?.mesh_ok && count(mesh.cells)){
    grid.push({label:tr('Mesh cells','网格单元'),value:mesh.cells})
    if(count(mesh.points))grid.push({label:tr('Mesh points','网格点'),value:mesh.points})
    if(count(mesh.rotor_cells))grid.push({label:tr('Rotating zone','旋转区'),value:mesh.rotor_cells})
    if(mesh.ami_faces?.length)grid.push({label:tr('AMI faces','AMI 面数'),value:mesh.ami_faces.join(' / ')})
    for(const region of mesh.regions||[])grid.push({label:region.region,value:region.cells})
  }
  return {kind,title,warning,support,fieldTitle,trace,metrics,sources,grid,inputs:trialInputs(context,kind,tr),
    name:context.case_path.split(/[\\/]/).pop(), revision:context.case_revision,
    plan:context.plan.revision, run:status.run_id}
}

import test from 'node:test'
import assert from 'node:assert/strict'
import { trialSummary, trialTrace } from '../src/lib/projectTrialReport.js'
import { trialReportHtml } from '../src/lib/trialReportHtml.js'
import { channelId, maximums, ventolaId, rotorId } from '../src/lib/projectIntent.js'

const tr=(en,zh)=>zh
const en=text=>text
const context=(template,design={})=>({
  observed:{template},case_path:'/private/owner/cases/local-case',case_revision:'case-version',
  plan:{revision:'plan-version',document:{design}}
})
const ready={state:'complete',available:true,run_id:'run-12',ticket:'never-embed-this',
  mesh:{mesh_ok:true,cells:576,points:975}}
const monitor={...ready,kind:'ventola',solve:{
  monitor_scope:'aluminium',iterations:10,max_T_K:343.06,
  inlet_mass_kg_s:-.062,outlet_mass_kg_s:.062001,
  series:{kind:'ventola',source:'log.chtMultiRegionSimpleFoam',
    samples:Array.from({length:10},(_,i)=>[i+1,302+i,335+i])}
}}
const rotor={...ready,kind:'rotor',solve:{
  end_time_s:.05,steps:250,max_courant:.1,cumulative_continuity_error:2e-9,
  probes:[{x_m:.03,U_m_s:[0,.2,0],p_m2_s2:.3},{x_m:.042,U_m_s:[0,-.1,0],p_m2_s2:.6}]
}}
const channel={...ready,kind:'channel',solve:{
  time_s:.04,steps:8,max_courant:.01,
  inlet_flow_m3_s:8e-6,outlet_flow_m3_s:8.0000000057e-6,pressure_drop_m2_s2:.0015,
  series:{kind:'channel',samples:Array.from({length:8},(_,i)=>[(i+1)*.005,8e-6,8.0000000057e-6])}
}}

test('refuse stale, mismatched or incomplete trial readbacks',()=>{
  for(const options of [{kind:'rotor'},{prior_inputs:true},{available:false},{ticket:''},{run_id:''},{state:'running'}]){
    assert.equal(trialSummary(context(channelId),{...channel,...options},tr),null)
  }
  assert.equal(trialSummary(context(''),channel,tr),null)
  assert.equal(trialSummary(context(channelId),{...channel,solve:{...channel.solve,steps:7}},tr),null)
  assert.equal(trialSummary(context(ventolaId),{...monitor,solve:{...monitor.solve,monitor_scope:'air'}},tr),null)
  assert.equal(trialSummary(context(rotorId),{...rotor,solve:{...rotor.solve,probes:[{},{}]}},tr),null)
})

test('trace scope, length, time and finite samples are verified independently',()=>{
  const series=channel.solve.series
  assert.equal(trialTrace('rotor',series,tr),null)
  for(const part of [[],series.samples.slice(1),series.samples.slice().reverse(),
      [...series.samples.slice(0,-1),[.04,1,Infinity]],[...series.samples.slice(0,-1),[.04,-1,1]]])
    assert.equal(trialTrace('channel',{kind:'channel',samples:part},tr),null)
  const constant=trialTrace('ventola',{kind:'ventola',samples:Array.from({length:10},(_,i)=>[i+1,300,300])},tr)
  assert.equal(constant.y(300),45)
})

test('near-balanced flows retain their measured difference without stretching it across the whole plot',()=>{
  const values={width_m:.04,height_m:.01,flow_m3_s:8e-6}
  const summary=trialSummary(context(channelId,{values}),channel,tr)
  const {trace}=summary
  assert.ok(trace.high-trace.low>.0047)
  assert.ok(trace.max>trace.min)
  assert.ok(Math.abs(trace.y(trace.max)-trace.y(trace.min))<.001)
  assert.equal(trace.reading(trace.rows[0][1]),'0.4800000')
  assert.equal(summary.inputs[0].value,'0.02 m/s')
  const html=trialReportHtml(summary,tr)
  assert.match(html,/0.0015 m²\/s²/)
  assert.match(html,/0.480000000342/)
  assert.match(html,/5.700e-15 m³\/s/)
  assert.match(html,/尚未验证稳态压降/)
  assert.equal((html.match(/<polyline/g)||[]).length,2)
})

test('Ventola cell maximum, heated patch, solver log and plan threshold stay distinct',()=>{
  const goals=[{name:maximums[0],mode:'lt',unit:'°C',limit:85}]
  const summary=trialSummary(context(ventolaId,{goals}),monitor,tr)
  assert.match(summary.metrics[0].value,/69.91 °C/)
  assert.match(summary.warning,/尚未验证收敛/)
  assert.equal(summary.trace.max,344)
  assert.match(summary.sources[0],/volFieldValue/)
  const patch=trialSummary(context(ventolaId,{goals}),
    {...monitor,solve:{...monitor.solve,monitor_scope:'aluminium/heat_source'}},tr)
  assert.match(patch.metrics[0].label,/加热面/)
  assert.match(patch.metrics[1].value,/监测范围不同/)
  assert.match(patch.sources[0],/surfaceFieldValue/)
})

test('rotor shows signed probe motion, pressure and evidence limits',()=>{
  const summary=trialSummary(context(rotorId),rotor,en)
  assert.deepEqual(summary.metrics.filter(m=>m.scale!=null).map(m=>m.scale),[1,-.5])
  assert.match(summary.warning,/Periodicity is unverified/)
  assert.equal(summary.trace,null)
  const html=trialReportHtml(summary,en)
  assert.match(html,/42 mm · p/)
  assert.match(html,/2.000e-9/)
  assert.match(html,/No verified trace/)
})

test('static offline HTML escapes labels and omits paths, access tickets and external images',()=>{
  const summary=trialSummary(context(ventolaId),monitor,tr)
  summary.name='<img src=x onerror="alert(1)">'
  summary.metrics.push({label:'<script>',value:'</script>'})
  const html=trialReportHtml(summary,tr,'https://example.invalid/a.png')
  assert.doesNotMatch(html,/<script|<img|\/private\/|never-embed-this|https?:\/\//)
  assert.match(html,/&lt;script&gt;/)
  assert.match(html,/default-src 'none'/)
  assert.match(html,/plan-version/)
  assert.match(html,/case-version/)
  assert.match(trialReportHtml(summary,tr,'data:image/png;base64,AAAA'),/<img src="data:image\/png;base64,AAAA"/)
  assert.doesNotMatch(trialReportHtml(summary,tr,'data:image/png;base64,xxx" onerror="alert(1)'),/<img /)
})

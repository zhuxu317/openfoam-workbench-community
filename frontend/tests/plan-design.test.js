import test from 'node:test'
import assert from 'node:assert/strict'
import { addObject, chartMetrics, displayValue, toSI, rpmText, copy, modelDesign, issues, planDiff, studyOptions } from '../src/lib/planDesign.js'
import { planUrl } from '../src/utils/caseGuide.js'
const en = a=>a.en
const catalog = {
  models:{cooling:{en:'Cooling',fields:['ambient_c'],kinds:['chip','fan']}},
  fields:{ambient_c:{en:'Ambient',unit:'°C',above:-273.15},power_w:{en:'Power',unit:'W',min:0},flow_m3_s:{en:'Flow',unit:'m³/s',min:0}},
  objects:{chip:{en:'Chip',fields:['power_w']},fan:{en:'Fan',fields:['flow_m3_s']}}
}
test('all Plan links keep the explicit case and no unrelated query context',()=>{
  const path='/cases/Sketch A #1&2'
  assert.equal(new URL(planUrl(path),'http://localhost:18120').searchParams.get('flow_plan'),path)
  assert.equal(planUrl(''),'')
})
test('design diffs identify the second chip by ID, preserve values, units and a five point constraint',()=>{
  const design=modelDesign('cooling')
  design.values.ambient_c=25
  for (const kind of ['chip','chip','fan'])addObject(design,kind,en(catalog.objects[kind]))
  design.objects[1].values.power_w=50
  const next=copy(design)
  next.objects[1].values.power_w=80
  const id=addObject(next,'fan','Fan')
  assert.equal(id,'fan_2')
  assert(studyOptions(next,catalog,en).some(o=>o.target===id&&o.unit==='m³/s'))
  next.sweep={field:'flow_m3_s',target:id,count:5,values:[],objective:'Cool chips',constraint:'Tmax < 85 °C'}
  const diff=planDiff({design},{design:next},catalog,en,s=>s)
  assert.deepEqual(diff[0],{key:'object/chip_2/power_w',name:'Chip 2 · Power',before:'50 W',after:'80 W'})
  assert.equal(diff.at(-1).after,'Tmax < 85 °C')
  assert.deepEqual(issues(next,catalog,en,s=>s),[])
  next.sweep.values=[1,1,2,3,4]
  assert(issues(next,catalog,en,s=>s).length)
  next.sweep.values=[1,2,3,4,5]
  next.objects.pop()
  assert(issues(next,catalog,en,s=>s).length)
})
test('a missing feed is not a measured zero and the channel calculation follows cross section',()=>{
  const a=modelDesign('mixer')
  for(let i=0;i<2;i++)addObject(a,'feed','Feed')
  a.objects[0].values.flow_m3_s=3
  assert.deepEqual(chartMetrics(a).fractions,[])
  a.objects[1].values.flow_m3_s=1
  assert.equal(chartMetrics(a).fractions[0].fraction,75)
  const b=modelDesign('channel')
  b.values={width_m:.04,height_m:.01,flow_m3_s:8e-6}
  assert(Math.abs(chartMetrics(b).velocity-.02)<1e-10)
})

test('Channel unit changes preserve SI, flow speed and rotor precision',()=>{
  const design=modelDesign('channel')
  design.values={width_m:.04,height_m:.01,flow_m3_s:8e-6}
  const before=copy(design)
  assert.equal(displayValue(design.values.width_m,'mm'),40)
  assert.equal(displayValue(design.values.flow_m3_s,'L/min'),.48)
  assert.deepEqual(design,before)
  design.values.flow_m3_s=toSI(.6,'L/min')
  design.values.width_m=toSI(80,'mm')
  assert.equal(design.values.flow_m3_s,1e-5)
  assert.equal(chartMetrics(design).velocity,.0125)
  for(const n of [6.2832,-6.2832,0]) {
    const rpm=chartMetrics({values:{omega_rad_s:n},objects:[]}).rpm
    assert.equal(rpmText(rpm), n===0?'0.00':n>0?'60.00':'-60.00')
    if(n)assert.notEqual(Number(rpmText(rpm)),rpm)
  }
})

test('a thermal draft uses positive Kelvin values and excludes fields from other scenarios',()=>{
  const thermalCatalog = {
    models:{cht_two_layer:{en:'Two-layer thermal',fields:['hot_wall_k','cold_wall_k'],kinds:['probe']}},
    fields:{hot_wall_k:{en:'Plate wall',unit:'K',above:0},cold_wall_k:{en:'Air wall',unit:'K',above:0},inlet_speed_m_s:{en:'Inlet',unit:'m/s'}},
    objects:{probe:{en:'Monitor',fields:[]}},
  }
  const design=modelDesign('cht_two_layer')
  design.values={hot_wall_k:350,cold_wall_k:300}
  assert.deepEqual(issues(design,thermalCatalog,en,s=>s),[])
  const missing=modelDesign('cht_two_layer')
  assert.deepEqual(issues(missing,thermalCatalog,en,s=>s),[])
  assert.equal(planDiff({design:missing},{design},thermalCatalog,en,s=>s)[0].after,'350 K')
  design.values.cold_wall_k=0
  design.values.inlet_speed_m_s=20
  assert.equal(issues(design,thermalCatalog,en,s=>s).length,2)
})

import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { applyPhysics, currentPreset, physicsDetails, physicsDraft } from '../src/utils/physicsPresets.js'

const example = name => JSON.parse(readFileSync(new URL('../../examples/tutorial-projects/' + name + '/case/.prepfoam_configuration.json', import.meta.url)))
const planning = {adapter:'planning',profile:'simpleFoam-v2206',mode:'steady',issues:[],revision:'b'.repeat(64)}
const single = {name:'',kind:'fluid',flow:['laminar','kOmegaSST','kEpsilon'],native:{inlet:{}},thermal:['isothermal'],other:[]}

test('planning changes preserve unknown parameters, distinguish k–ε and SST, and keep advice scoped to the same draft', () => {
  const config = example('car-aero-tutorial')
  config.parameters.custom = {value:4.25, unit:'m', status:'example'}
  const before = structuredClone(config)
  assert.equal(currentPreset(config,'flow',single),'')
  const edits = {inlet_intensity:5, inlet_length_scale:0.1}
  const sst = physicsDraft(config,planning,'flow',single,'kOmegaSST',edits)
  const details = physicsDetails(planning,'flow',single,'kOmegaSST',sst,false)
  const badUnit = structuredClone(config)
  badUnit.parameters.inlet_speed.unit='km/h'
  const noSpeed = physicsDraft(badUnit,planning,'flow',single,'kOmegaSST',edits)
  assert.ok(noSpeed.checks.includes('no_speed'))
  assert.ok(noSpeed.errors.includes('range'))
  assert.equal(details.draft_dirty,true)
  assert.equal(details.values.inlet_k.value,1.5)
  assert.equal(details.values.inlet_omega.value,Math.sqrt(1.5)/(.09**.25*.1))
  assert.equal(details.values.inlet_k.unit,'m2/s2')
  assert.ok(Object.keys(details).length <= 16 && Buffer.byteLength(JSON.stringify(details)) < 8192)
  const next = applyPhysics(config,sst)
  assert.deepEqual(config,before)
  assert.deepEqual(next.parameters.custom,before.parameters.custom)
  assert.deepEqual(next.boundaries,before.boundaries)
  assert.equal(currentPreset(next,'flow',single),'kOmegaSST')
  assert.equal(physicsDraft(next,planning,'flow',single,'kOmegaSST').changes.length,0)
  const epsilon = physicsDraft(next,planning,'flow',single,'kEpsilon')
  assert.deepEqual(epsilon.required,['U','p','k','epsilon','nut'])
  assert.equal(applyPhysics(next,epsilon).parameters.inlet_epsilon.value,.09**.75*1.5**1.5/.1)
  assert.throws(() => applyPhysics(next,physicsDraft(next,planning,'flow',single,'WALE')))
  assert.throws(() => applyPhysics(next,physicsDraft(next,planning,'flow',single,'kOmegaSST',{inlet_intensity:Infinity})))
})

test('Ventola uses native properties as a baseline and changes one region at a time', () => {
  const config = example('electronics-cooling-ventola')
  const catalog = {...planning,adapter:'ventola',profile:config.solver_profile}
  const air = {name:'air',kind:'fluid',flow:['kOmegaSST'],native:{speed:5.530922465685235,model:'kOmegaSST',inlet:{k:.11471663745533116,omega:88.33941865394954}}}
  assert.equal(physicsDraft(config,catalog,'flow',air,'kOmegaSST').changes.length,0)
  const flow = physicsDraft(config,catalog,'flow',air,'kOmegaSST',{inlet_intensity:7})
  assert.equal(flow.changes.find(r=>r.key==='inlet_k').value,1.5*(air.native.speed*7/100)**2)
  const metal = {name:'aluminium',kind:'solid',thermal:['conjugate'],other:['heat_source'],
    native:{properties:{kappa:{value:209},Cp:{value:897},rho:{value:2700}},power:56.64}}
  const draft = physicsDraft(config,catalog,'thermal',metal,'conjugate',{kappa:212})
  assert.deepEqual(draft.changes.map(r=>r.key),['kappa'])
  const next = applyPhysics(config,draft)
  assert.deepEqual(next.region_model.regions[1].properties.kappa,{value:212,unit:'W/(m K)',source:'Workbench Physics'})
  assert.deepEqual(next.region_model.regions[0],config.region_model.regions[0])
  assert.deepEqual(next.region_model.interfaces,config.region_model.interfaces)
  assert.deepEqual(next.parameters,config.parameters)
  const power = applyPhysics(next,physicsDraft(next,catalog,'other',metal,'heat_source',{heat_source_power:80}))
  assert.equal(power.parameters.heat_source_power.value,80)
  assert.deepEqual(power.region_model,next.region_model)
})

test('fixed teaching plate rejects invalid temperatures and does not change material values', () => {
  const config = example('cht-two-layer-tutorial')
  const region = {name:'air',kind:'fluid',thermal:['conjugate'],native:{properties:{}}}
  const draft = changes => physicsDraft(config,{adapter:'plate'},'thermal',region,'conjugate',changes)
  for (const change of [{cold_temperature:249},{hot_temperature:300},{hot_temperature:601}])
    assert.throws(() => applyPhysics(config,draft(change)))
  assert.deepEqual(draft({hot_temperature:375,Cp:100000}).changes.map(r=>r.key),['hot_temperature'])
  config.parameters.hot_temperature.unit = '°C'
  assert.ok(draft({hot_temperature:375}).errors.includes('units'))
})

test('transient LES needs an explicit time step and filter choice, and unmapped rack heat stays separate', () => {
  const config = example('datacenter-cooling-tutorial')
  const group = {...single,flow:['WALE','Smagorinsky'],other:['rack_heat_load'],thermal:['single']}
  const catalog = {...planning,mode:'transient',profile:config.solver_profile}
  assert.throws(() => applyPhysics(config,physicsDraft(config,catalog,'flow',group,'WALE')))
  const draft = physicsDraft(config,catalog,'flow',group,'WALE',{delta_t:.005,les_delta_coeff:1})
  const saved = applyPhysics(config,draft)
  assert.equal(currentPreset(saved,'flow',group),'WALE')
  assert.equal(saved.parameters.delta_t.value,.005)
  assert.equal(physicsDraft(saved,catalog,'flow',group,'WALE').changes.length,0)
  const thermal = applyPhysics(saved,physicsDraft(saved,catalog,'thermal',group,'single',{specific_heat_cp:1010}))
  assert.equal(thermal.materials[0].parameters.specific_heat_cp.value,1010)
  assert.deepEqual(thermal.parameters.rack_heat_load,config.parameters.rack_heat_load)
})

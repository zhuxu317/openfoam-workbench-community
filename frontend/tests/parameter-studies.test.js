import assert from 'node:assert/strict'
import { test } from 'node:test'
import { parameterStudySystem, studyCsv, studyPlot } from '../src/lib/parameterStudies.js'
import { customSchematicSystems } from '../src/utils/projectSchematic.js'
import { emptySystems } from '../src/lib/customSystems.js'

test('parameter studies use one planning card with design points and comparison rather than file exchange cells', () => {
  const document=emptySystems(),plugin=parameterStudySystem()
  document.plugins.push(plugin);document.instances.push({id:'study_a',type_id:plugin.manifest.id,title:'Sweep',values:{},archived:false})
  const card=customSchematicSystems(document,{},false,{}, {study_a:{name:'Cooling',summary:{done:2,total:5,active:1,failed:1},baseline_current:true}})[0]
  assert.equal(plugin.manifest.adapter,'parameter_study');assert.equal(card.label,'Cooling');assert.equal(card.kind,'study')
  assert.deepEqual(card.cells.map(c=>c.label),['Baseline','Design points','Comparison']);assert.equal(card.cells[1].status.key,'update')
  assert.ok(card.summary.includes('2 / 5'));assert.equal(card.ports.length,3)
})

test('study CSV preserves numeric zero missing data and escapes untrusted spreadsheet formulas', () => {
  const definition={parameters:[{id:'p',name:'@parameter',unit:'m'}],metrics:[{id:'m',name:'Temperature',unit:'K'}]}
  const csv=studyCsv(definition,[{name:'=RUN()',values:{p:0},state:'done',case_path:'/cases/a',metrics:{m:{value:0,coordinate:1}},comparable:true},{name:'Missing',values:{p:2},state:'failed',metrics:{},comparable:false}])
  assert.ok(csv.includes("'@parameter"));assert.ok(csv.includes("'=RUN()"));assert.ok(csv.includes(',0,1,"yes"'));assert.ok(!csv.includes('undefined'))
})

test('study comparison plots only finite current metrics at matching sample coordinates', () => {
  const rows=[{id:'a',name:'A',values:{p:0},metrics:{m:{value:0,coordinate:1}},comparable:true},{id:'b',name:'B',values:{p:1},metrics:{m:{value:10,coordinate:1}},comparable:true},{id:'old',values:{p:2},metrics:{m:{value:99,coordinate:1}},comparable:false}]
  const points=studyPlot({},rows,'p','m');assert.deepEqual(points.map(p=>p.id),['a','b']);assert.ok(points.every(p=>Number.isFinite(p.px)&&Number.isFinite(p.py)))
  rows[1].metrics.m.coordinate=2;assert.deepEqual(studyPlot({},rows,'p','m'),[])
})

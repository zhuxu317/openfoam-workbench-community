import test from 'node:test'
import assert from 'node:assert/strict'
import {objectUnit,locationSourceState,quantityTable,samplingGeometry,samplingIssue,samplingPreview} from '../src/utils/postProcessingObjects.js'
const location={id:'section',kind:'plane',source_id:'case',origin:[.5,0,0],normal:[1,0,0],region:'air',mesh_basis:'mesh-a'}
const sources=[{id:'case',current:null,mesh_bases:{air:'mesh-a'},tables:[{id:'output'}]},{id:'native:old',current:false,mesh_bases:{air:'mesh-b'},tables:[{id:'output'}]}]
test('sampling overlays retain the exact Case source region and mesh identity',()=>{
  const payload={casePath:'/a',location,status:locationSourceState(location,sources)}
  assert.equal(samplingPreview(payload,'/a','case','air').location,location)
  assert.equal(samplingPreview(payload,'/b').location,null)
  assert.equal(samplingPreview(payload,'/a','native:old').status,'differentSource')
  assert.equal(samplingPreview(payload,'/a','case','solid').status,'differentRegion')
  assert.equal(samplingPreview({...payload,status:'meshChanged'},'/a').location,null)
  assert.equal(samplingPreview({...payload,location:{...location,normal:[0,0,0]}},'/a').status,'invalidNormal')
  assert.equal(samplingPreview({...payload,location:{...location,origin:['',0,0]}},'/a').status,'invalidPosition')
})
test('the editor and viewport agree about missing coordinates and invalid normals',()=>{
  assert.equal(samplingIssue({...location,origin:['',0,0]}),'invalidPosition')
  assert.equal(samplingIssue({...location,kind:'point',origin:['','','']}),'invalidPosition')
  assert.equal(samplingIssue({...location,normal:[0,0,0]}),'invalidNormal')
  assert.equal(samplingIssue({...location,normal:[0,0,Infinity]}),'invalidNormal')
  assert.equal(samplingIssue({...location,origin:[0,0,0]}),'')
})
test('plane references intersect actual bounds without moving coordinates or inventing an intersection',()=>{
  const bounds={min:[0,0,0],max:[1,2,3]},geometry=samplingGeometry(location,bounds)
  assert.equal(geometry.points.length,4)
  assert.ok(geometry.points.every(p=>p[0]===.5 && p[1]>=0 && p[1]<=2 && p[2]>=0 && p[2]<=3))
  assert.equal(samplingGeometry({...location,origin:[2,0,0]},bounds),null)
  assert.equal(samplingGeometry({...location,normal:[NaN,0,0]},bounds),null)
  const small=samplingGeometry({...location,origin:[.0005,0,0]},{min:[0,0,0],max:[.001,.002,.003]})
  assert.ok(small.scale<.01)
  assert.equal(samplingGeometry(location,{min:[0,0,0],max:[1,2,0]}).points.length,2)
})
test('quantities cannot borrow an identically named table from another run',()=>{
  assert.equal(quantityTable({table_id:'output'},[location],sources),null)
  assert.equal(quantityTable({table_id:'output',location_id:'section'},[location],sources).source_id,'case')
  assert.equal(locationSourceState({...location,mesh_basis:'changed'},sources),'meshChanged')
  assert.equal(locationSourceState({...location,source_id:'removed'},sources),'sourceMissing')
})

test('native quantity units require a matching field, region and dimension-preserving operation',()=>{
  const source={fields:[{name:'phi',region:'air',dimensions:'[0 3 -1 0 0 0 0]'}]}
  const item={type:'surfaceFieldValue',fields:'( phi )',region:'air',operation:'sum'}
  assert.equal(objectUnit(item,source),'m³/s')
  assert.equal(objectUnit({...item,region:'water'},source),'')
  assert.equal(objectUnit({...item,operation:'areaIntegrate'},source),'')
  source.fields.push({name:'phi',region:'air',dimensions:'[1 0 -1 0 0 0 0]'})
  assert.equal(objectUnit(item,source),'')
})

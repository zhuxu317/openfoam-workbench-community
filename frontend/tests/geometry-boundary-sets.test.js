import assert from 'node:assert/strict'
import test from 'node:test'
import {reactive} from 'vue'
import {geometryBoundaryScope,geometryBoundaryPreview,assignGeometryBoundarySets} from '../src/utils/geometryBoundarySets.js'

function workflow(){return {configurationDraft:{schema_version:2},geometry:{case_path:'/Case',params:{source:'geometry-studio',studio_revision:'r000001',modules:
  ['car','wheel'].map(name=>({name,source_kind:'cad',display_name:name,faces:[0,1].map(index=>({face_id:`${name}:face:${index}`,entity_kind:'cad_face'}))}))}}}}
const entry=(ids,role='inlet',revision='r000001')=>({set_id:'existing',name:'Existing',geometry_revision:revision,face_ids:ids,role})

test('CAD boundary scope expands exact group body face and all targets without modifying geometry',()=>{
  const w=workflow(),before=structuredClone(w)
  assert.equal(geometryBoundaryScope(w,{kind:'group',id:'ungrouped'}).faces.length,4)
  assert.equal(geometryBoundaryScope(w,{kind:'body',id:'car'}).faces.length,2)
  assert.deepEqual(geometryBoundaryScope(w,{kind:'face',id:'wheel:face:1'}).faces.map(face=>face.id),['wheel:face:1'])
  assert.equal(geometryBoundaryScope(w,{kind:'all',id:'all'}).faces.length,4)
  assert.deepEqual(w,before)
  assert.throws(()=>geometryBoundaryScope(w,{kind:'body',id:'missing'}),/no distinct/)
  w.geometry.params.modules[0].source_kind='mesh'
  assert.throws(()=>geometryBoundaryScope(w,{kind:'all'}),/reference or mesh/)
})
test('bulk roles preserve existing individual assignments by default and leave unrelated configuration intact',()=>{
  const w=workflow(),scope=geometryBoundaryScope(w,{kind:'all'})
  const config={schema_version:2,notes:['retain'],geometry_boundary_sets:[entry(['car:face:0'])]},before=structuredClone(config)
  const preview=geometryBoundaryPreview(config,scope,'wall')
  assert.equal(preview.changed.length,3);assert.equal(preview.kept.length,1)
  const result=assignGeometryBoundarySets(config,scope,'wall')
  assert.equal(result.count,3);assert.deepEqual(result.sets[0],config.geometry_boundary_sets[0]);assert.deepEqual(config,before)
})
test('explicit override splits existing sets and preserves untargeted faces and revision-scoped history',()=>{
  const scope=geometryBoundaryScope(workflow(),{kind:'body',id:'car'})
  const config=reactive({schema_version:2,geometry_boundary_sets:[entry(['car:face:0','wheel:face:0']),{...entry(['car:face:1'],'wall','r000000'),set_id:'older'}]})
  const result=assignGeometryBoundarySets(config,scope,'movingWall',true)
  assert.equal(result.count,2)
  assert.deepEqual(result.sets[0].face_ids,['wheel:face:0']);assert.deepEqual(result.sets[1],config.geometry_boundary_sets[1])
  assert.deepEqual(result.sets[2].face_ids,['car:face:0','car:face:1'])
  assert.equal(result.sets[2].role,'movingWall')
})
test('old revisions never become assignments on a new geometry revision',()=>{
  const scope=geometryBoundaryScope(workflow(),{kind:'body',id:'car'})
  const config={schema_version:2,geometry_boundary_sets:[entry(['car:face:0','car:face:1'],'wall','r000000')]}
  const preview=geometryBoundaryPreview(config,scope,'inlet')
  assert.equal(preview.changed.length,2);assert.equal(preview.staleSets,1)
  assert.throws(()=>geometryBoundaryPreview({...config,editor_origin:'manual_box_v1'},scope,'wall'),/managed/)
  assert.throws(()=>geometryBoundaryPreview(config,scope,'arbitrary'),/supported/)
})
test('fully assigned selections require an explicit replacement choice',()=>{
  const scope=geometryBoundaryScope(workflow(),{kind:'body',id:'car'})
  const config={schema_version:2,geometry_boundary_sets:[entry(['car:face:0','car:face:1'])]}
  assert.throws(()=>assignGeometryBoundarySets(config,scope,'outlet'),/Replace existing/)
  assert.equal(assignGeometryBoundarySets(config,scope,'outlet',true).sets.length,1)
})

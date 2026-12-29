import test from 'node:test'
import assert from 'node:assert/strict'
import { regionalInventory, selectionSets, proposeSurfaceSets } from '../src/utils/regionalSelections.js'
import { geometryGroupMembers, saveGeometryGroup } from '../src/utils/geometryBrowser.js'

function fixture() {
  const patches = ['air/walls','aluminium/walls','air/contact','aluminium/contact'].map((id,i) => {
    const [region, name] = id.split('/')
    return {region,name,id,mesh_face_count:[75731,1560,16189,16189][i],generated:true,issues:[],
      ...(i>1?{sample_region:i===2?'aluminium':'air',sample_patch:'contact'}:{})}
  })
  return {geometry:{params:{modules:[{name:'VentolaHeatSink'}]}},caseStatus:{
    boundary_review:{regions:['air','aluminium'],patches}, has_mesh:true,
    mesh_evidence:{freshness:'recorded_inputs_current',preview:{revision:'r1',
      patches:patches.map(p=>({name:p.id,static_url:'/test?sha='+p.id}))}}
  }}
}

test('regional selections preserve same-name walls and pairing without inventing CAD faces',()=>{
  const wf=fixture(), inv=regionalInventory(wf)
  assert.equal(inv.source,'mesh')
  assert.equal(inv.peers.get('air/contact'),'aluminium/contact')
  assert.equal(geometryGroupMembers(wf,'face').length,0)
  assert.equal(geometryGroupMembers(wf,'surface').length,4)
  const draft={entity_kind:'surface',name:'walls',member_ids:['aluminium/walls','air/walls'],surface_basis:inv.stamp}
  wf.geometryGroups=saveGeometryGroup(wf,draft)
  assert.deepEqual(wf.geometryGroups[0].member_ids,['air/walls','aluminium/walls'])
  assert.throws(()=>saveGeometryGroup(wf,{...draft,name:'invalid',member_ids:['walls']}))
  wf.caseStatus.mesh_evidence.preview.revision='r2'
  assert.equal(selectionSets(wf,regionalInventory(wf))[0].needsReview,true)
  assert.throws(()=>saveGeometryGroup(wf,{...draft,name:'again'}))
})

test('only complete current evidence can support mesh highlights',()=>{
  for (const change of [s=>s.mesh_synchronization='stale',s=>s.mesh_evidence.preview.patches.pop(),
    s=>s.boundary_review.patches[0].issues.push('mesh_mismatch'),s=>s.mesh_evidence.freshness='stale']) {
    const wf=fixture()
    change(wf.caseStatus)
    assert.equal(regionalInventory(wf).source,'review')
  }
  const wf=fixture()
  wf.caseStatus.has_mesh=false
  delete wf.caseStatus.mesh_evidence
  wf.caseStatus.boundary_review.patches.forEach(p=>p.generated=false)
  assert.equal(regionalInventory(wf).source,'plan')
})

test('outside proposals require current request, exact membership and an explicit basis',()=>{
  const inv=regionalInventory(fixture())
  const proposal=(members,basis='paired',request='abc')=>JSON.stringify({request,groups:[{name:'Heat',members,basis}]})
  const read=text=>proposeSurfaceSets(inv,text,'abc')
  assert.deepEqual(read(proposal(['air/contact']))[0].member_ids,['air/contact'])
  const sample = JSON.parse(proposal(['air/contact']))
  sample.groups[0].unresolved = 'Individual fins unavailable'
  assert.equal(read(JSON.stringify(sample))[0].unresolved, 'Individual fins unavailable')
  sample.groups[0].unresolved = ['air/walls']
  assert.throws(()=>read(JSON.stringify(sample)))
  for(const data of [proposal(['walls']),proposal(['air/fins']),proposal(['air/contact'],''),
    proposal(['air/contact'],'a','wrong'),proposal([]),'{}'])assert.throws(()=>read(data))
})

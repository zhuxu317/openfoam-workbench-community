import { test } from 'node:test'
import assert from 'node:assert/strict'
import { domain, directionFor, faces, inletFor, opposite, startFlow, sizes, unit } from '../src/lib/flowDomain.js'

const body = {body_id:'solid',bbox_min:[0,-.035,-.035],bbox_max:[.014,.035,.035]}
const params = {studio_revision:'r000001', studio_geometry_hash:'a'.repeat(64),geometry_mesh_evidence:{
  status:'stale',evidence:{plan:{bodies:['solid'],domain_min:[-.06,-.075,-.075],domain_max:[.12,.075,.075]}}
}}
test('Prior envelope is design evidence only, with SI dimensions and signed faces', () => {
  const {historical,draft} = startFlow(params,body,[3,0,0])
  assert.equal(historical,true)
  assert.equal(draft.speed,3)
  assert.deepEqual([draft.upstream,draft.downstream,draft.clearance],[.06,.106,.04])
  const box = domain(body,draft)
  assert.equal(sizes(box.domain_min,box.domain_max),'180 × 150 × 150')
  for (const axis of faces) {
    const direction = directionFor(axis)
    const inlet_face = inletFor(direction)
    assert.equal(inlet_face,opposite(axis))
    const preview = domain(body,{...draft,direction,inlet_face})
    assert.ok(preview.domain_min.every((n,i)=>n < preview.location[i] && preview.location[i] < body.bbox_min[i]))
    assert.equal(domain(body,{...draft,direction,inlet_face:axis}),null)
  }
  assert.equal(unit([0,0,0]),null)
  assert.equal(domain(body,{...draft,clearance:0}),null)
  assert.equal(startFlow(params,{...body,body_id:'different'},null).historical,false)
})

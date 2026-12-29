import test from 'node:test'
import assert from 'node:assert/strict'
import { formatDomainSize, plannedDomain, projectDomain, domainFrame, initialBasis, rotateDomain, exterior } from '../src/lib/blockDomain.js'
import { boxConfiguration, starterBoxForm } from '../src/utils/nativeBoxSetup.js'
import { geometryAuthoring } from '../src/utils/geometryAuthoring.js'
import reference from '../../harness/common/backward_step_reference.json' with {type:'json'}

const form={...starterBoxForm(),profile:'pimpleFoam-v2206',length:.3,width:.04,height:.01,nx:24,ny:12,nz:2}
const box=()=>({configurationDraft:boxConfiguration(form),geometry:{case_path:'/channel',params:{source:'blockmesh'}},caseStatus:{has_blockmesh:false}})
test('a managed channel needs neither a dictionary nor OpenFOAM to preview the six configured sides',()=>{
  const w=box(), before=JSON.stringify(w), saved=plannedDomain(w)
  assert.deepEqual(saved.size,[.3,.04,.01])
  assert.equal(formatDomainSize(saved.size), '300 × 40 × 10 mm')
  assert.equal(saved.total,576)
  assert.equal(saved.surface.length,6)
  assert.deepEqual(saved.patches.map(p=>p.role),['inlet','outlet','wall','wall','wall','wall'])
  assert.equal(saved.patches[1].pressure,0)
  const draft={case_path:'/channel',form:{...form,nx:36,ny:18,nz:3}}
  const fine=plannedDomain(w,draft)
  assert.equal(fine.total,1944)
  const lines=m=>projectDomain(m,domainFrame(m,3),initialBasis(),true).surface.map(p=>p.lines).join('').length
  assert.ok(lines(fine)>lines(saved))
  assert.equal(plannedDomain(w,{...draft,case_path:'/other'}).total,576)
  assert.equal(plannedDomain(w,{...draft,invalid:true}),null)
  assert.equal(geometryAuthoring(w).pending,true)
  assert.equal(JSON.stringify(w),before)
  assert.equal(geometryAuthoring({...w,caseStatus:{has_blockmesh:true}}).pending,false)
})
test('six step blocks retain eight named patches and remove all shared faces',()=>{
  const w=box()
  w.configurationDraft={editor_origin:'backward_step_v1',backward_step:{template:'backwardFacingStep2D-v2206',
    step_height_m:.0127,cells:[4,44,32,42,16,8]},boundaries:reference.patches.map(p=>({name:p.name}))}
  const model=plannedDomain(w)
  assert.equal(model.total,2544)
  assert.equal(model.surface.length,24)
  assert.equal(model.patches.length,8)
  assert.equal(new Set(model.surface.map(p=>p.id)).size,24)
  assert.equal(model.surface.filter(f=>f.patch.name==='outlet').length,2)
  assert.equal(exterior(model.vertices,model.blocks,model.patches.slice(1)),null)
  assert.equal(exterior(model.vertices,model.blocks,[...model.patches,model.patches[0]]),null)
})
test('native coordinates are already in metres and incomplete or unsupported sources have no fabricated shape',()=>{
  const {vertices,blocks,patches}=plannedDomain(box())
  const params={source:'openfoam-blockmesh',blockmesh_summary:{scale:.001,vertices,blocks,patches}}
  const w={geometry:{params}}
  assert.equal(plannedDomain(w),null)
  params.blockmesh_summary.preview_kind='uniform'
  assert.deepEqual(plannedDomain(w).size,[.3,.04,.01])
  const trial=plannedDomain(w,null,[36,18,3])
  assert.equal(trial.total,1944)
  assert.equal(trial.estimateOnly,true)
  assert.equal(plannedDomain(w).total,576)
  blocks[0].vertex_ids[0]=22
  assert.equal(plannedDomain(w),null)
})

test('free block rotation crosses the pole and retraces without changing the fitted scale',()=>{
  for(const dimensions of [{}, {length:.1,width:.1,height:.01}]) {
    const model=plannedDomain(box(),{case_path:'/channel',form:{...form,...dimensions}})
    for(const [w,h] of [[390,410],[700,225]]) {
      const frame=domainFrame(model,1,w,h)
      const before=JSON.stringify(frame)
      const start=initialBasis()
      let basis=start
      const trace=[[0,180],[0,60],[123,-35],[-37,11]]
      for(const [dx,dy] of trace) {
        const previous=basis
        basis=rotateDomain(basis,dx,dy)
        assert.notDeepEqual(basis,previous)
        if(dy===180) assert.ok(basis[1][2]>0, 'continued beyond vertical')
        for(const row of basis) assert.ok(Math.abs(Math.hypot(...row)-1)<1e-10)
        const {surface}=projectDomain(model,frame,basis,true)
        for(const face of surface) for(const point of face.points.split(' ')) {
          const [x,y]=point.split(',').map(Number)
          const units=Math.min(w/900,h/440)
          assert.ok(Math.abs(x-450)*units<w/2 && Math.abs(y-220)*units<h/2)
        }
      }
      for(const [dx,dy] of trace.reverse()) basis=rotateDomain(basis,-dx,-dy)
      assert.ok(basis.flat().every((value,i)=>Math.abs(value-start.flat()[i])<1e-10))
      assert.equal(JSON.stringify(frame),before)
    }
  }
})

import test from 'node:test'
import assert from 'node:assert/strict'
import {BoxGeometry, DoubleSide, Mesh, MeshBasicMaterial, OrthographicCamera, PerspectiveCamera, Vector3} from 'three'
import {readFileSync} from 'node:fs'
import {blockHit, blockRay, depthIntervals, domainBlocks, lineNormal, meshHit, projectRay, rayAt, samplingValidity,
  selectedBlocks, sectionPieces, sectionOutline, threeSamplingFrame} from '../src/utils/samplingPicking.js'
import reference from '../../harness/common/backward_step_reference.json' with {type:'json'}
import {initialBasis, rotateDomain, plannedDomain} from '../src/lib/blockDomain.js'

const close=(a,b,tol=1e-8)=>assert.ok(Math.abs(a-b)<tol, `${a} != ${b}`)
const bounds={min:[0,0,0],max:[1,1,1]}

test('Display rotation, zoom, stretch and SVG margins invert to a physical surface',()=>{
  const camera={basis:rotateDomain(initialBasis(),21,37),stretch:3,zoom:1.2,span:2,width:1300,height:450,scale:1000,center:[.15,.02,.005]}
  const xy=[.17,.025,.01]
  const [x,y]=camera.basis.map((r,i)=>.5+r.reduce((s,n,j)=>s+n*(xy[j]-camera.center[j])*(j===2?3:1),0)
    *camera.scale*camera.zoom*Math.min(camera.width/900,camera.height/440)/[camera.width,camera.height][i])
  const model={size:[.3,.04,.01],vertices:[[0,0,.01],[.3,0,.01],[.3,.04,.01],[0,.04,.01]],
    surface:[{indices:[0,1,2,3],patch:{name:'top'}}]}
  const picked=blockHit(blockRay(camera,x,y),model)
  assert.equal(picked.planar,true)
  picked.point.forEach((n,i)=>close(n,xy[i]))
  picked.normal.forEach((n,i)=>close(n,i===2?1:0))
  assert.equal(blockHit(blockRay(camera,0,0),model),null)
  assert.deepEqual(domainBlocks({...model,blocks:[{vertex_ids:[0,1,2,3]}]}),[])
})

test('STL measurements use full world transforms and the frontmost unclipped visible hit',()=>{
  for (const camera of [new PerspectiveCamera(55,1,.01,20),new OrthographicCamera(-1,1,1,-1,.01,20)]) {
    const mesh=new Mesh(new BoxGeometry(),new MeshBasicMaterial({side:DoubleSide}))
    mesh.position.set(0,0,.123456789)
    mesh.rotation.y=Math.PI/6
    mesh.scale.set(.9,1.8,.22)
    camera.position.set(0,0,3)
    camera.lookAt(0,0,0)
    const create=(meshes,clip)=>threeSamplingFrame({camera,meshes,clip,bounds,canvas:{getBoundingClientRect:()=>({width:400,height:400})}})
    const f=create([mesh]),ray=f.project(.5,.5)
    assert.equal(create([]),null)
    const hit=f.hit(ray,true)
    close(hit.point[2],.123456789+.11/Math.cos(Math.PI/6),1e-12)
    close(hit.normal[0],.5)
    assert.equal(hit.planar,true)
    const clipped=create([mesh],{normal:[0,0,-1],origin:[0,0,.1]}).hit(ray,true)
    close(clipped.point[2],.123456789-.11/Math.cos(Math.PI/6),1e-12)
    const normal=lineNormal(f.project(.5,.3),f.project(.5,.7))
    close(Math.abs(normal[0]),1)
    close(new Vector3(...normal).dot(new Vector3(...ray.direction)),0)
  }
})

test('Mesh picks use the nearest visible polygon and preserve the patch region and clipping',()=>{
  const polygon=(z,tilt=0)=>({getPoints:()=>({getData:()=>[0,0,z,1,0,z,1,1,z,0,1,z+tilt]}),getPolys:()=>({getData:()=>[4,0,1,2,3]})})
  const ray=projectRay([.2,.4,2],[.2,.4,-1])
  const entries=[['air/walls',polygon(.5)],['aluminium/walls',polygon(.9)]]
  const hit=meshHit(ray,entries)
  assert.equal(hit.region,'aluminium')
  assert.equal(hit.planar,true)
  close(hit.point[2],.9)
  assert.equal(meshHit(ray,entries,{origin:[0,0,.6],normal:[0,0,-1]}).patch,'air/walls')
  assert.equal(meshHit(ray,[['skew',polygon(.5,.2)]]).planar,false)
  assert.equal(meshHit(ray,[],null),null)
})

test('Ventola region checks separate adjacent air gaps from fins, base and exterior',()=>{
  const input=readFileSync(new URL('../../examples/tutorial-projects/electronics-cooling-ventola/case/system/blockMeshDict',import.meta.url),'utf8')
  const vertices=input.split('vertices (')[1].split(');')[0].trim().split(/\r?\n/).map(line=>line.slice(1,-1).split(' ').map(Number))
  const blocks=[...input.matchAll(/hex \(([^)]+)\) (air|aluminium) /g)].map(([,ids,region])=>{
    const corners=ids.split(' ').map(id=>vertices[id])
    return {region,min:corners[0],max:corners[6]}
  })
  assert.equal(blocks.length,397)
  const ray=projectRay([.01,-.1,.01],[.01,.1,.01])
  const segments=depthIntervals(ray,selectedBlocks(blocks,'air'))
  assert.ok(segments.length>10)
  const [lo,hi]=segments[1]
  const point={kind:'point',region:'air',origin:rayAt(ray,(lo+hi)/2)}
  close(point.origin[1],(-.0197-.017592307692)/2)
  assert.equal(samplingValidity(point,blocks),'')
  assert.equal(samplingValidity({...point,region:'aluminium'},blocks),'outside')
  assert.equal(samplingValidity({...point,region:'plate'},blocks),'differentRegion')
  assert.equal(samplingValidity({...point,origin:[.01,0,-.001]},blocks),'outside')
  const section={kind:'plane',region:'air',origin:[.06,0,0],normal:[1,0,0]}
  assert.equal(samplingValidity(section,blocks),'')
  assert.equal(samplingValidity({...section,region:'aluminium'},blocks),'noIntersection')
  assert.equal(samplingValidity({...section,origin:[1,0,0]},blocks),'noIntersection')
  assert.equal(samplingValidity({...section,normal:[0,0,0]},blocks),'invalidNormal')
  const clipped=depthIntervals(ray,selectedBlocks(blocks,'air'),{origin:[0,0,0],normal:[0,1,0]})
  assert.ok(clipped[0][0]>=.1)
})


test('The backward step excludes the cutout and shared block faces in a section',()=>{
  const template='backwardFacingStep2D-v2206'
  const model=plannedDomain({geometry:{params:{source:'blockmesh'}},configurationDraft:{
    editor_origin:'backward_step_v1',boundaries:reference.patches.map(p=>({name:p.name})),backward_step:{template,step_height_m:.01,cells:[10,10,10,10,10,10]}}})
  const blocks=domainBlocks(model)
  assert.equal(blocks.length,6)
  const first=blocks[0], next=blocks[1], x=first.max[0]
  close(x,next.min[0])
  const section={kind:'plane',origin:[x,0,0],normal:[1,0,0]}
  const polygons=sectionPieces(section,blocks)
  assert.equal(polygons.length,1)
  assert.ok(polygons[0].every(([a,b])=>a===x && b>=first.min[1]))
  assert.equal(samplingValidity({kind:'point',origin:[x,first.min[1]-.001,0]},blocks),'outside')
  const lower=blocks[3], upper=blocks[5]
  const ray=projectRay([.29,-1,.005],[.29,1,.005])
  const top=(.03125+.01)/2
  const lowerEnd=depthIntervals(ray,[lower])[0][1]
  close(rayAt(ray,lowerEnd)[1],top)
  close(depthIntervals(ray,[upper])[0][0],lowerEnd)
  const pair=sectionPieces({...section,origin:[.29,0,0]},[lower,upper])
  assert.equal(pair.length,2)
  assert.equal(sectionOutline(pair).length,6)
  const sloped=sectionPieces({...section,origin:[.29,0,0]},[lower])
  close(Math.max(...sloped[0].map(point=>point[1])),top)
  assert.equal(samplingValidity({kind:'point',origin:[.29,top+.0001,.005]},[lower]),'outside')
  const twisted=structuredClone(model)
  const ids=twisted.blocks[0].vertex_ids
  ;[ids[0],ids[1]]=[ids[1],ids[0]]
  assert.deepEqual(domainBlocks(twisted),[])
})

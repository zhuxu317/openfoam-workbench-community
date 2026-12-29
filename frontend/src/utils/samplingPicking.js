import { Box3, Ray, Vector3, Raycaster, Matrix3, Triangle } from 'three'
import { hexFaces } from '../lib/blockDomain.js'
import { finitePoint, validNormal, samplingGeometry, samplingIssue } from './postProcessingObjects.js'

const v = p => new Vector3(...p)
const axes = [0, 1, 2]
const normalOf = (a,b,c) => Triangle.getNormal(a,b,c,new Vector3())
const regionName = name => !name || name === 'region0' ? '' : name
const validBox = b => finitePoint(b?.min) && finitePoint(b.max) && b.min.every((n,i) => n < b.max[i])
export const span = b => v(b.min).distanceTo(v(b.max))
export const epsilon = b => span(b) * 1e-7
export const inBox = (point,b,tol=epsilon(b)) => point.every((p,i)=>b.min[i]-tol <= p && p <= b.max[i]+tol) &&
  (!b.planes || b.planes.every(plane=>passesClip(point,plane,tol)))
export const selectedBlocks = (blocks,region) => (blocks || []).filter(b=>validBox(b) && regionName(b.region)===regionName(region))

export function domainBlocks(model) {
  if (!model?.blocks?.length) return []
  const rows = model.blocks.map(block=>{
    const pts = block.vertex_ids.map(id=>model.vertices[id])
    const b = new Box3().setFromPoints(pts.map(v))
    if (pts.length!==8 || new Set(pts.map(p=>p.join(','))).size!==8) return null
    const planes=[], tol=b.min.distanceTo(b.max)*1e-9
    // An oblique internal face is valid (e.g. backward step). All six faces
    // must be planar and their inward half-spaces must contain the full cell.
    for (const ids of hexFaces) {
      const [a,c,d]=ids.map(i=>v(pts[i]))
      const normal=normalOf(a,d,c)
      if (!normal.lengthSq() || pts.some((p,i)=>{
        const distance=normal.dot(v(p).sub(a))
        return ids.includes(i) ? Math.abs(distance)>tol : distance<=tol
      })) return null
      planes.push({origin:a.toArray(),normal:normal.toArray()})
    }
    return {min:b.min.toArray(),max:b.max.toArray(),region:'',planes,
      hexCorners:[0,1,3,2,4,5,7,6].map(id=>pts[id])}
  })
  return rows.every(validBox) ? rows : []
}

// Use section pieces from qualified blocks only. Coincident shared faces
// would otherwise be drawn twice at a block interface.
export function sectionPieces(location,blocks) {
  if (location?.kind!=='plane' || samplingIssue(location)) return []
  const polygons=new Map()
  for (const box of selectedBlocks(blocks,location.region)) {
    const points=samplingGeometry(location,box)?.points
    if (points?.length>=3) polygons.set(points.map(p=>p.join(',')).sort().join(';'),points)
  }
  return [...polygons.values()]
}

export function sectionOutline(pieces) {
  const edges=new Map()
  for (const poly of pieces) {
    for (let i=0;i<poly.length;i++) {
      const a=poly[i], b=poly[(i+1)%poly.length]
      const key=[a.join(','),b.join(',')].sort().join(';')
      if (edges.has(key)) edges.delete(key)
      else edges.set(key,[a,b])
    }
  }
  return [...edges.values()]
}

export function samplingValidity(location, blocks, bounds) {
  if (!location || location.kind==='patch') return ''
  const issue = samplingIssue(location)
  if (issue) return issue
  const region = selectedBlocks(blocks,location.region)
  if (blocks?.length && !region.length) return 'differentRegion'
  const boxes = region.length ? region : validBox(bounds) ? [bounds] : []
  if (!boxes.length) return ''
  if (location.kind==='point') return boxes.some(b=>inBox(location.origin,b)) ? '' : 'outside'
  return boxes.some(b=>(samplingGeometry(location,b)?.points.length || 0)>=3) ? '' : 'noIntersection'
}

export function rayAt(ray,t) {
  return ray.origin.map((x,i)=>x+t*ray.direction[i])
}

// Intersect each qualified block independently. A single interval spanning the
// bounding box could put a fluid probe inside a solid fin or a step.
export function depthIntervals(ray,blocks,clip) {
  const intervals = []
  for (const b of blocks) {
    let lo=0, hi=ray.far ?? Infinity
    const trim=(origin,delta,min,max)=>{
      if (Math.abs(delta)<1e-14) {
        if (origin<min || origin>max) hi=-1
        return
      }
      const a=(min-origin)/delta, c=(max-origin)/delta
      lo=Math.max(lo,Math.min(a,c))
      hi=Math.min(hi,Math.max(a,c))
    }
    for (const i of axes) trim(ray.origin[i],ray.direction[i],b.min[i],b.max[i])
    const trimPlane=p=>trim(v(ray.origin).sub(v(p.origin)).dot(v(p.normal)), v(ray.direction).dot(v(p.normal)), 0, Infinity)
    b.planes?.forEach(trimPlane)
    if (clip) trimPlane(clip)
    if (hi-lo>epsilon(b)) intervals.push([lo,hi])
  }
  const merged=[]
  for (const [lo,hi] of intervals.sort((a,b)=>a[0]-b[0])) {
    const last=merged.at(-1)
    if (last && lo<=last[1]+(hi-lo)*1e-9) last[1]=Math.max(hi,last[1])
    else merged.push([lo,hi])
  }
  return merged
}

export function projectRay(a,b) {
  const dir=v(b).sub(v(a))
  return {origin:a,direction:dir.clone().normalize().toArray(),far:dir.length()}
}
export function blockRay(camera,u,w) {
  const {basis,zoom,stretch,center,scale,width,height}=camera
  const k = Math.min(width/900,height/440)*zoom*scale
  const point=center.map((c,i)=>c+((u-.5)*width*basis[0][i]+(w-.5)*height*basis[1][i])/(k*(i===2?stretch:1)))
  const direction=v(basis[2].map((x,i)=>-x/(i===2?stretch:1))).normalize()
  const front=v(point).addScaledVector(direction,-camera.span)
  return projectRay(front.toArray(),v(point).addScaledVector(direction,camera.span).toArray())
}
export function blockHit(ray,model) {
  const cast=new Ray(v(ray.origin),v(ray.direction)), point=new Vector3()
  let nearest=null
  for (const {indices,patch} of model.surface) {
    const [a,b,c,d]=indices.map(i=>v(model.vertices[i]))
    const normal=normalOf(a,b,c)
    if (!cast.intersectTriangle(a,b,c,false,point) && !cast.intersectTriangle(a,c,d,false,point)) continue
    const distance=point.distanceTo(cast.origin)
    if (!nearest || distance<nearest.distance) nearest={point:point.toArray(),normal:normal.toArray(),patch:patch.name,
      planar:validNormal(normal.toArray()) && Math.abs(normal.dot(d.sub(a))) < Math.hypot(...model.size)*1e-8,distance}
  }
  return nearest
}

export function passesClip(point,clip,tolerance=1e-9) {
  return !clip || v(point).sub(v(clip.origin)).dot(v(clip.normal)) >= -tolerance
}

// A single tessellated triangle on a cylinder does not identify a planar face.
// Require an adjacent coplanar facet and reject smoothly changing neighbours.
function planarSurface(hit,bounds) {
  const {object,face}=hit
  const {index,attributes:{position}}=object.geometry
  const vertex=i=>new Vector3().fromBufferAttribute(position,i).applyMatrix4(object.matrixWorld)
  const facePoints=[face.a,face.b,face.c].map(vertex)
  const normal=normalOf(...facePoints), tol=epsilon(bounds)
  if (!normal.lengthSq()) return false
  let neighbour=false
  const count=index?.count ?? position.count
  for (let i=0;i<count;i+=3) {
    if (i===hit.faceIndex*3) continue
    const points=axes.map(j=>vertex(index ? index.getX(i+j) : i+j))
    if (points.filter(p=>facePoints.some(q=>p.distanceTo(q)<=tol)).length!==2) continue
    const cosine=Math.abs(normal.dot(normalOf(...points)))
    if (cosine>1-1e-8 && points.every(p=>Math.abs(normal.dot(p.sub(facePoints[0])))<=tol)) neighbour=true
    else if (cosine>.94) return false
  }
  return neighbour
}

export function threeSamplingFrame({camera,snapshot,meshes,canvas,clip,bounds,capture}) {
  if (!camera || !canvas || !meshes.length || !validBox(bounds)) return null
  const eye=camera.clone()
  eye.updateMatrixWorld()
  const surfaces=meshes.map(m=>{
    m.updateWorldMatrix(true,false)
    return [m.uuid,m.geometry.uuid,m.geometry.attributes.position.version,...m.matrixWorld.elements]
  })
  const rect=canvas.getBoundingClientRect()
  return {
    mode:'geometry',rect,capture,clip,bounds,identity:JSON.stringify(surfaces),
    camera:{...snapshot,near:eye.near,far:eye.far,aspect:eye.aspect,zoom:eye.zoom},
    project(u,w){
      const at=z=>new Vector3(u*2-1,1-w*2,z).unproject(eye).toArray()
      return projectRay(at(-1),at(1))
    },
    hit(ray,checkPlane){
      const picker=new Raycaster(v(ray.origin),v(ray.direction),0,ray.far)
      const first=picker.intersectObjects(meshes,false).find(h=>passesClip(h.point.toArray(),clip))
      if (!first?.face) return null
      const normal=first.face.normal.clone().applyNormalMatrix(new Matrix3().getNormalMatrix(first.object.matrixWorld))
      const info=first.object.userData
      return {point:first.point.toArray(),normal:normal.toArray(),distance:first.distance,
        patch:info.patchId || info.moduleName || info.name || first.object.name || '',
        planar:checkPlane && planarSurface(first,bounds)}
    },
  }
}

// Scan visible VTK polygons in world metres. Using a picker's first actor can
// mix the cell index of one overlapping regional actor with another's points.
export function meshHit(ray,patches,clip) {
  const cast=new Ray(v(ray.origin),v(ray.direction)), point=new Vector3()
  let nearest=null
  const a=new Vector3(), b=new Vector3(), c=new Vector3()
  for (const [name,data] of patches) {
    const points=data.getPoints().getData(), ids=data.getPolys().getData()
    for (let offset=0;offset<ids.length;) {
      const size=ids[offset++], end=offset+size
      a.fromArray(points,ids[offset]*3)
      for(let j=offset+1;j+1<end;j++) {
        b.fromArray(points,ids[j]*3)
        c.fromArray(points,ids[j+1]*3)
        if (!cast.intersectTriangle(a,b,c,false,point) || !passesClip(point.toArray(),clip)) continue
        const distance=point.distanceTo(cast.origin)
        if (distance>ray.far || nearest && distance>=nearest.distance) continue
        const normal=normalOf(a,b,c), tol=Math.max(a.distanceTo(b),b.distanceTo(c))*1e-6
        let planar=normal.lengthSq()>0
        for(let i=offset;i<end && planar;i++)
          planar=Math.abs(new Vector3().fromArray(points,ids[i]*3).sub(a).dot(normal))<=tol
        nearest={point:point.toArray(),distance,normal:normal.toArray(),patch:name,
          region:name.includes('/')?name.split('/')[0]:'',planar}
      }
      offset=end
    }
  }
  return nearest
}

export function lineNormal(start,end) {
  const delta=v(end.origin).sub(v(start.origin))
  return delta.cross(v(start.direction)).normalize().toArray()
}

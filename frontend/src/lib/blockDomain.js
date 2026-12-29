import step from '../../../harness/common/backward_step_reference.json' with { type: 'json' }
import { cellCount } from './meshResolution.js'

export function formatDomainSize(metres) {
  return metres.map(value => Number((value * 1000).toPrecision(6))).join(' × ') + ' mm'
}

const sides = ['xmin','xmax','ymin','ymax','zmin','zmax']
const corners = [[0,0,0],[1,0,0],[1,1,0],[0,1,0],[0,0,1],[1,0,1],[1,1,1],[0,1,1]]
export const hexFaces = [[0,4,7,3],[1,2,6,5],[0,1,5,4],[3,7,6,2],[0,3,2,1],[4,5,6,7]]
const key = ids => [...ids].sort((a,b)=>a-b).join(',')
const point = xyz => Array.isArray(xyz) && xyz.length===3 && xyz.every(Number.isFinite)
const direction = (a,b) => corners[a].findIndex((n,i)=>n!==corners[b][i])

// Pair by vertex identity, never by projected coordinates or a bounding box.
export function exterior(vertices, blocks, patches) {
  if (!vertices?.length || !vertices.every(point) || !blocks?.length || !patches?.length) return null
  const map = new Map()
  let total = 0
  for (const {vertex_ids: ids, cell_counts: cells} of blocks) {
    if (ids?.length!==8 || new Set(ids).size!==8 || !ids.every(i=>Number.isInteger(i)&&vertices[i]) ||
        !cellCount('box',cells)) return null
    total+=cellCount('box',cells)
    for (const face of hexFaces) {
      const indices=face.map(i=>ids[i]), id=key(indices)
      if (map.has(id)) {
        if (map.get(id)===null) return null
        map.set(id,null)
      } else map.set(id,{id,indices,grid:[cells[direction(face[0],face[1])],cells[direction(face[0],face[3])]]})
    }
  }
  const surface=[]
  for(const patch of patches) {
    if (!patch.name || !patch.source_faces?.length) return null
    for(const indices of patch.source_faces) {
      const id=key(indices), face=map.get(id)
      if (!face) return null
      surface.push({...face,patch})
      map.delete(id)
    }
  }
  if ([...map.values()].some(Boolean) || !Number.isSafeInteger(total)) return null
  const axes=[0,1,2].map(i=>vertices.map(v=>v[i]))
  const min=axes.map(a=>Math.min(...a)), size=axes.map((a,i)=>Math.max(...a)-min[i])
  if(size.some(n=>n<=0 || !Number.isFinite(n))) return null
  return {vertices,blocks,patches,surface,total,min,size}
}

export function plannedDomain(workflow, context, trial) {
  const params=workflow.geometry?.params
  if(!['blockmesh','openfoam-blockmesh'].includes(params?.source)) return null
  const base=workflow.configurationDraft
  const current=context?.case_path===workflow.geometry.case_path ? context : null
  const config=current?.configuration || base
  const patchInfo=b=>({name:b.name,role:b.parameters?.role?.value,velocity:b.parameters?.velocity?.value,
    pressure:b.parameters?.pressure?.value,unit:b.parameters?.pressure?.unit})
  if (base?.editor_origin==='manual_box_v1' && !base.geometry?.boxes?.length) {
    if (current?.invalid || config?.geometry?.boxes?.length) return null
    const f=current?.form
    const low=config.geometry?.domain_min_m || params.domain_bounds?.min
    const high=f ? [f.length,f.width,f.height] : config.geometry?.domain_max_m || params.domain_bounds?.max
    if(!point(low)||!point(high)||low.some((n,i)=>n>=high[i])) return null
    const counts=f ? [f.nx,f.ny,f.nz] : config.parameters?.mesh_cells?.value
    const patches=sides.map((side,i)=>{
      const b=config.boundaries?.find(x=>x.target===side)
      return b ? {...patchInfo(b),source_faces:[hexFaces[i]]} : {}
    })
    return exterior(corners.map(v=>v.map((n,i)=>n?high[i]:low[i])),
      [{vertex_ids:corners.map((_,i)=>i),cell_counts:counts}],patches)
  }
  if(base?.editor_origin==='backward_step_v1') {
    const spec=config.backward_step
    if(!spec || spec.template!=='backwardFacingStep2D-v2206' || !(spec.step_height_m>0) || !cellCount('step',spec.cells)) return null
    const [a,b,c,d,u,l]=spec.cells
    const counts=[[a,u,1],[b,u,1],[c,l,1],[d,l,1],[c,u,1],[d,u,1]]
    return exterior(step.vertices_h.map(v=>v.map(n=>n*spec.step_height_m)),
      step.blocks.map((ids,i)=>({vertex_ids:ids,cell_counts:counts[i]})),
      step.patches.map(p=>({...patchInfo(config.boundaries?.find(b=>b.name===p.name) || {}),source_faces:p.faces})))
  }
  const summary=params.blockmesh_summary
  if(summary?.preview_kind!=='uniform') return null
  const estimating=summary.blocks.length===1 && trial && trial.join()!==summary.blocks[0].cell_counts.join()
  const blocks=estimating ? [{...summary.blocks[0],cell_counts:trial}] : summary.blocks
  const model=exterior(summary.vertices,blocks,summary.patches.map(p=>({...p,role:p.mesh_patch_type})))
  return model && estimating ? {...model,estimateOnly:true} : model
}

export function initialBasis(yaw=.48,pitch=.62) {
  const c=Math.cos(yaw), s=Math.sin(yaw), t=Math.cos(pitch), u=Math.sin(pitch)
  return [[c,s,0],[s*u,-c*u,-t],[s*t,-c*t,u]]
}
const dot=(r,p)=>r[0]*p[0]+r[1]*p[1]+r[2]*p[2]
export function rotateDomain(basis,dx,dy) {
  const length=Math.hypot(dx,dy)
  if(!length)return basis
  // Left-compose the incremental rotation, using CSS pixels in screen coordinates.
  const a=-dy/length,b=dx/length,c=Math.cos(length*.009),s=Math.sin(length*.009),k=1-c
  const R=[[c+a*a*k,a*b*k,b*s],[a*b*k,c+b*b*k,-a*s],[-b*s,a*s,c]]
  const columns=[0,1,2].map(i=>basis.map(row=>row[i]))
  return R.map(row=>columns.map(col=>dot(row,col)))
}

// Keep one scale throughout a drag. A sphere around the centred block fits even
// when the longest dimension rotates into the short side of the viewport.
export function domainFrame(domain,stretch=1,width=900,height=440) {
  const center=domain.min.map((m,i)=>m+domain.size[i]*.5)
  const vertices=domain.vertices.map(p=>p.map((v,i)=>(v-center[i])*(i===2?stretch:1)))
  const radius=Math.max(...vertices.map(v=>Math.hypot(...v)))
  const available=.47*Math.min(width,height)/Math.min(width/900,height/440)
  const halfSpan=row=>Math.max(...vertices.map(v=>Math.abs(dot(v,row))))
  const [x,y]=initialBasis()
  return {vertices,scale:Math.min(380/halfSpan(x),172/halfSpan(y),available/radius)}
}

export function projectDomain(domain,frame,basis,grid) {
  const raw=frame.vertices.map(v=>basis.map(r=>dot(r,v)))
  const pts=raw.map(([x,y])=>[450+x*frame.scale,220+y*frame.scale])
  const lerp=(a,b,f)=>a.map((v,i)=>v+(b[i]-v)*f)
  const stride=Math.max(1,Math.ceil(domain.surface.reduce((n,f)=>n+f.grid[0]+f.grid[1],0)/4000))
  const surface=domain.surface.map(face=>{
    const [a,b,c,d]=face.indices.map(i=>pts[i])
    const front=(b[0]-a[0])*(d[1]-a[1])-(b[1]-a[1])*(d[0]-a[0])<0
    const lines=[]
    if(grid && front) {
      const subdivide=(a,b,c,d,n)=>{
        for(let i=stride;i<n;i+=stride) lines.push('M'+lerp(a,b,i/n)+'L'+lerp(d,c,i/n))
      }
      subdivide(a,b,c,d,face.grid[0])
      subdivide(a,d,c,b,face.grid[1])
    }
    return {...face,points:[a,b,c,d].join(' '),front,lines:lines.join(''),depth:face.indices.reduce((n,i)=>n+raw[i][2],0)}
  }).sort((a,b)=>a.depth-b.depth)
  return {surface, stride}
}

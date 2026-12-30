import * as THREE from 'three'
import { setupText as tr } from '../utils/guidedSetup.js'

export const layerOptions=()=>[
  {id:'air/inlet',name:tr('Inlet','入口'),color:'#087b74'},
  {id:'air/outlet',name:tr('Outlet','出口'),color:'#275ba6'},
  {id:'aluminium',name:tr('Aluminium','铝散热器'),color:'#354e69'},
  {id:'aluminium/heat_source',name:tr('Heater','加热面'),color:'#a5420b'}
].map(x=>({...x,visible:true,named:true}))

export function planPorts(scene, heater, rows) {
  const objects = new Map()
  const center=new THREE.Vector3()
  const box=new THREE.Box3()
  for (const plane of heater.ports){
    const id='air/'+plane.name
    const color=rows.find(r=>r.id===id).color
    const bound=new THREE.Box3(new THREE.Vector3(...plane.min),new THREE.Vector3(...plane.max))
    const size=bound.getSize(new THREE.Vector3())
    box.union(bound)
    const port=new THREE.Mesh(new THREE.PlaneGeometry(size.z,size.y),new THREE.MeshBasicMaterial({
      color,side:THREE.DoubleSide,opacity:.32,transparent:true,depthWrite:false}))
    port.rotation.y=Math.PI/2
    port.position.copy(bound.getCenter(new THREE.Vector3()))
    port.add(new THREE.LineSegments(new THREE.EdgesGeometry(port.geometry),new THREE.LineBasicMaterial({color})))
    objects.set(id,port)
    scene.add(port)
  }
  const frame=new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(...box.getSize(new THREE.Vector3()).toArray())),
    new THREE.LineBasicMaterial({color:'#7797b9',opacity:.58,transparent:true}))
  frame.position.copy(box.getCenter(center))
  const axis=objects.get('air/outlet').position.clone().sub(objects.get('air/inlet').position)
  const span=box.getSize(new THREE.Vector3()).length()
  const arrow=new THREE.ArrowHelper(axis.normalize(),objects.get('air/inlet').position.clone(),span*.16,0x087b74,span*.03,span*.016)
  scene.add(frame,arrow)
  return {objects,frame,arrow,span,center,dispose(){
    for(const o of [frame,...objects.values()])o.traverse(item=>{item.geometry.dispose();item.material.dispose()})
    arrow.dispose()
  }}
}

export function projectLabels(camera,anchors,width,height,rows,selected){
  const result=[]
  for(const row of [...rows].sort((a,b)=>Number(b.id===selected)-Number(a.id===selected))){
    const point=anchors.get(row.id)
    if(!row.visible||!row.named||!point)continue
    const p=point.clone().project(camera)
    if(Math.max(Math.abs(p.x),Math.abs(p.y),Math.abs(p.z))>1)continue
    const x=(p.x+1)*width/2, y=(1-p.y)*height/2
    const left=Math.max(4,Math.min(width-96,x-46))
    for (const margin of [-43,20,-76,53,86]){
      const top=y+margin
      if(top<47||top+30>height-22||result.some(v=>Math.abs(v.left-left)<96&&Math.abs(v.top-top)<32))continue
      result.push({...row,left,top,x,y,active:selected===row.id})
      break
    }
  }
  return result
}

export function captureLabels(ctx,labels,scale){
  ctx.save()
  ctx.scale(scale,scale)
  ctx.font='600 12px system-ui'
  ctx.textAlign='center'
  for(const {x,y,left,top,name,color,active} of labels){
    ctx.strokeStyle=color
    ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(left+46,top+13);ctx.stroke()
    ctx.fillStyle=active?color:'#ffffff'
    ctx.fillRect(left,top,92,26);ctx.strokeRect(left,top,92,26)
    ctx.fillStyle=active?'#fff':color;ctx.fillText(name,left+46,top+17,88)
  }
  ctx.restore()
}

<script setup>
import {onMounted,onBeforeUnmount,ref,watch} from 'vue'
import * as THREE from 'three'
import {OrbitControls} from 'three/examples/jsm/controls/OrbitControls.js'
import {computeBoundsTree,disposeBoundsTree,acceleratedRaycast} from 'three-mesh-bvh'
import {uiText as t} from '../i18n/index.js'
import {boundaryRegionColors as palette} from '../lib/boundaryRegionColors.js'
const props=defineProps({triangles:{type:Array,default:()=>[]},regions:{type:Array,default:()=>[]},selection:{type:Array,default:()=>[]},mode:{type:String,default:'plane'},isolated:{type:Boolean,default:false},focused:{type:Number,default:-1},disabled:{type:Boolean,default:false}})
const emit=defineEmits(['pick','box','selecting'])
const host=ref(null),rectangle=ref(null),selecting=ref(false),progress=ref(0),selectionError=ref(false),renderedCount=ref(0)
const colors=palette.map(color=>new THREE.Color(color)),selectedColor=new THREE.Color('#facc15'),defaultColor=new THREE.Color('#b6c0ce')
const ray=new THREE.Raycaster(),pointer=new THREE.Vector2(),projected=new THREE.Vector3()
ray.firstHitOnly=true
let renderer,scene,camera,controls,object,observer,frame,down,selectionGeneration=0,wasIsolated=false,needsRender=true
function cancelBox(){selectionGeneration++;down=null;rectangle.value=null;if(selecting.value){selecting.value=false;emit('selecting',false)}}
function owners(){
 const groups=new Int16Array(props.triangles.length);groups.fill(-1)
 props.regions.forEach((r,group)=>(r.triangles||[]).forEach(i=>{if(groups[i]===-1)groups[i]=group}))
 return groups
}
function colorize(groups=owners()){
 if(!object)return
 const selected=new Set(props.selection),attribute=object.geometry.getAttribute('color'),values=attribute.array
 object.userData.ids.forEach((id,index)=>{
  const group=groups[id],color=(selected.has(id)||props.focused===group&&group>=0)?selectedColor:group>=0?colors[group%colors.length]:defaultColor
  for(let vertex=0;vertex<3;vertex++){const offset=index*9+vertex*3;values[offset]=color.r;values[offset+1]=color.g;values[offset+2]=color.b}
 });attribute.needsUpdate=true;needsRender=true
}
function requestRender(){needsRender=true}
function disposeObject(){if(object){scene.remove(object);disposeBoundsTree.call(object.geometry);object.geometry.dispose();object.material.dispose();object=null}}
function rebuild(){
 if(!scene)return
 cancelBox();disposeObject()
 const positions=[],ids=[],centers=[],selected=new Set(props.selection),groups=owners()
 props.triangles.forEach((triangle,id)=>{
  if(props.isolated && !(props.focused>=0?groups[id]===props.focused:selected.has(id)))return
  for(const point of triangle)positions.push(...point)
  centers.push(...[0,1,2].map(d=>(triangle[0][d]+triangle[1][d]+triangle[2][d])/3));ids.push(id)
 })
 const geometry=new THREE.BufferGeometry();geometry.setAttribute('position',new THREE.Float32BufferAttribute(positions,3));geometry.setAttribute('color',new THREE.Float32BufferAttribute(new Float32Array(positions.length),3));geometry.computeVertexNormals()
 // Indirect mode preserves source triangle order: BVH indices must never become partition IDs.
 if(ids.length)computeBoundsTree.call(geometry,{indirect:true})
 object=new THREE.Mesh(geometry,new THREE.MeshStandardMaterial({vertexColors:true,side:THREE.DoubleSide,roughness:.8}));object.raycast=acceleratedRaycast;object.userData={ids,centers};scene.add(object);renderedCount.value=ids.length;colorize(groups);wasIsolated=props.isolated
}
function updateColors(){cancelBox();if(props.isolated||wasIsolated)rebuild();else colorize();wasIsolated=props.isolated}
function fit(axis){
 if(!props.triangles.length)return
 cancelBox()
 const box=new THREE.Box3(),point=new THREE.Vector3();props.triangles.forEach(triangle=>triangle.forEach(p=>box.expandByPoint(point.set(...p))))
 const center=box.getCenter(new THREE.Vector3()),size=box.getSize(new THREE.Vector3()).length()||1
 camera.position.copy(center).add(new THREE.Vector3(...(axis||[1.4,-1.7,1.2])).normalize().multiplyScalar(size*1.6));camera.near=size/10000;camera.far=size*100;camera.updateProjectionMatrix();controls.target.copy(center);controls.update();needsRender=true
}
function point(event){const r=host.value.getBoundingClientRect();return {x:event.clientX-r.left,y:event.clientY-r.top}}
function hitAt(p,updateCamera=true,r=host.value.getBoundingClientRect()){
 if(updateCamera)camera.updateMatrixWorld()
 pointer.set(p.x/r.width*2-1,1-p.y/r.height*2);ray.setFromCamera(pointer,camera)
 const hit=ray.intersectObject(object)[0];return hit?{triangle:object.userData.ids[hit.faceIndex],point:hit.point.toArray()}:null
}
function start(event){
 if(props.disabled||selecting.value||event.target!==renderer?.domElement||props.mode==='orbit'||event.button!==0)return
 host.value.focus({preventScroll:true});down=point(event);if(props.mode==='box')rectangle.value={left:down.x,top:down.y,width:0,height:0};host.value.setPointerCapture(event.pointerId)
}
function move(event){if(!down||props.mode!=='box')return;const p=point(event);rectangle.value={left:Math.min(p.x,down.x),top:Math.min(p.y,down.y),width:Math.abs(p.x-down.x),height:Math.abs(p.y-down.y)}}
async function selectBox(p,origin){
 cancelBox();const token=++selectionGeneration;selecting.value=true;progress.value=0;selectionError.value=false;emit('selecting',true)
 const r=host.value.getBoundingClientRect(),indices=[],ids=object.userData.ids,centers=object.userData.centers
 const lowerX=Math.min(p.x,origin.x),upperX=Math.max(p.x,origin.x),lowerY=Math.min(p.y,origin.y),upperY=Math.max(p.y,origin.y),q={x:0,y:0}
 const started=performance.now();let batchStarted=started
 camera.updateMatrixWorld()
 await new Promise(requestAnimationFrame)
 for(let i=0;i<ids.length;i++){
  if(token!==selectionGeneration||props.disabled)return
  projected.set(centers[i*3],centers[i*3+1],centers[i*3+2]).project(camera);q.x=(projected.x+1)*r.width/2;q.y=(1-projected.y)*r.height/2
  if(projected.z>=-1&&projected.z<1&&q.x>=lowerX&&q.x<=upperX&&q.y>=lowerY&&q.y<=upperY&&hitAt(q,false,r)?.triangle===ids[i])indices.push(ids[i])
  if(performance.now()-batchStarted>=8){
   progress.value=i+1
   if(performance.now()-started>5000){selectionError.value=true;cancelBox();return}
   await new Promise(requestAnimationFrame);batchStarted=performance.now()
  }
 }
 if(token!==selectionGeneration||props.disabled)return
 selecting.value=false;emit('selecting',false);emit('box',indices)
}
function end(event){
 if(!down)return
 const p=point(event),origin=down;down=null;rectangle.value=null
 if(props.disabled||selecting.value)return
 if(props.mode==='box'&&Math.hypot(p.x-origin.x,p.y-origin.y)>4)void selectBox(p,origin)
 else{const hit=hitAt(p);if(hit)emit('pick',{...hit,mode:props.mode})}
}
onMounted(()=>{
 scene=new THREE.Scene();scene.background=new THREE.Color('#edf2f8');scene.add(new THREE.HemisphereLight(0xffffff,0x607080,3));const light=new THREE.DirectionalLight(0xffffff,2);light.position.set(3,-4,6);scene.add(light)
 camera=new THREE.PerspectiveCamera(40,1,.001,10000);renderer=new THREE.WebGLRenderer({antialias:true,preserveDrawingBuffer:true});renderer.setPixelRatio(Math.min(devicePixelRatio,2));host.value.prepend(renderer.domElement);controls=new OrbitControls(camera,renderer.domElement);controls.enableDamping=true;controls.addEventListener('change',requestRender)
 let width=0,height=0
 const resize=()=>{const rect=host.value.getBoundingClientRect();if(width===rect.width&&height===rect.height)return;cancelBox();width=rect.width;height=rect.height;renderer.setSize(width,height);camera.aspect=width/height;camera.updateProjectionMatrix();needsRender=true}
 observer=new ResizeObserver(resize);observer.observe(host.value);rebuild();fit();resize()
 const draw=()=>{frame=requestAnimationFrame(draw);controls.enabled=!props.disabled&&!selecting.value&&props.mode==='orbit';if(!selecting.value)controls.update();if(needsRender){renderer.render(scene,camera);needsRender=false}};draw()
})
watch(()=>[props.regions.map(r=>r.triangles),props.selection,props.focused,props.isolated],updateColors)
watch(()=>props.triangles,()=>{rebuild();fit()})
watch(()=>props.disabled,disabled=>{if(disabled)cancelBox();if(controls)controls.enabled=!disabled&&props.mode==='orbit'},{flush:'sync'})
onBeforeUnmount(()=>{cancelBox();cancelAnimationFrame(frame);observer?.disconnect();controls?.removeEventListener('change',requestRender);controls?.dispose();disposeObject();renderer?.dispose()})
</script>
<template>
 <div ref="host" class="region-scene" tabindex="0" data-testid="boundary-region-canvas" :data-triangle-count="renderedCount" @pointerdown.capture="start" @pointermove="move" @pointerup="end" @pointercancel="cancelBox" @keydown.esc.stop="cancelBox">
  <div v-if="rectangle" class="pick-box" :style="Object.fromEntries(Object.entries(rectangle).map(([k,v])=>[k,v+'px']))" />
  <div v-if="selecting" class="box-progress" data-testid="boundary-box-progress" role="status"><p>{{t('geometry.boundaryRegions_selecting',{done:progress,total:renderedCount})}}</p><button type="button" @click="cancelBox">{{t('geometry.boundaryRegions_cancelSelection')}}</button></div>
  <p v-if="selectionError" class="box-progress" role="alert">{{t('geometry.boundaryRegions_selectionTimeout')}}</p>
  <div class="region-views"><button v-for="[name,axis] in [['+X',[1,0,0]],['−X',[-1,0,0]],['+Y',[0,1,0]],['−Y',[0,-1,0]],['+Z',[0,0,1]],['−Z',[0,0,-1]]]" :key="name" type="button" :disabled="disabled||selecting" @click="fit(axis)">{{name}}</button></div>
 </div>
</template>
<style scoped>
.region-scene{position:relative;min-height:300px;width:100%;height:100%;overflow:hidden}.region-scene canvas{display:block}.pick-box{position:absolute;border:2px solid #2563eb;background:#2563eb22;pointer-events:none}.region-views{position:absolute;bottom:10px;left:10px;display:flex;flex-wrap:wrap;gap:4px}.region-views button,.box-progress button{background:white;border:1px solid #bac7db;border-radius:4px;padding:4px 7px;font-size:12px}.box-progress{position:absolute;top:10px;left:10px;padding:8px;background:#ffffffee;border:1px solid #bac7db;border-radius:4px}
</style>

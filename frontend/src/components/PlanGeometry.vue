<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import axios from 'axios'
import { Maximize, Minus, Plus, RotateCcw } from '@lucide/vue'
import * as THREE from 'three'
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js'
import { GeometryControls } from '../utils/geometryControls'
import { setupText as tr } from '../utils/guidedSetup'
import { ventolaId } from '../lib/projectIntent'
import { layerOptions, planPorts, projectLabels, captureLabels } from '../lib/planLayers'
import { ramp, trialSurface } from '../lib/trialSurface'

const props = defineProps({ context: { type: Object, required: true }, selected: String, field: Object, car: Object })
const emit = defineEmits(['loading', 'ready', 'error','locate'])
const heater = computed(()=>!props.field && !props.car && props.context.observed.ventola_heater)
const heaterVisible = ref(false)
const layers=ref(layerOptions()), names=ref(true), entire=ref(false), labels=ref([])
const hasPorts=computed(()=>heater.value?.ports?.length===2)
const mapping=computed(()=>props.context.observed.ventola_planes)
const origin=computed(()=>mapping.value==='mesh'?tr('Verified mesh planes','实网格 · 已核对面位'):
  mapping.value==='stale'?tr('Mesh stale · planned faces','网格待核对 · 计划面'):tr('Planned faces','计划面'))
function focus(id){
  const row=layers.value.find(item=>item.id===id)
  if(!row)return
  row.visible=true
  if(id==='aluminium/heat_source')view.underside()
  else {
    emit('locate',id)
    if(id.startsWith('air/'))view.domain()
    else view.reset()
  }
}
watch([layers,names,()=>props.selected],()=>view?.render(),{deep:true})
const heaterInfo = computed(()=>{
  const b=heater.value
  if(!b)return ''
  const span=[0,1].map(i=>Number(((b.max[i]-b.min[i])*1000).toFixed(4)))
  return tr('Heated patch','加热面')+' · '+span.join(' × ')+' mm · '+tr('reconstructed','重建假设')
})
const host = ref()
const ready = ref(false)
const failure = ref('')
const dimensions = ref('')
const thermal = computed(() => props.context.observed.template === ventolaId)
const label = computed(() => thermal.value
  ? tr('Aluminium · adjacent cells · iteration 10', '铝件 · 近壁单元 · 第 10 次迭代')
  : tr('Rotor · cell speed · 0.05 s', '转子 · 单元速度大小 · 0.05 s'))
const range = ref([]), picked = ref(null)
const scalar = n => thermal.value ? (n-273.15).toFixed(2)+' °C' : n.toFixed(5)+' m/s'
const asset = computed(() => {
  const { case_path, observed } = props.context
  const name = case_path?.split(/[\\/]/).pop()
  if (!name || observed?.template !== ventolaId || observed.cad_revision) return ''
  const url = observed.ventola_surface_url
  const match = url?.match(/^\/api\/results\/static\/([^/]+)\/constant\/triSurface\/VentolaHeatSink\.stl$/)
  return match && match[1] === encodeURIComponent(name) ? url : ''
})
const controlsHint = computed(() => tr(
  'Drag to rotate. Wheel or pinch to zoom. Use arrow keys, +, − and Home.',
  '拖动旋转，滚轮或双指缩放。也可使用方向键、+、− 和 Home。'))
let request, view

function createView(geometry, field) {
  geometry.computeBoundingBox()
  const bounds = geometry.boundingBox
  const size = bounds.getSize(new THREE.Vector3())
  const center = bounds.getCenter(new THREE.Vector3())
  const flat = field && !thermal.value
  const span = flat ? Math.max(size.x, size.y) : size.length()
  dimensions.value = size.toArray().map(n => Number((n * 1000).toFixed(2))).join(' × ') + ' mm'
  const scene = new THREE.Scene()
  scene.background = new THREE.Color(0xf5f8fc)
  const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, span * .05, span * 6)
  const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true })
  const canvas = renderer.domElement
  renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1))
  const material = field ? new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide })
    : new THREE.MeshStandardMaterial({ color: 0x97b2cc, roughness: .79, metalness: .08, flatShading: true })
  const body = new THREE.Mesh(geometry, material)
  scene.add(body)
  let heat
  if(heater.value){
    const {min:lo,max:hi}=heater.value
    heat = new THREE.Mesh(new THREE.PlaneGeometry(hi[0]-lo[0],hi[1]-lo[1]),
      new THREE.MeshBasicMaterial({color:0xff8937, side:THREE.DoubleSide, polygonOffset:true,polygonOffsetFactor:-1,polygonOffsetUnits:-2}))
    heat.position.set((lo[0]+hi[0])/2,(lo[1]+hi[1])/2,lo[2]-span*0.0002)
    const outline = new THREE.LineSegments(new THREE.EdgesGeometry(heat.geometry),
      new THREE.LineBasicMaterial({color:0x8c300a}))
    outline.position.z=-span*.0003
    heat.add(outline)
    scene.add(heat)
  }
  const ports=hasPorts.value ? planPorts(scene,heater.value,layers.value) : null
  const objects=new Map(ports?.objects)
  objects.set('aluminium',body)
  if(heat)objects.set('aluminium/heat_source',heat)
  if(ports)camera.far=ports.span*6
  const edges = !flat && new THREE.LineSegments(new THREE.EdgesGeometry(geometry, 30),
    new THREE.LineBasicMaterial({ color: 0x22354b, opacity: field ? .25 : .4, transparent: true }))
  if (edges) scene.add(edges)
  const key = new THREE.DirectionalLight(0xffffff, 2.5)
  key.position.set(.3, -2, 3)
  const fill = new THREE.DirectionalLight(0xd8e9ff, 1.3)
  fill.position.set(-2, 1, .6)
  scene.add(new THREE.HemisphereLight(0xfdfefe, 0xb1c2d5, 1.35), key, fill)
  host.value.appendChild(canvas)
  const controls = new GeometryControls(camera, canvas, () => true)
  function probe(event) {
    if (controls.dragged) return
    const box = canvas.getBoundingClientRect()
    const ray = new THREE.Raycaster()
    ray.setFromCamera({x: 2*(event.clientX-box.left)/box.width-1, y: 1-2*(event.clientY-box.top)/box.height}, camera)
    const hit = ray.intersectObject(body)[0]
    picked.value = hit ? { value:field.faceValues[hit.faceIndex], x:event.clientX-box.left, y:event.clientY-box.top } : null
  }
  if (field) canvas.addEventListener('click', probe)
  function selectSurface(event){
    if(controls.dragged)return
    const box=canvas.getBoundingClientRect()
    const ray=new THREE.Raycaster()
    ray.setFromCamera({x:2*(event.clientX-box.left)/box.width-1,y:1-2*(event.clientY-box.top)/box.height},camera)
    const hit=ray.intersectObjects([...objects.values()].filter(obj=>obj.visible),false)[0]
    const id=[...objects].find(([,obj])=>obj===hit?.object)?.[0]
    if(id)focus(id)
  }
  if(ports)canvas.addEventListener('click',selectSurface)
  let width = 0, height = 0
  function render() {
    if (!width || !height) return
    picked.value = null
    if(ports){
      for(const layer of layers.value){
        const obj=objects.get(layer.id)
        obj.visible=layer.visible&&(!layer.id.startsWith('air/')||entire.value)
        if(layer.id.startsWith('air/'))obj.material.opacity=props.selected===layer.id ? .68:.32
      }
      ports.frame.visible=entire.value
      ports.arrow.visible=entire.value&&ports.objects.get('air/inlet').visible
      edges.visible=body.visible
    }
    camera.zoom = THREE.MathUtils.clamp(camera.zoom, ports ? .045 : .3, 20)
    camera.updateProjectionMatrix()
    renderer.render(scene, camera)
    const inFrame=heat?.position.clone().project(camera)
    heaterVisible.value=!!heat?.visible && Math.max(Math.abs(inFrame.x),Math.abs(inFrame.y))<=1 &&
      camera.getWorldDirection(new THREE.Vector3()).z>0.01
    if(ports){
      const anchors=new Map()
      if(body.visible&&(!heaterVisible.value||entire.value))anchors.set('aluminium',center)
      if(heaterVisible.value)anchors.set('aluminium/heat_source',heat.position)
      for(const [key,obj] of ports.objects){
        if(!obj.visible||!names.value)continue
        const ray=new THREE.Raycaster()
        const q=obj.position.clone().project(camera)
        ray.setFromCamera({x:q.x,y:q.y},camera)
        if(body.visible&&ray.intersectObject(body,false).some(hit=>hit.distance<obj.position.distanceTo(ray.ray.origin)))continue
        anchors.set(key,obj.position)
      }
      labels.value=names.value?projectLabels(camera,anchors,width,height,layers.value,props.selected):[]
    }
  }
  function domain(){
    if(!ports)return
    entire.value=true
    camera.up.set(0,0,1)
    camera.zoom=span/ports.span*Math.min(1.45,width/height*.94)
    camera.position.set(.48,-1,.53).setLength(2*ports.span).add(ports.center)
    controls.target.copy(ports.center)
    controls.update()
  }
  function reset() {
    entire.value=false
    camera.zoom = 1
    if (flat) {
      camera.up.set(0, 1, 0)
      camera.position.set(0, 0, 2 * span).add(center)
    } else {
      camera.up.set(0, 0, 1)
      camera.position.set(1.3, -1, .85).setLength(2 * span).add(center)
    }
    controls.target.copy(center)
    controls.update()
  }
  function underside() {
    entire.value=false
    if(heat){
      layers.value.find(l=>l.id==='aluminium/heat_source').visible=true
      emit('locate','aluminium/heat_source')
    }
    camera.zoom=1.24
    camera.up.set(0, 1, 0)
    camera.position.set(0, 0, -2*span).add(center)
    controls.target.copy(center)
    controls.update()
  }
  function resize() {
    const el = host.value
    // Opening the drawing board hides this pane. Keep its last usable render size.
    if (!el?.clientWidth || !el.clientHeight) return
    width = el.clientWidth
    height = el.clientHeight
    renderer.setSize(width, height, false)
    const scale = span * .55 / Math.min(width, height)
    camera.left = -width * scale
    camera.right = width * scale
    camera.top = height * scale
    camera.bottom = -height * scale
    render()
    if (!ready.value && !renderer.getContext().isContextLost()) {
      ready.value = true
      emit('ready')
    }
  }
  function capture() {
    if (!ready.value || renderer.getContext().isContextLost()) throw Error(tr('Reset the 3D view and try again.', '请复位三维视图后重试。'))
    const oldRatio = renderer.getPixelRatio()
    try {
      renderer.setPixelRatio(1500 / Math.max(width, height))
      render()
      const sample = document.createElement('canvas')
      sample.width = sample.height = 64
      const ctx = sample.getContext('2d')
      ctx.drawImage(canvas, 0, 0, 64, 64)
      if (!ctx.getImageData(0, 0, 64, 64).data.some((c, i) => i % 4 === 0 && c < 240))
        throw Error(tr('Reset the view to include the model.', '请复位视图，让模型进入画面。'))
      if (field) {
        sample.width=canvas.width
        sample.height=canvas.height+94
        ctx.fillStyle='#fff'
        ctx.fillRect(0,0,sample.width,sample.height)
        ctx.drawImage(canvas,0,0)
        ctx.fillStyle='#203958'
        ctx.font='bold 24px sans-serif'
        ctx.fillText(label.value+'  ·  '+props.field.run_id.slice(0,8),24,canvas.height+32,sample.width-48)
        ctx.fillText(scalar(field.low),24,canvas.height+72)
        ctx.textAlign='right'
        ctx.fillText(scalar(field.high),sample.width-24,canvas.height+72)
        const grad=ctx.createLinearGradient(200,0,sample.width-200,0)
        ramp.forEach((color,i)=>grad.addColorStop(i/(ramp.length-1),color))
        ctx.fillStyle=grad
        ctx.fillRect(200,canvas.height+56,sample.width-400,14)
      }
      if(heaterVisible.value){
        sample.width=canvas.width
        sample.height=canvas.height+64
        ctx.fillStyle='#fff';ctx.fillRect(0,0,sample.width,sample.height)
        ctx.drawImage(canvas,0,0)
        ctx.fillStyle='#ff8937';ctx.fillRect(20,canvas.height+21,22,22)
        ctx.fillStyle='#183557';ctx.font='bold 24px system-ui'
        ctx.fillText(heaterInfo.value+' · aluminium/heat_source · '+origin.value,54,canvas.height+41,sample.width-74)
      }
      if(ports){
        if(!heaterVisible.value){
          sample.width=canvas.width;sample.height=canvas.height+52
          ctx.fillStyle='#fff';ctx.fillRect(0,0,sample.width,sample.height)
          ctx.drawImage(canvas,0,0)
          ctx.fillStyle='#183557';ctx.font='bold 23px system-ui'
          ctx.fillText(origin.value+(entire.value?' · +X':''),24,canvas.height+34)
        }
        captureLabels(ctx,labels.value,canvas.width/width)
      }
      const data = (field || heaterVisible.value || ports ? sample : canvas).toDataURL('image/png')
      if (!data.startsWith('data:image/png;base64,')) throw Error(tr('Capture failed.', '截图失败。'))
      return data
    } finally {
      renderer.setPixelRatio(oldRatio)
      render()
    }
  }
  controls.addEventListener('change', render)
  canvas.addEventListener('webglcontextlost', lost)
  const observer = new ResizeObserver(resize)
  observer.observe(host.value)
  reset()
  return {
    reset, capture, resize, underside, domain, render,
    zoom(scale) { controls.zoom(scale); controls.update() },
    rotate(dx, dy) { controls.rotate(dx, dy) },
    dispose() {
      ports?.dispose()
      canvas.removeEventListener('click',selectSurface)
      heat?.traverse(o=>{o.geometry.dispose();o.material.dispose()})
      observer.disconnect()
      canvas.removeEventListener('webglcontextlost', lost)
      controls.removeEventListener('change', render)
      controls.dispose()
      canvas.removeEventListener('click', probe)
      edges?.geometry.dispose()
      edges?.material.dispose()
      geometry.dispose()
      material.dispose()
      renderer.dispose()
      if (!renderer.getContext().isContextLost()) renderer.forceContextLoss()
      canvas.remove()
    },
  }
}
function clear() {
  request?.abort()
  view?.dispose()
  view = null
  ready.value = false
  dimensions.value = ''
  range.value = []
  picked.value = null
  labels.value=[];entire.value=false
}
function fail(reason) {
  clear()
  failure.value = reason
  emit('error', reason)
}
function lost() { fail(tr('3D rendering interrupted. Reload the surface.', '三维渲染中断，请重新加载表面。')) }
async function load() {
  clear()
  failure.value = ''
  emit('loading')
  if (!asset.value && !props.field && !props.car) {
    fail(tr('The verified Ventola surface is unavailable.', '当前算例没有可核对的 Ventola 表面。'))
    return
  }
  request = new AbortController()
  const { signal } = request
  let geometry
  try {
    if (props.car) {
      geometry = new STLLoader().parse(props.car.stl.buffer)
      view = createView(geometry)
      view.resize()
      return
    }
    if (props.field) {
      const {run_id, ...body}=props.field
      const {data} = await axios.post('/api/case/plan/trial',{...body,action:'surface'},
        { signal, timeout: 30000, headers:{'X-Workbench-UI':'1'} })
      if (signal.aborted) return
      const field = trialSurface(data, thermal.value ? 'ventola' : 'rotor')
      geometry = field.geometry
      range.value=[field.low,field.high]
      view=createView(geometry,field)
      view.resize()
      return
    }
    const { data } = await axios.get(asset.value, {
      responseType: 'arraybuffer', timeout: 30000, signal, headers: { 'Cache-Control': 'no-cache' },
    })
    if (signal.aborted) return
    if (data.byteLength !== 2067884) throw Error()
    const bytes = await crypto.subtle.digest('SHA-256', data)
    if (signal.aborted) return
    const hash = Array.from(new Uint8Array(bytes), n => n.toString(16).padStart(2, '0')).join('')
    if (hash !== '27dd2c5bcf2833e8907034428c73805932da7aaf23e3431e7dcd6c18c9fc3c56') throw Error()
    geometry = new STLLoader().parse(data)
    view = createView(geometry)
    view.resize()
  } catch {
    if (signal.aborted) return
    geometry?.dispose()
    if (props.field && !geometry) fail(tr('Trial changed or field data unavailable. Reopen this Plan.', '试算已变更或缺少场数据，请重开方案。'))
    else if (!crypto.subtle) fail(tr('Use HTTPS or localhost to verify the surface.', '请使用 HTTPS 或本机地址核对表面。'))
    else if (geometry) fail(tr('3D rendering requires WebGL 2.', '三维渲染需要 WebGL 2。'))
    else fail(tr('Could not verify VentolaHeatSink.stl. Check the case inputs.', '无法核对 VentolaHeatSink.stl，请检查算例输入。'))
  }
}
function keydown(event) {
  if (!ready.value || event.ctrlKey || event.metaKey || event.altKey) return
  const actions = {
    ArrowLeft: () => view.rotate(-18, 0), ArrowRight: () => view.rotate(18, 0),
    ArrowUp: () => view.rotate(0, -18), ArrowDown: () => view.rotate(0, 18),
    '-': () => view.zoom(1.25), '+': () => view.zoom(.8), '=': () => view.zoom(.8),
    Home: () => view.reset(),
  }
  if (Object.hasOwn(actions, event.key)) {
    event.preventDefault()
    event.stopPropagation()
    actions[event.key]()
  }
}
async function capture() {
  if (!view || !ready.value) throw Error(tr('Wait for the surface to load.', '请等待三维表面加载。'))
  return view.capture()
}
defineExpose({ capture, underside:()=>view?.underside(),heaterVisible })
onMounted(load)
watch([asset, () => props.context.observed.ventola_heater?.source, () => props.context.case_path, () => props.field, () => props.car], load)
onBeforeUnmount(clear)
</script>

<template>
  <section class="plan-geometry" data-testid="plan-geometry" :aria-busy="!ready && !failure">
    <div ref="host" class="surface" tabindex="0" role="group" :aria-label="controlsHint" :title="controlsHint"
      @keydown="keydown" @contextmenu.prevent/>
    <div v-if="ready && heaterVisible" class="heater" data-testid="heater-evidence" :title="heater.source+' · aluminium/heat_source'">{{heaterInfo}}</div>
    <div v-if="ready && thermal && !field && !heater" class="heater missing">{{tr('Inlet, outlet and heater not located','入口、出口与加热面待定位')}}</div>
    <template v-if="ready && hasPorts">
      <div class="names">
        <button data-testid="toggle-names" :aria-pressed="names" @click="names=!names">{{tr('Names','名称')}}</button>
        <button data-testid="full-domain" :aria-pressed="entire" @click="entire?view.reset():view.domain()">{{entire?tr('Local','局部'):tr('Domain','全域')}}</button>
      </div>
      <details class="layers" data-testid="plan-layers">
        <summary>{{tr('Layers','图层')}}</summary>
        <div class="layers-list">
          <div><b>{{origin}}</b><span>{{tr('Show','显示')}}</span><span>{{tr('Name','名称')}}</span></div>
          <div v-for="l in layers" :key="l.id">
            <button :data-testid="'go-'+l.id" @click="focus(l.id);$event.currentTarget.closest('details').open=false">{{l.name}}</button>
            <input v-model="l.visible" :aria-label="tr('Show ','显示')+l.name" type="checkbox"/>
            <input v-model="l.named" :aria-label="tr('Name ','名称')+l.name" type="checkbox"/>
          </div>
        </div>
      </details>
      <svg class="guides" aria-hidden="true">
        <line v-for="l in labels" :key="l.id" :x1="l.x" :y1="l.y" :x2="l.left+46" :y2="l.top+13" :stroke="l.color"/>
      </svg>
      <button class="pin" v-for="l in labels" :data-testid="'pin-'+l.id" :key="l.id" @click="focus(l.id)"
        :aria-pressed="l.active" :style="{left:l.left+'px',top:l.top+'px','--ink':l.color}">{{l.name}}</button>
    </template>
    <div v-if="ready" class="controls" :class="{lower:hasPorts}">
      <button v-if="thermal" type="button" data-testid="underside" @click="view.underside()">{{heater?tr('Locate heater','定位加热面'):tr('Underside','底面')}}</button>
      <button type="button" :aria-label="tr('Zoom out','缩小')" :title="tr('Zoom out','缩小')" @click="view.zoom(1.25)"><Minus :size="17"/></button>
      <button type="button" :aria-label="tr('Zoom in','放大')" :title="tr('Zoom in','放大')" @click="view.zoom(.8)"><Plus :size="17"/></button>
      <button type="button" :aria-label="tr('Reset view','复位视图')" :title="tr('Reset view','复位视图')" @click="view.reset()"><Maximize :size="17"/></button>
    </div>
    <div v-else class="notice" role="status">
      <span>{{ failure || tr('Loading the saved surface…','正在加载已保存的表面…') }}</span>
      <button v-if="failure && (asset || field)" type="button" @click="load"><RotateCcw :size="15"/>{{tr('Retry','重试')}}</button>
    </div>
    <template v-if="ready && field">
      <i v-if="picked" class="probe" :style="{left:picked.x+'px',top:picked.y+'px'}"/>
      <div class="details"><b>{{label}}</b><span>{{picked ? scalar(picked.value) : tr('Tap to inspect','点选读数')}}</span></div>
      <div class="details" data-testid="trial-legend"><span>{{scalar(range[0])}}</span>
        <div class="ramp" :style="{background:'linear-gradient(to right,'+ramp.join(',')+')'}"/>
        <span>{{scalar(range[1])}}</span></div>
    </template>
    <div v-else-if="ready" class="details"><span>{{car ? 'FreeCAD · STEP' : 'VentolaHeatSink.stl'}}</span><span v-if="hasPorts" data-testid="port-source">{{origin}} · {{tr('Flow','来流')}} +X</span><span v-else>{{ dimensions }}</span></div>
  </section>
</template>
<style scoped>
.plan-geometry{position:relative;background:#f5f8fc;color:#314760;border:1px solid #d6e1ea;border-radius:7px;overflow:hidden;container-type:inline-size}
.surface{height:clamp(250px,56cqw,420px);cursor:grab}
.surface:active{cursor:grabbing}
.surface:focus-visible,button:focus-visible{outline:2px solid #2063ba;outline-offset:-2px}
.surface :deep(canvas){display:block;width:100%;height:100%}
.heater{position:absolute;bottom:38px;left:10px;background:#fff;padding:4px 8px;font-size:12px;border-left:4px solid #ff8937;pointer-events:none}.heater.missing{border-color:#8492a8}
.guides{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.names,.layers{position:absolute;top:8px;display:flex;gap:4px;z-index:2}
.names{left:8px}.names button[aria-pressed=true]{background:#e4efff}
.layers{right:8px;display:block;max-width:calc(100% - 16px)}
.layers summary{cursor:pointer;background:white;border:1px solid #bfcee2;padding:5px 9px;border-radius:5px;margin-left:auto;width:max-content}
.layers-list{padding:8px;background:white;border:1px solid #bfcee2;font-size:13px}
.layers-list>div{display:grid;grid-template-columns:minmax(94px,1fr) 38px 38px;gap:5px;align-items:center;text-align:center}
.layers-list input{width:17px;height:17px;justify-self:center}
.layers-list button{border:0;justify-content:start}
button.pin{position:absolute;width:92px;height:26px;min-height:26px;color:var(--ink);border:1px solid var(--ink);font:600 12px system-ui;padding:3px}
button.pin[aria-pressed=true]{background:var(--ink);color:white}
.controls.lower{top:auto;bottom:36px}
.plan-geometry .heater{bottom:74px}
.controls{position:absolute;right:9px;top:9px;display:flex;gap:4px}
.ramp{align-self:center;flex:1;min-width:35px;height:9px;border-radius:2px}
.probe{pointer-events:none;position:absolute;transform:translate(-50%,-50%);height:12px;width:12px;border:2px solid white;outline:2px solid #162841;border-radius:50%}
button{display:inline-flex;align-items:center;justify-content:center;gap:6px;min-width:32px;min-height:32px;padding:6px;color:#244e7a;border:1px solid #bfd0e1;background:#fff;border-radius:5px;font:inherit;cursor:pointer}
button:hover{background:#e9f3ff}
.details{display:flex;flex-wrap:wrap;gap:2px 14px;justify-content:space-between;padding:3px 10px 8px;font-size:12px;font-variant-numeric:tabular-nums}
.notice{position:absolute;inset:0;display:flex;flex-direction:column;gap:12px;padding:18px;align-items:center;justify-content:center;font-size:14px}
@media(pointer:coarse){button{min-width:40px;min-height:40px}}
</style>

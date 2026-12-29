<script setup>
import { computed, inject, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js'
import { setupText as tr } from '../utils/guidedSetup'
import { flowKey } from '../lib/externalFlow'
import { faces, opposite, sizes, unit } from '../lib/flowDomain'
const flow = inject(flowKey)
const props = defineProps({ patch:String })
const emit = defineEmits(['select'])
const host = ref(null), error = ref('')
const roles = computed(() => ['inlet','outlet','farfield', flow.body?.body_id])
const selected = computed(() => props.patch || flow.selected)
const colors = ['#1975c7','#168569','#778ca9','#b06320']
const scene = new THREE.Scene()
const camera = new THREE.OrthographicCamera(-1,1,1,-1,.01,100)
camera.position.set(-2,1.3,4)
camera.lookAt(0,0,0)
const envelope = new THREE.Group()
scene.add(envelope, new THREE.HemisphereLight(0xffffff,0x9caabe,2))
const light = new THREE.DirectionalLight(0xffffff,2)
light.position.set(-3,4,2)
scene.add(light)
let renderer, controls, observer, shape, abort, down
const point = new THREE.Vector2(), ray = new THREE.Raycaster()
function select(role) {
  flow.selected = role
  emit('select',role)
}
function click(e) {
  if (!down || Math.hypot(e.clientX-down[0], e.clientY-down[1]) > 5) return
  const rect = host.value.getBoundingClientRect()
  point.set(2*(e.clientX-rect.left)/rect.width-1,1-2*(e.clientY-rect.top)/rect.height)
  ray.setFromCamera(point,camera)
  const hits = ray.intersectObjects(envelope.children,false)
  const hit = hits.find(h => h.object.userData.role === flow.body?.body_id) || hits.find(h => h.object.userData.role)
  if (hit) select(hit.object.userData.role)
}
defineExpose({reset:()=>controls?.reset()})
function paint() { if (renderer) renderer.render(scene,camera) }
function resize() {
  const {clientWidth:w,clientHeight:h} = host.value
  if (!(w && h && renderer)) return
  const scale = .69 * Math.max(1,h/w)
  Object.assign(camera,{top:scale,bottom:-scale,left:-scale*w/h,right:scale*w/h})
  camera.updateProjectionMatrix()
  renderer.setSize(w,h)
  paint()
}
function clear() {
  envelope.traverse(o => {
    if (o.geometry && !o.userData.cad) o.geometry.dispose()
    o.material?.dispose()
  })
  envelope.clear()
}
function draw() {
  clear()
  if (!flow.box) return paint()
  const {domain_min:lo, domain_max:hi,inlet_face:inlet} = flow.box
  const size = hi.map((x,i) => x-lo[i])
  const midpoint = hi.map((x,i) => (x+lo[i])/2)
  const scale = 1/Math.hypot(...size)
  envelope.scale.setScalar(scale)
  const cube = new THREE.BoxGeometry(...size)
  envelope.add(new THREE.LineSegments(new THREE.EdgesGeometry(cube),new THREE.LineBasicMaterial({color:0x6885a4})))
  cube.dispose()
  faces.forEach((face,i) => {
    const index = face === inlet ? 0 : face === opposite(inlet) ? 1 : 2
    const axis = Math.floor(i/2), sign = i%2 ? 1 : -1
    const dims = size.filter((_,k) => k !== axis)
    if (axis === 0) dims.reverse()
    const plane = new THREE.Mesh(new THREE.PlaneGeometry(...dims),new THREE.MeshBasicMaterial({
      color:colors[index], transparent:true, side:THREE.DoubleSide, depthWrite:false,
      opacity:selected.value === roles.value[index] ? .32 : index === 2 ? .035 : .105,
    }))
    plane.position.setComponent(axis,sign*size[axis]/2)
    if (axis === 0) plane.rotation.y = Math.PI/2
    if (axis === 1) plane.rotation.x = Math.PI/2
    plane.userData.role = roles.value[index]
    envelope.add(plane)
  })
  if (shape) {
    const cad = new THREE.Mesh(shape,new THREE.MeshStandardMaterial({color:selected.value===flow.body.body_id ? 0xe99942 : 0x9aafc9,side:THREE.DoubleSide}))
    cad.userData = { role:flow.body.body_id, cad:true }
    const bounds = shape.boundingBox
    const factor = (flow.body.bbox_max[0] - flow.body.bbox_min[0])/(bounds.max.x-bounds.min.x)
    cad.scale.setScalar(factor)
    cad.position.set(...midpoint.map(x=>-x))
    envelope.add(cad)
  }
  const v = unit(flow.draft.direction)
  const length = Math.min(...size.map((n,i) => n/Math.abs(v[i]))) * .86
  const dir = new THREE.Vector3(...v)
  const start = dir.clone().multiplyScalar(-length/2)
  const least = v.map(Math.abs).indexOf(Math.min(...v.map(Math.abs)))
  if (Math.abs(v[least]) < 1e-8) start.setComponent(least, size[least]*.33)
  envelope.add(new THREE.ArrowHelper(dir,start,length,0x0758b3,length*.11,length*.055))
  paint()
}
async function loadBody() {
  abort?.abort()
  const controller = abort = new AbortController()
  shape?.dispose()
  shape = null
  error.value = ''
  draw()
  const url = flow.body?.stl_url
  if (!url) return
  try {
    const response = await fetch(url.startsWith('/api/') ? url : '/api'+url,{signal:controller.signal})
    if (!response.ok) throw Error()
    const bytes = await response.arrayBuffer()
    if (controller.signal.aborted) return
    shape = new STLLoader().parse(bytes)
    shape.computeBoundingBox()
    draw()
  } catch {
    if (!controller.signal.aborted) error.value = tr('CAD unavailable. Envelope only.', 'CAD 暂不可用，仅显示包络。')
  }
}
watch([() => flow.box, selected],draw)
watch(() => flow.body,loadBody)
onMounted(() => {
  try {
    renderer = new THREE.WebGLRenderer({alpha:true,antialias:true})
    renderer.setPixelRatio(Math.min(2,window.devicePixelRatio))
    host.value.appendChild(renderer.domElement)
    controls = new OrbitControls(camera,renderer.domElement)
    controls.addEventListener('change',paint)
    observer = new ResizeObserver(resize)
    observer.observe(host.value)
    loadBody()
  } catch { error.value = tr('3D preview requires WebGL.', '三维预览需要 WebGL。') }
})
onBeforeUnmount(() => {
  abort?.abort()
  observer?.disconnect()
  controls?.dispose()
  clear()
  shape?.dispose()
  renderer?.dispose()
})
</script>
<template>
  <section class="flow-view" data-testid="flow-preview">
    <strong>{{ tr('Planned domain','计划外域') }} · {{ sizes(flow.box.domain_min, flow.box.domain_max) }} {{ 'mm' }}</strong>
    <p v-if="error" role="alert">{{ error }}</p>
    <div ref="host" class="scene" @pointerdown="down = [$event.clientX, $event.clientY]" @pointerup="click" @dblclick="controls?.reset()" />
    <div class="legend">
      <button v-for="(role,i) in roles" :key="role" :style="{color:colors[i]}" :aria-pressed="selected === role" @click="select(role)">
        {{ i === 3 ? flow.body.display_name : role }} {{ i === 0 ? flow.draft.inlet_face : i === 1 ? opposite(flow.draft.inlet_face) : '' }}
      </button>
    </div>
    <p>{{ flow.stale ? tr('Mesh missing or stale. Confirm the body in Mesh controls and verify patches after meshing.', '网格缺失或已过期，面映射待核对。请在网格控制中确认实体，生成后复核。') : tr('Design preview only. Inspect the mesh to verify faces.', '计划示意，实际面请在网格中核对。') }}</p>
  </section>
</template>
<style scoped>
.flow-view{display:flex;flex-direction:column;min-height:0;padding:16px;background:linear-gradient(160deg,#fff,#edf4fa);font-size:13px;color:#213b5b}
.scene{flex:1;min-height:0;cursor:grab;overflow:hidden}
.legend{display:flex;flex-wrap:wrap;justify-content:center;gap:6px}
button{border:1px solid #d5dfea;border-radius:5px;padding:4px 8px;background:white;font-size:12px}
button[aria-pressed=true]{border-color:currentColor;box-shadow:0 0 0 1px currentColor}
p{margin-top:10px;text-align:center;color:#8a501b;font-size:12px}
</style>

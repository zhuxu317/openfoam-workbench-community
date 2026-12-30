<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import Konva from 'konva'
import { Type, Axis3d } from '@lucide/vue'
import { setupText as tr } from '../utils/guidedSetup'
import { validateAnnotationDocument } from '../lib/geometryAnnotation.js'
import { ArrowRight, Circle, Eraser, Minus, MousePointer2, Pencil, Redo2, Square, Trash2, Undo2, X } from '@lucide/vue'

const props = defineProps({
  open: { type: Boolean, required: true }, screenshot: { type: String, default: '' },
  casePath: { type: String, default: '' }, cameraState: { type: Object, default: null },
  resolveMarks: { type: Function, default: null }, geometryContext: { type: Object, default: () => ({}) },
  initialIntent: { type: String, default: '' }, initialTool: { type: String, default: 'pencil' },
  initialDocument: { type: Object, default: null },
  inline: Boolean, saving: Boolean,
})
const emit = defineEmits(['close', 'submit','draft'])
const host = ref(null), mount = ref(null), noteInput = ref(null)
const size = ref({ width: 0, height: 0 }), display = ref({ width: 0, height: 0 })
const tools = [
  { id: 'select', label: 'Select', icon: MousePointer2 }, { id: 'pencil', label: 'Pencil', icon: Pencil },
  { id: 'line', label: 'Line', icon: Minus }, { id: 'arrow', label: 'Arrow', icon: ArrowRight },
  { id: 'circle', label: 'Circle', icon: Circle }, { id: 'rectangle', label: 'Rectangle', icon: Square },
  ...(props.inline ? [{id:'text',label:'Text',icon:Type},{id:'axes',label:'XY axes',icon:Axis3d}] : []),
  { id: 'erase', label: 'Erase', icon: Eraser },
]
const toolLabel=item=>tr(item.label,({select:'选择和移动',pencil:'手绘',line:'线段',arrow:'箭头',circle:'椭圆',rectangle:'方框',text:'文字',axes:'XY 坐标轴',erase:'橡皮擦'})[item.id])
const labelInput=ref(null), textId=ref(null), textValue=ref('')
const editableDoc=()=>({schema_version:1,renderer:'konva',...size.value,intent:intent.value,marks:copy(marks.value),groups:copy(groups.value)})
function remember(){if(props.inline)emit('draft',editableDoc())}
const tool = ref('pencil'), color = ref('#dc2626'), lineWidth = ref(3)
const intent = ref(''), error = ref(''), ready = ref(false)
const marks = ref([]), groups = ref([]), activeGroup = ref(null), editingKey = ref(''), note = ref('')
const cursor = ref(0), history = ref([])
let stage, drawingLayer, labelsLayer, selectionLayer, transformer, observer
let nodes = new Map(), drawing = null, nextId = 1, generation = 0
const copy = value => JSON.parse(JSON.stringify(value))
const items = computed(() => {
  const grouped = groups.value.map(group => ({ ...group, key: `group-${group.id}`, tool: 'sketch',
    marks: marks.value.filter(mark => mark.groupId === group.id) })).filter(item => item.marks.length)
  const single = marks.value.filter(mark => !mark.groupId).map(mark => ({ id: mark.id, key: `mark-${mark.id}`,
    tool: mark.tool, annotation: mark.annotation, marks: [mark] }))
  return [...grouped, ...single].sort((a, b) => a.marks[0].id - b.marks[0].id)
})
const editing = computed(() => items.value.find(item => item.key === editingKey.value))
const snapshot = () => JSON.stringify({ marks: marks.value, groups: groups.value })
function checkpoint() {
  const value = snapshot()
  if (history.value[cursor.value] === value) return
  history.value = history.value.slice(0, cursor.value + 1).concat(value)
  if (history.value.length>80) history.value.shift()
  cursor.value = history.value.length - 1
  remember()
}
function travel(delta) {
  cancelDrawing()
  const index = cursor.value + delta
  if (index < 0 || index >= history.value.length) return
  cursor.value = index
  const saved = JSON.parse(history.value[index])
  marks.value = saved.marks; groups.value = saved.groups
  activeGroup.value = null; editingKey.value = ''; textId.value=null; rebuild(); remember()
}
function resize() {
  if (!stage || !host.value || !size.value.width) return
  const scale = Math.min((host.value.clientWidth - 16) / size.value.width, (host.value.clientHeight - 16) / size.value.height, 1)
  if (!(scale > 0)) return
  display.value = { width: size.value.width * scale, height: size.value.height * scale }
  stage.size(display.value); stage.scale({ x: scale, y: scale }); stage.batchDraw()
}
function select(id = null) {
  transformer?.nodes(id && nodes.has(id) ? [nodes.get(id)] : [])
  selectionLayer?.batchDraw()
}
function syncNode(mark, node) { mark.shape = node.toObject(); labels(); checkpoint() }
function addNode(mark) {
  const node = Konva.Node.create(mark.shape)
  node.draggable(tool.value === 'select')
  node.on('dragend transformend', () => syncNode(mark, node))
  drawingLayer.add(node); nodes.set(mark.id, node)
  return node
}
function rebuild() {
  select(); drawingLayer?.destroyChildren(); nodes.clear()
  for (const mark of marks.value) addNode(mark)
  labels(); stage?.batchDraw()
}
function labels() {
  if (!labelsLayer) return
  labelsLayer.destroyChildren()
  if (props.inline) return
  items.value.forEach((item, index) => {
    const node = nodes.get(item.marks.at(-1).id)
    if (!node) return
    const box = node.getClientRect({ relativeTo: drawingLayer })
    const end = ['arrow', 'line', 'pencil'].includes(item.marks.at(-1).tool)
      ? node.getTransform().point({ x: node.points().at(-2), y: node.points().at(-1) })
      : { x: box.x + box.width, y: box.y }
    const x = Math.max(11, Math.min(size.value.width - 11, end.x + 14))
    const y = Math.max(11, Math.min(size.value.height - 11, end.y - 14))
    labelsLayer.add(new Konva.Circle({ x, y, radius: 10, fill: '#ffffff', stroke: '#1d4ed8', strokeWidth: 1.5 }))
    labelsLayer.add(new Konva.Text({ x: x - 10, y: y - 6, width: 20, align: 'center', text: String(index + 1), fontSize: 12, fill: '#1e3a8a' }))
  })
  labelsLayer.batchDraw()
}
function point() {
  const p = stage.getRelativePointerPosition()
  return p ? { x: Math.max(0, Math.min(size.value.width, p.x)), y: Math.max(0, Math.min(size.value.height, p.y)) } : null
}
function remove(ids) {
  if(ids.includes(textId.value))textId.value=null
  marks.value = marks.value.filter(mark => !ids.includes(mark.id))
  groups.value = groups.value.filter(group => group.id === activeGroup.value || marks.value.some(mark => mark.groupId === group.id))
  editingKey.value = ''; rebuild(); checkpoint()
}
function eraseAt(event) {
  const found = [...nodes.entries()].find(([, node]) => node === event.target)
  if (found) remove([found[0]])
}
function editText(mark){
  textId.value=mark.id
  textValue.value=mark.shape.attrs.text||''
  nextTick(()=>{labelInput.value?.focus();labelInput.value?.select()})
}
function applyText(){
  const mark=marks.value.find(m=>m.id===textId.value)
  textId.value=null
  if(!mark)return
  if(!textValue.value.trim()){remove([mark.id]);return}
  mark.annotation=textValue.value.trim()
  nodes.get(mark.id).text(mark.annotation)
  mark.shape=nodes.get(mark.id).toObject()
  checkpoint()
}
function addLabel(x,y,text){
  const mark={id:nextId++,tool:'text',annotation:text,shape:{className:'Text',attrs:{
    x,y,text,fill:color.value,fontSize:Math.round(17/stage.scaleX())+lineWidth.value}}}
  mark.shape.attrs.fontSize=Math.min(mark.shape.attrs.fontSize,160)
  marks.value.push(mark);addNode(mark)
  return mark
}
function start(event) {
  if(drawing||event.evt.isPrimary===false)return
  if(textId.value)applyText()
  if (event.evt.button !== undefined && event.evt.button !== 0) return
  if (tool.value === 'select') {
    const entry = [...nodes.entries()].find(([, node]) => node === event.target)
    if (entry) {
      select(entry[0])
      const mark=marks.value.find(m=>m.id===entry[0])
      if(mark?.tool==='text')editText(mark)
      else if(!props.inline)edit(items.value.find(item => item.marks.some(mark => mark.id === entry[0])))
    }
    else if (event.target === stage) { select(); editingKey.value = '' }
    return
  }
  event.evt.preventDefault()
  if (tool.value === 'erase') { eraseAt(event); return }
  const p = point()
  if (!p) return
  if(tool.value==='text'){editText(addLabel(p.x,p.y,''));return}
  saveNote(); select(); editingKey.value = ''
  const attrs = { x: p.x, y: p.y, stroke: color.value, strokeWidth: lineWidth.value, lineCap: 'round', lineJoin: 'round', hitStrokeWidth: 16 }
  if(props.inline) {
    const scale=stage.scaleX()
    attrs.strokeWidth=Math.min(36,lineWidth.value/scale)
    if(tool.value==='pencil')attrs.tension=.35
    if(tool.value==='axes'){
      const len=Math.min(74/scale,size.value.width/4,size.value.height/3)
      for(const [dx,dy,t] of [[len,0,'X'],[0,-len,'Y']]){
        const mark={id:nextId++,tool:'arrow',annotation:t,shape:{className:'Arrow',attrs:{...attrs,fill:color.value,points:[0,0,dx,dy],pointerLength:10/scale,pointerWidth:8/scale}}}
        marks.value.push(mark);addNode(mark);addLabel(p.x+dx+6/scale,p.y+dy-8/scale,t)
      }
      checkpoint();return
    }
  }
  const node = tool.value === 'circle' ? new Konva.Ellipse({ ...attrs, radiusX: 0, radiusY: 0 })
    : tool.value === 'rectangle' ? new Konva.Rect({ ...attrs, width: 0, height: 0 })
      : tool.value === 'arrow' ? new Konva.Arrow({ ...attrs, fill: color.value, points: [0, 0, 0, 0], pointerLength: 12, pointerWidth: 10 })
        : new Konva.Line({ ...attrs, points: [0, 0, 0, 0] })
  drawingLayer.add(node)
  drawing = { node, origin: p, id: nextId++, tool: tool.value, length: 0, pointer:event.evt.pointerId }
  stage.content.setPointerCapture?.(event.evt.pointerId)
}
function move(event) {
  if(event.evt.isPrimary===false || (drawing&&drawing.pointer!==event.evt.pointerId))return
  if (tool.value === 'erase' && event.evt.buttons === 1) { eraseAt(event); return }
  if (!drawing) return
  const p = point()
  if (!p) return
  const { node, origin } = drawing, dx = p.x - origin.x, dy = p.y - origin.y
  drawing.length = Math.max(drawing.length, Math.hypot(dx, dy))
  if (drawing.tool === 'circle') node.setAttrs({ x: (p.x + origin.x) / 2, y: (p.y + origin.y) / 2, radiusX: Math.abs(dx) / 2, radiusY: Math.abs(dy) / 2 })
  else if (drawing.tool === 'rectangle') node.setAttrs({ x: Math.min(p.x, origin.x), y: Math.min(p.y, origin.y), width: Math.abs(dx), height: Math.abs(dy) })
  else node.points(drawing.tool === 'pencil' ? [...node.points(), dx, dy] : [0, 0, dx, dy])
  drawingLayer.batchDraw()
}
function cancelDrawing() { drawing?.node.destroy(); drawing = null; drawingLayer?.batchDraw() }
function finish(event) {
  if(drawing && drawing.pointer!==event.evt.pointerId)return
  if (!drawing) return
  const done = drawing; drawing = null
  if (stage.content.hasPointerCapture?.(event.evt.pointerId)) stage.content.releasePointerCapture(event.evt.pointerId)
  if (done.length < 3) { done.node.destroy(); return }
  const mark = { id: done.id, tool: done.tool, shape: done.node.toObject(), annotation: '', groupId: activeGroup.value }
  done.node.destroy(); marks.value.push(mark); addNode(mark); labels(); checkpoint()
  if (!props.inline && !activeGroup.value) edit(items.value.find(item => item.key === `mark-${mark.id}`))
}
function edit(item) {
  if (!item) return
  saveNote(); editingKey.value = item.key
  note.value = items.value.find(current => current.key === item.key)?.annotation || ''
  if (tool.value !== 'select') nextTick(() => noteInput.value?.focus())
}
function saveNote() {
  const item = editing.value
  if (!item) return
  const target = item.tool === 'sketch' ? groups.value.find(group => group.id === item.id) : marks.value.find(mark => mark.id === item.id)
  target.annotation = note.value.trim(); checkpoint()
}
function group() {
  saveNote()
  if (activeGroup.value) {
    const item = items.value.find(item => item.key === `group-${activeGroup.value}`)
    activeGroup.value = null; edit(item)
  } else {
    const id = nextId++; groups.value.push({ id, annotation: '' }); activeGroup.value = id; editingKey.value = ''
  }
}
function clear() { cancelDrawing(); marks.value = []; groups.value = []; activeGroup.value = null; editingKey.value = ''; textId.value=null;rebuild(); checkpoint() }
function keydown(event) {
  if(props.inline&&!host.value?.getClientRects().length)return
  if (!props.open || event.target?.matches?.('input,textarea,[contenteditable="true"]')) return
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z') { event.preventDefault(); event.stopPropagation(); travel(event.shiftKey ? 1 : -1) }
  else if (event.key === 'Escape') {
    event.preventDefault(); event.stopPropagation()
    if(drawing)cancelDrawing()
    else if(props.inline)select()
    else travel(-1)
  }
  else if (event.key === 'Delete' && editing.value) remove(editing.value.marks.map(mark => mark.id))
}
function destroy() {
  observer?.disconnect(); observer = null
  stage?.destroy(); stage = null; nodes.clear(); drawing = null; ready.value = false
  drawingLayer = null; labelsLayer = null; selectionLayer = null; transformer = null
  window.removeEventListener('keydown', keydown, true)
}
watch(() => tool.value, value => {
  if(textId.value)applyText()
  cancelDrawing(); select()
  for (const node of nodes.values()) node.draggable(value === 'select')
})
watch(() => [props.open, props.screenshot], async () => {
  const token = ++generation
  destroy(); error.value = ''
  if (!props.open || !props.screenshot) return
  intent.value = props.initialIntent; tool.value = tools.some(item => item.id === props.initialTool) ? props.initialTool : 'pencil'
  marks.value = []; groups.value = []; activeGroup.value = null; editingKey.value = ''; nextId = 1
  await nextTick()
  try {
    const image = new Image()
    await new Promise((resolve, reject) => { image.onload = resolve; image.onerror = () => reject(new Error('Screenshot could not be loaded.')); image.src = props.screenshot })
    if (token !== generation || !mount.value) return
    size.value = { width: image.naturalWidth, height: image.naturalHeight }
    stage = new Konva.Stage({ container: mount.value, ...size.value })
    const background = new Konva.Layer({ listening: false })
    background.add(new Konva.Image({ image, ...size.value })); stage.add(background)
    drawingLayer = new Konva.Layer(); labelsLayer = new Konva.Layer({ listening: false }); selectionLayer = new Konva.Layer()
    stage.add(drawingLayer, labelsLayer, selectionLayer)
    transformer = new Konva.Transformer({ flipEnabled: false, rotateEnabled: true, padding: 4, boundBoxFunc: (old, box) => Math.abs(box.width) < 4 || Math.abs(box.height) < 4 ? old : box })
    selectionLayer.add(transformer)
    if (props.initialDocument) {
      const document = validateAnnotationDocument(props.initialDocument)
      if (document.width !== size.value.width || document.height !== size.value.height) throw new Error('Annotation coordinates differ from the screenshot size')
      marks.value = document.marks; groups.value = document.groups
      nextId = Math.max(0, ...marks.value.map(mark => mark.id), ...groups.value.map(group => group.id)) + 1
      intent.value = document.intent ?? props.initialIntent
      rebuild()
    }
    stage.on('pointerdown', start); stage.on('pointermove', move); stage.on('pointerup', finish); stage.on('pointercancel', cancelDrawing)
    stage.on('contextmenu', event => { event.evt.preventDefault(); if(!props.inline)travel(-1) })
    history.value = [snapshot()]; cursor.value = 0
    observer = new ResizeObserver(resize); observer.observe(host.value); resize()
    window.addEventListener('keydown', keydown, true); ready.value = true
  } catch (failure) { if (token === generation) error.value = failure.message }
}, { immediate: true, flush: 'post' })
onBeforeUnmount(() => { generation += 1; destroy() })

function sample(mark) {
  const node = nodes.get(mark.id), transform = node.getTransform()
  let points
  if(mark.tool==='text')points=[{x:0,y:0}]
  else if (mark.tool === 'circle') points = [{ x: 0, y: 0 }, { x: -node.radiusX(), y: -node.radiusY() }, { x: node.radiusX(), y: node.radiusY() }]
  else if (mark.tool === 'rectangle') points = [[.5, .5], [0, 0], [1, 0], [1, 1], [0, 1]].map(([x, y]) => ({ x: node.width() * x, y: node.height() * y }))
  else if (mark.tool === 'arrow' || mark.tool === 'line') {
    const p = node.points()
    points = [{ x: p[0], y: p[1] }, { x: p.at(-2), y: p.at(-1) }, { x: (p[0] + p.at(-2)) / 2, y: (p[1] + p.at(-1)) / 2 }]
  } else {
    const coordinates = node.points(); points = []
    const stride = Math.max(1, Math.ceil(coordinates.length / 48))
    for (let i = 0; i < coordinates.length; i += 2 * stride) points.push({ x: coordinates[i], y: coordinates[i + 1] })
    points.push({ x: coordinates.at(-2), y: coordinates.at(-1) })
  }
  return points.map(p => { const q = transform.point(p); return [+(q.x / size.value.width).toFixed(5), +(q.y / size.value.height).toFixed(5)] })
}
function sourcePng() {
  // Inverse pixel ratios can truncate a fractional preview dimension by one pixel.
  const scale=stage.scale(), visible=stage.size()
  try {
    stage.scale({x:1,y:1}); stage.size(size.value)
    return stage.toDataURL({pixelRatio:1})
  } finally {
    stage.scale(scale);stage.size(visible);stage.batchDraw()
  }
}
function download() {
  if(textId.value)applyText()
  selectionLayer.hide()
  try{
    const a=document.createElement('a')
    a.href=sourcePng()
    a.download='simulation-plan.png'
    a.click()
  }finally{selectionLayer.show()}
}
function submit() {
  if (!stage || !ready.value) return
  if(textId.value)applyText()
  saveNote(); cancelDrawing()
  try {
    selectionLayer.hide()
    // Shapes stay in source-image coordinates; export restores original resolution.
    const image = sourcePng()
    const annotations = items.value.map((item, index) => ({ index: index + 1, tool: item.tool, annotation: item.annotation || '',
      points: item.marks.flatMap(sample).slice(0, 48), stroke_count: item.marks.length, stroke_tools: [...new Set(item.marks.map(mark => mark.tool))] }))
    const userIntent = [intent.value.trim() ? `Overall intent: ${intent.value.trim()}` : '', ...items.value.map((item, index) => item.annotation ? `Mark ${index + 1} (${item.tool}): ${item.annotation}` : '')].filter(Boolean).join('\n')
    const resolved = props.resolveMarks ? props.resolveMarks(annotations) : annotations
    emit('submit', { request: { case_path: props.casePath, image_data_url: image, original_image_data_url: props.screenshot,
      user_intent: userIntent, annotations: resolved, camera: copy(props.cameraState || {}), geometry_context: copy(props.geometryContext || {}),
      annotation_document: { schema_version: 1, renderer: 'konva', ...size.value, intent: intent.value, marks: copy(marks.value), groups: copy(groups.value) } }, userIntent })
    if(!props.inline)emit('close')
  } catch (failure) { error.value = failure.message }
  finally { selectionLayer?.show() }
}
</script>

<template>
  <div v-if="open" :class="inline ? 'plan-pad' : 'fixed inset-0 z-[140] flex items-center justify-center bg-slate-900/50 p-4'" @mousedown.self="!inline&&emit('close')">
    <section :role="inline?'region':'dialog'" :aria-label="inline?tr('Drawing board','画板'):'Annotate & Ask AI'" :aria-modal="inline?undefined:true" :class="inline?'flex flex-col border rounded-lg bg-white':'flex h-[90vh] w-full max-w-6xl flex-col rounded-lg border border-slate-300 bg-white shadow-xl'">
      <header v-if="!inline" class="flex h-10 shrink-0 items-center gap-2 border-b bg-slate-50 px-3">
        <strong class="flex-1 text-sm">Annotate & Ask AI</strong>
        <button aria-label="Close annotation" @click="emit('close')"><X :size="17" /></button>
      </header>
      <div class="flex min-h-0 flex-1 flex-col md:flex-row">
        <div class="flex min-h-0 min-w-0 flex-1 flex-col border-r">
          <div class="flex shrink-0 flex-wrap items-center gap-1 border-b px-2 py-1.5 text-xs">
            <button v-for="item in tools" :key="item.id" type="button" :aria-label="inline?toolLabel(item):item.label" :title="inline?toolLabel(item):item.label" :aria-pressed="tool === item.id"
              :data-testid="`annotation-tool-${item.id}`" class="rounded border p-1.5" :class="tool === item.id ? 'border-blue-600 bg-blue-600 text-white' : 'border-slate-300 text-slate-700'" @click="tool = item.id"><component :is="item.icon" :size="16" /></button>
            <button v-if="!inline" class="rounded border px-2 py-1" :class="activeGroup ? 'border-amber-500 bg-amber-50' : 'border-slate-300'" @click="group">{{ activeGroup ? 'Finish group' : 'Group note' }}</button>
            <input v-model="color" aria-label="Annotation color" type="color" class="h-7 w-7" />
            <input v-model.number="lineWidth" aria-label="Line width" type="range" min="1" max="12" class="w-16" />
            <button aria-label="Undo" title="Undo · Ctrl+Z" :disabled="cursor === 0" class="p-1.5 disabled:opacity-30" @click="travel(-1)"><Undo2 :size="16" /></button>
            <button aria-label="Redo" title="Redo · Ctrl+Shift+Z" :disabled="cursor >= history.length - 1" class="p-1.5 disabled:opacity-30" @click="travel(1)"><Redo2 :size="16" /></button>
            <button aria-label="Clear" title="Clear all marks" class="p-1.5" @click="clear"><Trash2 :size="16" /></button>
          </div>
          <div v-if="inline&&textId" class="flex items-center gap-2 p-2">
            <input ref="labelInput" v-model="textValue" class="min-w-0 flex-1 rounded border p-2" maxlength="240" :placeholder="tr('Label on drawing','在图上添加文字')" @keydown.enter.prevent="!$event.isComposing&&applyText()"/>
            <button class="text-blue-700" @click="applyText">{{ tr('Done','完成') }}</button>
          </div>
          <div ref="host" class="pad-area flex min-h-0 flex-1 items-center justify-center overflow-hidden bg-slate-100 p-2">
            <div ref="mount" data-testid="annotation-stage" class="touch-none" :style="{ width: `${display.width}px`, height: `${display.height}px`, cursor: tool === 'select' ? 'default' : 'crosshair' }" />
          </div>
        </div>
        <aside v-if="!inline" class="w-full shrink-0 space-y-3 overflow-y-auto p-3 text-xs md:w-72">
          <label class="block">Intent (optional)<textarea v-model="intent" rows="3" aria-label="Annotation intent" class="mt-1 w-full rounded border p-2" placeholder="e.g. The horizontal line should be a temperature slice at the sprinkler height; track the inlet T from Atmosphere_Open." /></label>
          <div class="space-y-1">
            <button v-for="(item, index) in items" :key="item.key" class="block w-full rounded border px-2 py-1.5 text-left" :class="editingKey === item.key ? 'border-blue-500 bg-blue-50' : 'border-slate-200'" @click="edit(item)">{{ index + 1 }} · {{ item.tool }} <span class="text-slate-600">{{ item.annotation || 'add note…' }}</span></button>
          </div>
          <div v-if="editing" class="space-y-2 rounded border border-amber-300 bg-amber-50 p-2">
            <label class="block">Annotation for {{ editing.tool }}<textarea ref="noteInput" v-model="note" data-annotation-input rows="3" class="mt-1 w-full rounded border bg-white p-2" placeholder="What should the agent understand here?" @keydown.ctrl.enter="saveNote(); editingKey = ''" @keydown.meta.enter="saveNote(); editingKey = ''" /></label>
            <div class="flex items-center gap-2"><button class="text-rose-700" @click="remove(editing.marks.map(mark => mark.id))">remove</button><span class="flex-1" /><button @click="editingKey = ''">Later</button><button class="rounded bg-amber-500 px-2 py-1 text-white" @click="saveNote(); editingKey = ''">Save note</button></div>
          </div>
          <button class="w-full rounded bg-blue-600 px-3 py-2 font-semibold text-white disabled:opacity-40" :disabled="!ready" @click="submit">Prepare for external chat</button>
          <p v-if="error" role="alert" class="text-rose-700">{{ error }}</p>
          <p class="text-[11px] text-slate-500">Select moves or resizes a mark. Erase removes a whole mark. Prepare an image and editable context for explicit attachment; no Case changes run here.</p>
        </aside>
      </div>
      <footer v-if="inline" class="flex flex-wrap items-center gap-3 border-t p-2 text-sm">
        <span class="text-slate-600">{{ marks.length }} {{ tr('marks','个标注') }}</span>
        <span v-if="error" role="alert" class="text-rose-700">{{ error }}</span>
        <button class="ml-auto text-blue-700" :disabled="!ready" @click="download">{{ tr('Export PNG','导出 PNG') }}</button>
        <button class="rounded bg-blue-600 px-3 py-2 text-white disabled:opacity-40" data-testid="attach-sketch" :disabled="!ready||saving" @click="submit">{{ tr('Attach and return','附到草稿并返回') }}</button>
      </footer>
    </section>
  </div>
</template>
<style scoped>
.plan-pad .pad-area{flex:none;height:clamp(280px,48vh,640px)}
.plan-pad button{display:inline-flex;align-items:center;justify-content:center;min-width:33px;min-height:33px}
.plan-pad :deep(canvas){touch-action:none}
@media(pointer:coarse){.plan-pad button{min-height:44px;min-width:44px}}
</style>

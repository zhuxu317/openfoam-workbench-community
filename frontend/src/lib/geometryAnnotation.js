import { canonicalCasePath } from '../utils/caseScope.js'

const shapes = new Set(['Line', 'Arrow', 'Ellipse', 'Rect', 'Text'])
const numeric = new Set(['x', 'y', 'width', 'height', 'radiusX', 'radiusY', 'strokeWidth', 'hitStrokeWidth', 'pointerLength', 'pointerWidth', 'rotation', 'scaleX', 'scaleY', 'skewX', 'skewY', 'offsetX', 'offsetY', 'opacity'])
const strings = new Set(['stroke', 'fill', 'lineCap', 'lineJoin'])
const booleans = new Set(['draggable', 'closed', 'strokeScaleEnabled', 'pointerAtBeginning', 'pointerAtEnding'])
const fail = message => { throw new Error(message) }
const text = value => typeof value === 'string' && value.length <= 8000
const id = value => Number.isSafeInteger(value) && value > 0 && value <= 1e9

export function validateAnnotationDocument(document) {
  if (document?.schema_version !== 1 || document.renderer !== 'konva') fail('Unsupported annotation document')
  if (![document.width, document.height].every(value => Number.isInteger(value) && value > 0 && value <= 16384)
      || document.width * document.height > 64_000_000) fail('Annotation image dimensions are too large')
  if (!Array.isArray(document.marks) || document.marks.length > 1000 || !Array.isArray(document.groups) || document.groups.length > 1000) fail('Annotation contains too many marks')
  const ids = new Set(), groupIds = new Set()
  for (const group of document.groups) {
    if (!id(group.id) || ids.has(group.id) || !text(group.annotation || '')) fail('Invalid annotation group')
    ids.add(group.id); groupIds.add(group.id)
  }
  let coordinates = 0
  for (const mark of document.marks) {
    if (!id(mark.id) || ids.has(mark.id) || !text(mark.annotation || '') || (mark.groupId != null && !groupIds.has(mark.groupId))) fail('Invalid annotation mark identity')
    ids.add(mark.id)
    if (!['line', 'arrow', 'circle', 'rectangle', 'pencil', 'text'].includes(mark.tool) || !shapes.has(mark.shape?.className)
      || (mark.tool === 'text') !== (mark.shape.className === 'Text')
      || (['line','pencil'].includes(mark.tool) && mark.shape.className !== 'Line')
      || ({arrow:'Arrow',circle:'Ellipse',rectangle:'Rect'}[mark.tool] && {arrow:'Arrow',circle:'Ellipse',rectangle:'Rect'}[mark.tool] !== mark.shape.className)) fail('Unsupported annotation shape')
    if (Object.keys(mark.shape).some(key => !['className', 'attrs'].includes(key))) fail('Unsupported annotation shape content')
    const attrs = mark.shape.attrs
    if (!attrs || typeof attrs !== 'object' || Array.isArray(attrs)) fail('Invalid annotation shape attributes')
    for (const [key, value] of Object.entries(attrs)) {
      if (key==='text' && mark.tool==='text') { if (!text(value) || value.length>240) fail('Invalid text label') }
      else if (key==='fontSize' && mark.tool==='text') { if (!Number.isFinite(value) || value<8 || value>200) fail('Invalid label size') }
      else if (key==='tension' && mark.tool==='pencil') { if (value!==0.35) fail('Invalid pencil stroke') }
      else if (numeric.has(key)) { if (!Number.isFinite(value) || Math.abs(value) > 1e8) fail('Invalid annotation coordinate') }
      else if (strings.has(key)) { if (typeof value !== 'string' || value.length > 64 || /[<>]/.test(value)) fail('Invalid annotation style') }
      else if (booleans.has(key)) { if (typeof value !== 'boolean') fail('Invalid annotation flag') }
      else if (key === 'points') {
        if (!Array.isArray(value) || value.length % 2 || !value.every(number => Number.isFinite(number) && Math.abs(number) <= 1e8)) fail('Invalid annotation points')
        coordinates += value.length
      } else fail('Unsupported annotation attribute: ' + key)
    }
  }
  if (coordinates > 400_000 || (document.intent !== undefined && !text(document.intent))) fail('Annotation content is too large')
  return JSON.parse(JSON.stringify(document))
}

export function parseGeometryAnnotation(source, casePath) {
  if (typeof source !== 'string' || source.length > 25_000_000) fail('Annotation packet is too large')
  const packet = JSON.parse(source)
  if (canonicalCasePath(packet.case_path) !== canonicalCasePath(casePath)) fail('This annotation belongs to another Case')
  const context = packet.geometry_context
  if (context?.source !== 'geometry-studio' || !/^gs_[a-f0-9]{32}$/.test(context.session_id)
      || !/^gd_[a-f0-9]{32}$/.test(context.document_id) || !Number.isSafeInteger(context.session_version) || context.session_version < 1) fail('Missing frozen geometry identity')
  for (const key of ['original_image_data_url', 'image_data_url']) {
    if (typeof packet[key] !== 'string' || packet[key].length > 12_000_000 || !/^data:image\/png;base64,[A-Za-z0-9+/=]+$/.test(packet[key])) fail('Annotation packet requires embedded PNG screenshots')
  }
  if (typeof packet.user_intent !== 'string' || packet.user_intent.length > 1_000_000) fail('Annotation intent is too long')
  packet.annotation_document = validateAnnotationDocument(packet.annotation_document)
  return packet
}

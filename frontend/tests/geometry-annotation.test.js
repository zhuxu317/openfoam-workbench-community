import test from 'node:test'
import assert from 'node:assert/strict'
import { parseGeometryAnnotation, validateAnnotationDocument } from '../src/lib/geometryAnnotation.js'

const document = () => ({ schema_version: 1, renderer: 'konva', width: 1200, height: 800, intent: 'Shorten the bracket',
  marks: [{ id: 1, tool: 'arrow', groupId: null, annotation: 'retain this face',
    shape: { className: 'Arrow', attrs: { x: 100, y: 200, points: [0, 0, 80, 40], stroke: '#dc2626', pointerWidth: 10 } } }], groups: [] })
const packet = () => ({ case_path: '/cases/bracket', user_intent: 'Overall intent: Shorten the bracket',
  original_image_data_url: 'data:image/png;base64,aGVsbG8=', image_data_url: 'data:image/png;base64,aGVsbG8=',
  geometry_context: { source: 'geometry-studio', session_id: 'gs_' + 'a'.repeat(32), document_id: 'gd_' + 'b'.repeat(32), session_version: 3 },
  annotation_document: document() })

test('editable imported annotations keep frozen identity, intent and mark coordinates', () => {
  const original = packet(), imported = parseGeometryAnnotation(JSON.stringify(original), '/cases/bracket')
  assert.deepEqual(imported, original)
  imported.annotation_document.marks[0].shape.attrs.x = 200
  assert.equal(original.annotation_document.marks[0].shape.attrs.x, 100)
  assert.throws(() => parseGeometryAnnotation(JSON.stringify(original), '/cases/another'), /another Case/)
})

test('external annotation files cannot construct image/container nodes or executable drawing attributes', () => {
  for (const mutate of [doc => { doc.marks[0].shape.className = 'Image' },
    doc => { doc.marks[0].shape.attrs.sceneFunc = 'run something' },
    doc => { doc.marks[0].shape.children = [] }, doc => { doc.marks[0].shape.attrs.points = [0, 1, 2] },
    doc => { doc.width = 20000 }, doc => { doc.marks.push(doc.marks[0]) }]) {
    const candidate = document(); mutate(candidate)
    assert.throws(() => validateAnnotationDocument(candidate))
  }
  const external = packet(); external.original_image_data_url = 'https://another-host/image.png'
  assert.throws(() => parseGeometryAnnotation(JSON.stringify(external), '/cases/bracket'), /embedded PNG/)
})

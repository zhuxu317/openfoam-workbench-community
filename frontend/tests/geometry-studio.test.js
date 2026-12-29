import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { createYacvSelectionMessage, createYacvViewerUrl, parseYacvSelectionMessage } from '../src/lib/yacvViewer.js'

const component = ['../src/components/GeometryStudio.vue','../src/lib/geometryStudioSessionController.js','../src/lib/geometryStudioParameters.js','../src/lib/geometryStudioCommands.js']
  .map(path=>readFileSync(new URL(path,import.meta.url),'utf8')).join('\n')
const app = readFileSync(new URL('../src/App.vue', import.meta.url), 'utf8')
const client = readFileSync(new URL('../src/lib/geometryStudioClient.js', import.meta.url), 'utf8')
const viewer = readFileSync(new URL('../src/lib/yacvViewer.js', import.meta.url), 'utf8')

test('Geometry Studio exposes replaceable session operations and revision hand-off', () => {
  for (const operation of ['open', 'operation', 'undo', 'redo', 'validate', 'export', 'commit', 'importAsset', 'importRevision', 'close']) {
    assert.match(client, new RegExp(`${operation}:`), operation)
  }
  for (const label of ['Case', 'Boundary groups', 'Feature tree', 'YACV viewer', 'Commit', 'Append geometry', 'Replace geometry']) assert.match(component, new RegExp(label))
  assert.match(component, /mesh marked stale/)
  assert.match(component, /window\.open/)
  assert.match(component, /event\.key === 'Escape'/)
  assert.match(component, /window\.close\(\)/)
})

test('native geometry sessions retain standalone support while ordinary authoring routes to its source', () => {
  assert.match(app, /function geometryStudioTabUrl\(operationId = ''\)/)
  assert.doesNotMatch(app, /:href="geometryStudioTabUrl\(\)"/)
  assert.match(app, /@open-external-cad/)
  assert.match(app, /function editGeometrySource\(/)
  assert.match(app, /v-if="geometryStudioStandalone"/)
  assert.match(app, /initial-operation-id/)
  assert.doesNotMatch(app, /@click="geometryStudioOpen = true"/)
})

test('YACV selection messages are scoped to viewer origin, session, revision and face ids', () => {
  const message = createYacvSelectionMessage({ sessionId: 'gs_' + 'a'.repeat(32), revision: 4, faceId: 'box:mesh-face:2' })
  const accepted = parseYacvSelectionMessage({ origin: 'https://viewer.example', data: message }, {
    origin: 'https://viewer.example',
    sessionId: message.session_id,
    revision: 4,
    faceIds: ['box:mesh-face:2'],
  })
  assert.equal(accepted.face_id, 'box:mesh-face:2')
  assert.equal(parseYacvSelectionMessage({ origin: 'https://evil.example', data: message }, { origin: 'https://viewer.example', sessionId: message.session_id, revision: 4, faceIds: ['box:mesh-face:2'] }), null)
  assert.equal(parseYacvSelectionMessage({ origin: 'https://viewer.example', data: { ...message, revision: 3 } }, { origin: 'https://viewer.example', sessionId: message.session_id, revision: 4, faceIds: ['box:mesh-face:2'] }), null)
})

test('YACV preload URLs are revision-scoped and configurable', () => {
  const url = new URL(createYacvViewerUrl({
    sessionId: 'gs_' + 'a'.repeat(32),
    casePath: '/cases/demo',
    revision: 7,
    origin: 'http://127.0.0.1:5177',
    viewerBase: 'http://yacv.local/viewer/',
  }))
  assert.equal(url.origin, 'http://yacv.local')
  assert.equal(url.searchParams.get('autoplay'), 'false')
  assert.equal(url.searchParams.get('environment'), 'neutral')
  assert.equal(url.searchParams.get('skybox'), '')
  assert.equal(url.searchParams.get('ofw_revision'), '7')
  assert.equal(url.searchParams.get('lengthUnit'), 'm')
  assert.equal(url.searchParams.get('lengthScale'), '1')
  assert.equal(url.searchParams.get('workbench'), 'true')
  assert.equal(url.searchParams.get('loadHelpers'), 'false')
  const preload = new URL(url.searchParams.get('preload'))
  assert.equal(preload.pathname, '/api/geometry-studio/sessions/gs_' + 'a'.repeat(32) + '/artifact/model.glb')
  assert.equal(preload.searchParams.get('revision'), '7')
  assert.equal(preload.searchParams.get('case_path'), '/cases/demo')
})

test('saved geometry comparison uses a hash-checked immutable revision artifact',()=>{
  const url=new URL(createYacvViewerUrl({sessionId:'gs_fixture',casePath:'/case',revision:8,geometryRevision:'r000003'}))
  const artifact=new URL(url.searchParams.get('preload'))
  assert.equal(artifact.pathname,'/api/geometry-studio/revisions/r000003/artifact/model.glb')
  assert.equal(artifact.searchParams.get('case_path'),'/case')
  assert.throws(()=>createYacvViewerUrl({sessionId:'gs_fixture',casePath:'/case',geometryRevision:'../bad'}),/Invalid saved/)
})

test('YACV dimensions convert metre-based GLB coordinates into the document display units', () => {
  for (const [units, scale] of [['m', '1'], ['cm', '100'], ['mm', '1000']]) {
    const url = new URL(createYacvViewerUrl({ sessionId: 'gs_fixture', casePath: '/case', revision: 1, units }))
    assert.equal(url.searchParams.get('lengthUnit'), units)
    assert.equal(url.searchParams.get('lengthScale'), scale)
  }
})

test('Geometry Studio delegates the viewer to YACV and a revision GLB artifact', () => {
  assert.match(component, /geometry-studio-yacv-viewport/)
  assert.doesNotMatch(component, /workbench-links-toggle/)
  assert.match(component, /open-parameter-links/)
  assert.match(component, /showWorkbenchPanel/)
  assert.match(component, /Yet Another CAD Viewer/)
  assert.match(component, /VITE_YACV_VIEWER_URL/)
  assert.match(viewer, /artifact\/model\.glb/)
  assert.match(component, /preview\?\.triangle_count/)
  assert.match(component, /session\.version/)
  assert.match(component, /postMessage/)
  assert.match(component, /onYacvMessage/)
})

test('Geometry Studio keeps native adapter capability failures visible', () => {
  assert.match(component, /adapter unavailable/)
  assert.match(component, /unavailable/)
  assert.match(component, /watertight/)
  assert.match(component, /patch-map/)
})

test('Geometry Studio exposes an explicit parametric context panel', () => {
  assert.match(component, /data-testid="geometry-parameters-panel"/)
  for (const marker of ['parameterDraft.units', 'parameterDraft.tolerance', 'applyParameters', 'Recompute', 'Workbench context']) {
    assert.match(component, new RegExp(marker.replace(/[.*+?^${}()|[\\]\\\\]/g, '\\$&')), marker)
  }
})

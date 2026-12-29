import assert from 'node:assert/strict'
import test from 'node:test'
import { readSceneGenerationStream, requireGeneratedScene, sceneValidationMessage } from '../src/lib/sceneGeneration.js'

const detail = {
  stage: 'scene_validation', status: 'rejected', msg: 'Previous draft unchanged.',
  scene_rejections: [{ collection: 'probes', index: 1, name: 'bad_probe',
    reason: 'Device failed schema validation.',
    issues: [{ path: ['position', 1], code: 'float_parsing', message: 'Expected a number.' }] }],
}
const done = { kind: 'done', scad_code: 'cube(2);', scene_settings: { probes: [] }, scene_rejections: [] }

function stream(...chunks) {
  return new ReadableStream({ start(controller) {
    for (const chunk of chunks) controller.enqueue(new TextEncoder().encode(chunk))
    controller.close()
  } })
}

test('scene error includes device and field, not raw model data', () => {
  assert.match(sceneValidationMessage(detail), /probes \/ bad_probe.*position\.1: Expected a number/s)
  assert.equal(sceneValidationMessage({ stage: 'different' }), '')
})

test('ordinary response rejects old partial-success payloads before draft assignment', () => {
  const draft = { scad_code: 'cube(1);', scene_settings: { probes: [{ name: 'existing' }] } }
  const before = structuredClone(draft)
  assert.throws(() => Object.assign(draft, requireGeneratedScene({ ...done, scene_rejections: detail.scene_rejections })), /bad_probe/)
  assert.deepEqual(draft, before)
  assert.equal(requireGeneratedScene(done), done)
})

test('empty geometry does not overwrite a prior draft', () => {
  assert.throws(() => requireGeneratedScene({ scad_code: '  ' }), /previous draft is unchanged/)
})

test('stream returns validated completion once across chunked NDJSON', async () => {
  const progress = []
  const body = stream('{"kind":"text","text":"reference"}\n', '{"kind":"do', 'ne","scad_code":"cube(2);"}\n')
  const result = await readSceneGenerationStream(body, event => progress.push(event))
  assert.equal(result.scad_code, 'cube(2);')
  assert.deepEqual(progress.map(event => event.kind), ['text'])
})

test('terminal error without newline rejects instead of re-previewing old geometry', async () => {
  const progress = []
  await assert.rejects(readSceneGenerationStream(stream(JSON.stringify({ kind: 'error', detail })), event => progress.push(event)), /bad_probe/)
  assert.deepEqual(progress, [])
})

test('an error after done still prevents publication of the draft', async () => {
  const progress = []
  await assert.rejects(readSceneGenerationStream(stream(`${JSON.stringify(done)}\n`, '{"kind":"error","msg":"process failed"}'), event => progress.push(event)), /process failed/)
  assert.deepEqual(progress, [])
})

test('incomplete or malformed streams cannot claim success', async () => {
  for (const text of ['', '{"kind":"text","text":"Applied everything"}\n', '{"kind":', `${JSON.stringify(done)}\nmalformed`]) {
    await assert.rejects(readSceneGenerationStream(stream(text), () => {}))
  }
})

test('duplicate completion and partial scene are rejected', async () => {
  await assert.rejects(readSceneGenerationStream(stream(`${JSON.stringify(done)}\n${JSON.stringify(done)}`), () => {}), /multiple drafts/)
  await assert.rejects(readSceneGenerationStream(stream(JSON.stringify({ ...done, scene_rejections: detail.scene_rejections })), () => {}), /bad_probe/)
})

test('failed stream releases its reader and cancels only that stream', async () => {
  let cancelled = false
  const body = new ReadableStream({
    start(controller) { controller.enqueue(new TextEncoder().encode('{"kind":"error","msg":"failed"}\n')) },
    cancel() { cancelled = true },
  })
  await assert.rejects(readSceneGenerationStream(body, () => {}), /failed/)
  assert.equal(cancelled, true)
  assert.equal(body.locked, false)
})

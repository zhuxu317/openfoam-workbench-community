import test from 'node:test'
import assert from 'node:assert/strict'
import { suggestionAnnotationContext, requestSuggestionAnnotation, compactSuggestionReference, suggestionReferenceToken } from '../src/lib/suggestionAnnotation.js'
const reference = { kind: 'mesh', id: 'mesh', label: 'Mesh', case_id: 'case-a', case_name: 'Channel', input_revision: 'a'.repeat(64) }
function target(request = () => ({ accepted: true })) {
  class HTMLElement {}
  const view = { HTMLElement, innerWidth: 1000, innerHeight: 800, getComputedStyle: () => ({ visibility: 'visible' }) }; view.top = view
  const document = { defaultView: view, oai: { annotation: { request } } }
  const element = Object.assign(new HTMLElement(), { isConnected: true, ownerDocument: document,
    getBoundingClientRect: () => ({ top: 20, left: 20, bottom: 50, right: 120, width: 100, height: 30 }) })
  return { document, element }
}
test('native Mesh request calls synchronous public method with exact bounded context', () => {
  const context = suggestionAnnotationContext(reference, '12345678-1234-4234-8234-123456789abc')
  let seen
  const { document, element } = target(function (node, options) { seen = { node, options, receiver: this }; return { accepted: true } })
  assert.deepEqual(requestSuggestionAnnotation(element, context, document), { status: 'accepted' })
  assert.equal(seen.node, element); assert.equal(seen.options, context); assert.equal(seen.receiver, document.oai.annotation)
  assert.equal(context.mode, 'default'); assert.match(context.initialComment, /Channel › Mesh/)
  assert.deepEqual(context.metadata, { reference: suggestionReferenceToken('12345678-1234-4234-8234-123456789abc') })
})
test('accepted:false, missing, throwing, and truthy non-boolean acknowledgements stay fallback', () => {
  for (const [request, expected] of [[() => ({ accepted: false }), 'refused'], [() => ({ accepted: 1 }), 'refused'], [() => undefined, 'refused'], [() => { throw Error('host unavailable') }, 'failed'], [undefined, 'unavailable']]) {
    const fixture = target(request); if (!request) delete fixture.document.oai
    assert.equal(requestSuggestionAnnotation(fixture.element, suggestionAnnotationContext(reference, '12345678-1234-4234-8234-123456789abc'), fixture.document).status, expected)
  }
})
test('only connected visible top-level HTML target in its current document is eligible', () => {
  for (const mutate of [f => { f.element.isConnected = false }, f => { f.element.ownerDocument = {} }, f => { f.document.defaultView.top = {} },
    f => { f.element.getBoundingClientRect = () => ({ top: 900, left: 0, bottom: 1000, right: 100, width: 100, height: 100 }) },
    f => { f.document.defaultView.getComputedStyle = () => ({ visibility: 'hidden' }) }]) {
    const fixture = target(() => { assert.fail('invalid target must not reach host') }); mutate(fixture)
    assert.equal(requestSuggestionAnnotation(fixture.element, suggestionAnnotationContext(reference, '12345678-1234-4234-8234-123456789abc'), fixture.document).status, 'invalid_target')
  }
})
test('annotation metadata stays flat with one bounded full-identity token and UTF16 comment limit', () => {
  const context = suggestionAnnotationContext({ ...reference, label: '😀'.repeat(200) }, '12345678-1234-4234-8234-123456789abc')
  assert.equal(Object.keys(context.metadata).length, 1)
  assert.ok(Object.keys(context.metadata).every(key => key.length <= 64))
  assert.ok(Object.values(context.metadata).every(value => typeof value === 'string' && value.length <= 256))
  assert.ok(new TextEncoder().encode(JSON.stringify(context.metadata)).length <= 2048)
  assert.ok(context.initialComment.length <= 240); assert.ok(!/[\uD800-\uDBFF]$/.test(context.initialComment))
  for (const bad of [{ case_id: '' }, { kind: '' }, { id: null }])
    assert.throws(() => suggestionAnnotationContext({ ...reference, ...bad }, '12345678-1234-4234-8234-123456789abc'))
  assert.throws(() => suggestionAnnotationContext(reference, 'x'.repeat(257)))
  assert.throws(() => suggestionReferenceToken('not-a-uuid'))
})
test('full UUID tokens differ independently of displayed labels and every section supports advice', () => {
  const id = '12345678-1234-4234-8234-123456789abc'
  assert.equal(suggestionReferenceToken(id), 'WB-EjRWeBI0QjSCNBI0VniavA')
  for (const kind of ['geometry','boundaries','mesh','solver','initial','materials','sprinklers','ignition','film','monitor','results']) {
    const a = suggestionAnnotationContext({...reference,kind}, id)
    assert.deepEqual(a.metadata, {reference:suggestionReferenceToken(id)})
    const b = suggestionAnnotationContext({...reference,kind,case_id:'case-b'})
    assert.notEqual(a.metadata.reference,b.metadata.reference)
    const copy = compactSuggestionReference(reference,id)
    assert.ok(copy.includes(a.metadata.reference)); assert.ok(copy.includes('Channel')); assert.ok(!copy.includes(reference.input_revision)); assert.ok(!copy.includes('case-a'))
  }
})

test('long multibyte Case/target labels preserve the full concise no-change instruction', () => {
  for (const value of [null, '😀'.repeat(50)]) {
    const context = suggestionAnnotationContext({ ...reference, case_name: '界😀'.repeat(100), label: '长😀'.repeat(160), value, unit: '单位'.repeat(80) }, '12345678-1234-4234-8234-123456789abc')
    assert.ok(context.initialComment.length <= 240)
    assert.ok(context.initialComment.endsWith('Give concise advice: 3–5 choices. Discuss only; make no changes unless I explicitly ask.'))
    assert.ok(!/[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/u.test(context.initialComment))
    assert.deepEqual(context.metadata, { reference: 'WB-EjRWeBI0QjSCNBI0VniavA' })
  }
})

test('guided questions fit the annotation limit and preserve all choices when copied', () => {
  const id = '12345678-1234-4234-8234-123456789abc'
  const prompt = '先核对当前算例和区域。'.repeat(24) + '请提供坐标、截图、其他方式，或跳过。'
  const guided = { ...reference, kind: 'results', id: 'sampling_point',
    intent: 'recommendation', case_name: '边界😀'.repeat(80), prompt }
  const native = suggestionAnnotationContext(guided, id)
  assert.ok(native.initialComment.length <= 240)
  assert.ok(native.initialComment.endsWith(native.metadata.reference))
  assert.ok(compactSuggestionReference(guided, id).includes(prompt))
})

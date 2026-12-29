import test from 'node:test'
import assert from 'node:assert/strict'
import { effectScope, nextTick, ref } from 'vue'
import { useStudyDocuments } from '../src/lib/studyDocument.js'

const tick = () => new Promise(resolve => setImmediate(resolve))
function setup(http) {
  const data = new Map(), path = ref('/cases/a'), scope = effectScope()
  const storage = { getItem: key => data.get(key), setItem: (key, value) => data.set(key, value), removeItem: key => data.delete(key) }
  const controller = scope.run(() => useStudyDocuments(() => path.value, http, () => storage))
  return { controller, scope, storage, data, path }
}
const saved = kind => ({ revision: 'a'.repeat(64), status: 'empty', document: kind === 'report' ? { title: '', summary: '' } : { entries: [] }, input_revision: 'b'.repeat(64) })
const basic = { async get(url, { params }) { return { data: url.endsWith('/reports') ? { reports: [] } : saved(params.kind) } } }

test('study documents retain drafts and reject late reads from another Case', async () => {
  const pending = []
  const { controller: c, scope, path, data } = setup({ async get(url, options) {
    if (options.params.case_path.endsWith('/a')) await new Promise(resolve => pending.push(resolve))
    return basic.get(url, options)
  } })
  await tick(); path.value = '/cases/b'; await nextTick(); await tick()
  c.state.report.form.title = 'Local b'
  for (const resolve of pending) resolve()
  await tick(); await tick()
  assert.equal(c.state.report.form.title, 'Local b')
  assert.ok([...data.keys()].every(key => key.includes(encodeURIComponent('/cases/b'))))
  scope.stop()
})

test('conflicting save retains the local study document through disposal', async () => {
  const { controller: c, scope, data } = setup({ ...basic, async put() { throw { response: { status: 409, data: { detail: 'Changed elsewhere' } } } } })
  await tick(); c.state.report.form.title = 'Keep this interpretation'
  assert.equal(await c.save('report'), false)
  assert.equal(c.state.report.conflict, true)
  scope.stop()
  const retained = JSON.parse([...data.values()][0])
  assert.equal(retained.document.title, 'Keep this interpretation')
  assert.equal(retained.revision, 'a'.repeat(64))
})

test('freezing uses current saved scientific identity and never clears a knowledge draft', async () => {
  const posts = []
  const { controller: c, scope } = setup({ ...basic, async post(url, body) {
    posts.push(body); return { data: { id: 'c'.repeat(32), document: { title: 'Report' }, evidence: { input_revision: body.expected_revision } } }
  } })
  await tick(); c.state.knowledge.form.entries.push({ title: 'Unsaved knowledge' })
  await c.freeze()
  assert.equal(posts[0].expected_revision, 'b'.repeat(64))
  assert.equal(c.state.knowledge.form.entries[0].title, 'Unsaved knowledge')
  assert.equal(c.reports.value.length, 1)
  scope.stop()
})

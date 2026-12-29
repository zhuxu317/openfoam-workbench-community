import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createRenderer, h, ref } from 'vue'
import { setLanguage } from '../src/i18n/index.js'
import { useVtkViewer, viewerChunk } from '../src/lib/vtkViewer.js'

const base = 'http://127.0.0.1:5303/assets/'
const parent = base + 'App-Hp0Kox3K.js'
const chunk = base + 'VtkResultViewer-C17VUBk7.js'
const failed = url => new TypeError('Failed to fetch dynamically imported module: ' + url)
const flush = () => new Promise(resolve => setImmediate(resolve))

test('retry accepts only the requested VTK entry next to the importing module', () => {
  assert.equal(viewerChunk('VtkResultViewer', parent, chunk), chunk)
  assert.equal(viewerChunk('VtkMeshViewer', parent, chunk), null)
  const mesh = base + 'VtkMeshViewer-2akyx-a_.js'
  assert.equal(viewerChunk('VtkMeshViewer', parent, mesh), mesh)
  assert.equal(viewerChunk('VtkMeshViewer', parent, mesh + '?ofwRetry=8'), mesh)
  const dev = 'http://localhost:5173/src/components/'
  assert.equal(viewerChunk('VtkMeshViewer', dev + 'Viewport.vue', dev + 'VtkMeshViewer.vue?t=1234'),
    dev + 'VtkMeshViewer.vue')
  for (const url of [undefined, 'data:text/javascript,alert(1)', chunk.replace('5303', '5304'),
    base + '../VtkResultViewer-C17VUBk7.js', chunk + '?unsafe', chunk + '/other.js',
    base + 'App-C17VUBk7.js', base + 'VtkResultViewer-abc%2f.js', 'https://elsewhere.invalid/' + chunk]) {
    assert.equal(viewerChunk('VtkResultViewer', parent, url), null)
  }
})

function mount(t, load, reload) {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const el = tag => ({ tag, attrs: {}, children: [] })
  const root = el('root'), errors = [], viewer = ref(null), draft = ref('pending')
  const renderer = createRenderer({
    createElement: el, createComment: el, createText: el,
    insert(node, target) { target.children.push(node); node.parent = target },
    remove(node) { node.parent.children.splice(node.parent.children.indexOf(node), 1) },
    setElementText(node, value) { node.text = value },
    patchProp(node, key, _, value) { node.attrs[key] = value },
    parentNode: node => node.parent, nextSibling: () => null,
  })
  let retries = 0, mounted = true
  const app = renderer.createApp({setup() {
    const component = useVtkViewer('VtkResultViewer', load, parent, () => retries++, reload)
    return () => h(component.value, { ref: viewer, draft: draft.value })
  }})
  app.config.errorHandler = error => errors.push(error)
  app.mount(root)
  function unmount() { if (mounted) app.unmount(); mounted = false }
  t.after(() => { unmount(); setLanguage('en') })
  return { unmount, errors, root, viewer, draft, retries: () => retries,
    tick: async ms => { t.mock.timers.tick(ms); await flush() } }
}

const loaded = {
  props: ['draft'],
  setup(props, { expose }) {
    expose({ captureScreenshot: () => props.draft })
    return () => h('section', props.draft)
  },
}

test('one failed module fetch retries the known chunk without replacing the Case', async t => {
  const requests = []
  const f = mount(t, async () => { throw failed(chunk) }, async url => { requests.push(url); return loaded })
  await flush()
  f.draft.value = 'user edit'
  await f.tick(200)
  assert.equal(f.root.children[0].text, 'Loading…')
  await f.tick(150)
  assert.equal(requests.length, 1)
  assert.equal(requests[0].split('?')[0], chunk)
  assert.match(requests[0], /\?ofwRetry=\d+$/)
  assert.equal(f.viewer.value.captureScreenshot(), 'user edit')
  assert.deepEqual(f.errors, [])
})

test('bounded automatic attempts end with a localized manual retry, no global error', async t => {
  const requests = []
  const download = async url => {
    requests.push(url)
    if (requests.length < 4) throw failed(url)
    return loaded
  }
  const f = mount(t, () => download(chunk), download)
  await flush()
  await f.tick(350)
  await f.tick(900)
  await f.tick(10000)
  assert.equal(requests.length, 3)
  assert.equal(f.viewer.value.loadFailed, true)
  const [status, retry] = f.root.children[0].children
  assert.equal(status.text, 'Could not load the viewer.')
  assert.equal(retry.text, 'Retry')
  setLanguage('zh-CN')
  await flush()
  assert.equal(retry.text, '重试')
  f.draft.value = 'retained'
  retry.attrs.onClick()
  await flush()
  assert.equal(f.retries(), 1)
  assert.equal(new Set(requests).size, 4)
  assert.equal(f.viewer.value.captureScreenshot(), 'retained')
  assert.deepEqual(f.errors, [])
})

test('unrecognized download URLs retry only the original static import', async t => {
  let calls = 0
  const f = mount(t, async () => {
    if (++calls === 1) throw failed('https://elsewhere.invalid/assets/VtkResultViewer-C17VUBk7.js')
    return loaded
  }, () => assert.fail('unexpected dynamic URL'))
  await flush()
  await f.tick(350)
  assert.equal(calls, 2)
  assert.equal(f.viewer.value.captureScreenshot(), 'pending')
  assert.deepEqual(f.errors, [])
})

test('disposing the viewport during backoff cancels the retry', async t => {
  let calls = 0
  const load = async () => { calls++; throw failed(chunk) }
  const f = mount(t, load, load)
  await flush()
  f.unmount()
  await f.tick(5000)
  assert.equal(calls, 1)
  assert.deepEqual(f.errors, [])
})

test('module evaluation failures are left to the application error handler', async t => {
  const error = new TypeError("Cannot read properties of null (reading 'setScalarsToColors')")
  const f = mount(t, async () => { throw error }, () => assert.fail('unexpected retry'))
  await flush()
  await f.tick(5000)
  assert.deepEqual(f.errors, [error])
})

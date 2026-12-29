import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const revision = 'a'.repeat(64)
const updatedRevision = 'b'.repeat(64)
let server, url

test.beforeAll(async () => {
  server = await createServer({ configFile: false, root,
    server: { host: '127.0.0.1', port: 0 }, plugins: [vue(), {
      name: 'connection-status-test',
      resolveId: id => id === 'virtual:connection-status' ? '\0virtual:connection-status' : null,
      configureServer(s) { s.middlewares.use('/__test', (_req, res) => {
        res.setHeader('Content-Type', 'text/html')
        res.end('<div id="app"></div><script type="module" src="/@id/virtual:connection-status"></script>')
      }) },
      load(id) { if (id === '\0virtual:connection-status') return `import { createApp, h, reactive } from 'vue';
        import Connection from '/src/components/CodexConnection.vue';
        const state = reactive({ dirty: false, review: null, workflow: { geometry: { case_path: '/tmp/connection-test-case' }, pluginRevision: '${revision}' } });
        window.state = state;
        createApp({ render: () => h('main', [h('output', { 'data-testid': 'save-review' }, state.review?.message || ''), h(Connection, { onRevisionReview: value => state.review = value, workflow: state.workflow, dirty: state.dirty,
          capture: () => ({}), applySnapshot: async () => ({ status: 'ready' }) })]) }).mount('#app')` },
    }] })
  await server.listen()
  url = `http://127.0.0.1:${server.httpServer.address().port}/__test`
})
test.afterAll(async () => { await server?.close() })

test('task binding omits duplicate saved/dirty labels but keeps changed-server and offline warnings', async ({ page }) => {
  let serverRevision = revision, offline = false
  const errors = [], writes = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/codex-bridge/**', route => {
    const request = route.request(), pathname = new URL(request.url()).pathname
    const saved = { case_id: 'case-a', case_path: '/tmp/connection-test-case', revision: serverRevision,
      name: 'Connection test', controls: {} }
    const json = (body, status = 200) => route.fulfill({ status, json: body })
    if (pathname.endsWith('/connections')) return json({ identities: [], pending: [], operations: [] })
    if (pathname.endsWith('/binding')) return json(saved)
    if (pathname.endsWith('/ui/register')) return json({ registered: true })
    if (pathname.endsWith('/ui/poll')) return offline
      ? json({ detail: { code: 'connection_lost', message: 'Server unavailable' } }, 503)
      : json({ binding: { client_session_id: 'task-1', binding_version: 1, label: 'Task 1' },
        saved, event: { sequence: 1, type: 'case_changed' } })
    if (pathname.endsWith('/ui/ack')) return json({ acknowledged: true })
    writes.push(`${request.method()} ${pathname}`)
    return json({ detail: { message: 'Unexpected test request' } }, 404)
  })
  await page.goto(url)
  await page.getByRole('button', { name: 'Connections' }).click()
  await page.getByText('Task display binding').click()
  await expect(page.getByText('Status: synced')).toBeVisible()
  await expect(page.getByTestId('interaction-status')).toHaveCount(0)

  await page.evaluate(() => { state.dirty = true })
  await expect(page.getByText('Status: conflict')).toBeVisible()
  await expect(page.getByTestId('interaction-status')).toHaveCount(0)

  serverRevision = updatedRevision
  await expect(page.getByTestId('save-review')).toHaveText('Saved Case changed; review')
  await expect(page.getByTestId('interaction-status')).toHaveCount(0)

  offline = true
  await expect(page.getByTestId('interaction-status')).toHaveText('Page disconnected')
  expect(writes).toEqual([])
  expect(errors).toEqual([])
})

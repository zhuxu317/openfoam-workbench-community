import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
const artifacts = mkdtempSync(path.join(tmpdir(), 'ofw-v2-ui-'))
let server, url
test.beforeAll(async () => {
  server = await createServer({ configFile: false, root: path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..'),
    cacheDir: path.join(artifacts, 'cache'), server: { host: '127.0.0.1', port: 0, watch: null }, plugins: [vue(), {
      name: 'connection-test', resolveId: id => id === 'virtual:test' ? '\0virtual:test' : null,
      configureServer(s) { s.middlewares.use('/__test', (_req, res) => { res.setHeader('Content-Type', 'text/html'); res.end('<meta name="viewport" content="width=device-width,initial-scale=1"><div id="app"></div><script type="module" src="/@id/virtual:test"></script>') }) },
      load(id) { if (id === '\0virtual:test') return `import {createApp,h,reactive} from 'vue'; import Panel from '/src/components/CodexConnection.vue'; import '/src/style.css'; const w=reactive({geometry:null,dirty:false,saved:null,references:[],publication:null}); window.w=w; createApp({render:()=>h('main',[h('output',{'data-testid':'revision-alert'},w.review?.message||''),h(Panel,{onRevisionReview:r=>w.review=r,workflow:w,references:w.references,dirty:w.dirty,capture:async image=>{window.capturedImage=image; if(window.holdCapture) await new Promise(resolve=>window.releaseCapture=resolve); return {view:{mode:'mesh'}}},onPublication:p=>w.publication=p,onSavedState:s=>w.saved=s,onReload:()=>{w.dirty=false}})])}).mount('#app')` },
    }] })
  await server.listen(); url = `http://127.0.0.1:${server.httpServer.address().port}/__test`
})

test('reference publication is explicit, text-only and Case-scoped; clearing withdraws it', async ({ page }) => {
  const published = [], deleted = [], errors = []
  page.on('pageerror', e => errors.push(e.message))
  await page.route('**/api/**', route => {
    const req = route.request(), u = new URL(req.url())
    if (u.pathname.endsWith('/connections')) return route.fulfill({ json: { identities: [{ identity_id: 'client', expires: 9999999999 }], pending: [], operations: [] } })
    if (u.pathname.endsWith('/binding')) return route.fulfill({ json: { case_id: u.searchParams.get('case_path'), revision: 'r1', controls: {} } })
    if (req.method() === 'PUT') published.push(req.postDataJSON())
    if (req.method() === 'DELETE') deleted.push(u.pathname)
    return route.fulfill({ json: { saved: true } })
  })
  await page.goto(url)
  await page.evaluate(() => { window.w.geometry = { case_path: '/case-a' }; window.w.references = [{ case_path: '/case-a', id: 'width', value: 0, unit: 'm', input_revision: 'r0' }] })
  await expect.poll(() => published.length).toBeGreaterThan(0)
  expect(published.at(-1).case_id).toBe('/case-a')
  expect(published.at(-1).view.references[0].value).toBe(0)
  expect(published.at(-1).view.references[0].input_revision).toBe('r0')
  expect(await page.evaluate(() => window.capturedImage)).toBe(false)
  expect(published.at(-1).image_data_url).toBeUndefined()
  await page.evaluate(() => { window.w.references = [] })
  await expect.poll(() => deleted.length).toBe(1)
  await page.evaluate(() => {
    window.holdCapture = true
    window.w.references = [{ case_path: '/case-a', id: 'height' }]
  })
  await expect.poll(() => page.evaluate(() => typeof window.releaseCapture)).toBe('function')
  const before = published.length
  await page.evaluate(() => {
    window.w.geometry = { case_path: '/case-b' }
    window.w.references = [{ case_path: '/case-b', id: 'ceiling' }]
  })
  await page.evaluate(() => { window.holdCapture = false; window.releaseCapture() })
  await expect.poll(() => published.length).toBeGreaterThan(before)
  expect(published.slice(before).every(row => row.case_id === '/case-b')).toBe(true)
  expect(published.at(-1).view.references[0].id).toBe('ceiling')
  expect(errors).toEqual([])
})
test.afterAll(async () => { await server?.close() })
test('no authorization or a revoked client never publishes references or claims success', async ({ page }) => {
  let authorized = false
  const published = []
  await page.route('**/api/**', route => {
    const request = route.request(), p = new URL(request.url()).pathname
    if (p.endsWith('/connections')) return route.fulfill({ json: { identities: [{ identity_id: 'client', revoked: !authorized, expires: 9999999999 }], pending: [], operations: [] } })
    if (p.endsWith('/binding')) return route.fulfill({ json: { case_id: 'case-a', revision: 'r1', controls: {} } })
    if (request.method() === 'PUT') published.push(request.postDataJSON())
    return route.fulfill({ json: {} })
  })
  await page.goto(url)
  await page.evaluate(() => { window.w.geometry = { case_path: '/case-a' }; window.w.references = [{ case_path: '/case-a', id: 'width' }] })
  await expect.poll(() => page.evaluate(() => window.w.publication?.message)).toContain('Connect and authorize')
  expect(published).toEqual([])
  authorized = true
  await expect.poll(() => page.evaluate(() => window.w.publication?.case_id)).toBe('case-a')
  authorized = false
  await expect.poll(() => page.evaluate(() => window.w.publication?.message)).toContain('Connect and authorize')
  expect(await page.evaluate(() => window.w.publication?.case_id)).toBeUndefined()
})

test('global approval, revocation, multi-case saved state and draft protection', async ({ page }) => {
  const errors = [], requests = []; let revision = 'a', pending = true, revoked = false
  page.on('pageerror', e => errors.push(e.message))
  await page.route('**/api/**', route => {
    const req = route.request(), p = new URL(req.url()).pathname; requests.push(p)
    if (p.endsWith('/connections')) return route.fulfill({ json: { workspace_id: 'workspace', identities: pending || revoked ? [] : [{ identity_id: 'client', name: 'Mac Codex', expires: 9999999999 }], pending: pending ? [{ code: 'AABBCCDD', name: 'Mac Codex' }] : [], operations: [] } })
    if (p.endsWith('/approve')) { expect(req.headers()['x-workbench-ui']).toBe('1'); pending = false; return route.fulfill({ json: { approved: true } }) }
    if (p.includes('/revoke/')) { revoked = true; return route.fulfill({ json: { revoked: true } }) }
    if (p.endsWith('/binding')) return route.fulfill({ json: { revision, name: 'lesson', case_id: 'c1', controls: { end_time: revision === 'a' ? 1 : 3 } } })
    return route.fulfill({ json: { saved: true } })
  })
  await page.goto(url)
  await page.getByRole('button', { name: /Connections/ }).click()
  await expect(page.getByText('AABBCCDD', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Authorize workspace' }).click()
  await expect(page.getByRole('button', { name: 'Revoke', exact: true })).toBeVisible()
  for (const width of [1300, 390]) {
    await page.setViewportSize({ width, height: 900 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({ path: path.join(artifacts, `connection-${width}.png`), fullPage: true })
  }
  await page.getByRole('button', { name: 'Close connections' }).click()
  await page.evaluate(() => { window.w.geometry = { case_path: '/test/lesson' } })
  await expect.poll(() => page.evaluate(() => window.w.saved?.controls.end_time)).toBe(1)
  await page.evaluate(() => { window.w.dirty = true }); revision = 'b'
  await expect(page.getByTestId('revision-alert')).toContainText('Saved Case changed')
  await page.getByRole('button', { name: 'Connections' }).click()
  await expect(page.getByRole('dialog').getByText(/Saved Case changed/)).toBeVisible()
  expect(await page.evaluate(() => window.w.saved.controls.end_time)).toBe(1)
  await page.getByRole('button', { name: 'Reload saved Case' }).click()
  await expect.poll(() => page.evaluate(() => window.w.saved?.controls.end_time)).toBe(3)
  await expect(page.getByTestId('revision-alert')).toBeEmpty()
  await page.getByRole('button', { name: 'Revoke', exact: true }).click()
  await expect(page.getByText('No authorized Codex clients.')).toBeVisible()
  expect(requests.some(p => /download|\/connect$|\/context$/.test(p))).toBe(false)
  expect(errors).toEqual([])
  console.log(`Connection UI evidence: ${artifacts}`)
})

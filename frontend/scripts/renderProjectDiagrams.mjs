import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { nodePolyfills } from 'vite-plugin-node-polyfills'
import { chromium } from '@playwright/test'
import { createHash } from 'node:crypto'
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync, symlinkSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const args = process.argv.slice(2), targets = []
let api = 'http://127.0.0.1:8017/', output, apply = false, force = false, viewerTimeoutMs = 90000
for (let i = 0; i < args.length; i++) {
  const arg = args[i]
  if (arg === '--case-path') targets.push({ case_path: args[++i] })
  else if (arg === '--manifest') targets.push(...JSON.parse(readFileSync(args[++i], 'utf8')))
  else if (arg === '--api') api = args[++i]
  else if (arg === '--output') output = args[++i]
  else if (arg === '--apply') apply = true
  else if (arg === '--force') force = true
  else if (arg === '--viewer-timeout-ms') viewerTimeoutMs = Number(args[++i])
  else throw new Error('Unknown argument: ' + arg)
}
const base = new URL(api.endsWith('/') ? api : api + '/')
if (!Number.isInteger(viewerTimeoutMs) || viewerTimeoutMs < 1000 || viewerTimeoutMs > 300000)
  throw new Error('Use --viewer-timeout-ms between 1000 and 300000.')
if (!['127.0.0.1', 'localhost', '[::1]'].includes(base.hostname) || base.username || base.password || base.search || base.hash)
  throw new Error('Use the explicitly selected local Workbench API/gateway; credentials and remote destinations are not accepted.')
if (!targets.length || targets.length > 100 || targets.some(target => typeof target.case_path !== 'string' || !target.case_path))
  throw new Error('Provide 1–100 explicit --case-path targets or a JSON --manifest. No Case is selected implicitly.')
if (new Set(targets.map(target => target.case_path)).size !== targets.length) throw new Error('Duplicate Case target.')
output = path.resolve(output || mkdtempSync(path.join(tmpdir(), 'wb-diagrams-')))
mkdirSync(output, { recursive: true, mode: 0o700 })
const cache = mkdtempSync(path.join(tmpdir(), 'wb-diagram-vite-'))
symlinkSync(path.join(frontend, 'node_modules'), path.join(cache, 'node_modules'), 'dir')
const hash = raw => createHash('sha256').update(raw).digest('hex')
async function request(route, body) {
  const response = await fetch(new URL(route, base), { method: body ? 'POST' : 'GET',
    headers: { 'X-Workbench-UI': '1', 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined,
    signal: AbortSignal.timeout(60000) })
  const text = await response.text()
  if (!response.ok) throw new Error(`Workbench ${response.status}: ${text.slice(0, 1600)}`)
  return text
}
const json = async (route, body) => JSON.parse(await request(route, body))
const server = await createServer({ configFile: false, envFile: false, root: frontend, cacheDir: cache,
  optimizeDeps: { include: ['vite-plugin-node-polyfills/shims/global', 'vite-plugin-node-polyfills/shims/process', 'vite-plugin-node-polyfills/shims/buffer'] },
  server: { host: '127.0.0.1', port: 0, watch: null, proxy: { '/api': { target: base.origin,
    rewrite: value => base.pathname.replace(/\/$/, '') + value.replace(/^\/api/, '') } } },
  plugins: [vue(), nodePolyfills({ include: ['events', 'url', 'util', 'stream', 'buffer', 'process'], globals: { Buffer: true, global: true, process: true } }), {
    name: 'document-render-session',
    configureServer(vite) {
      vite.middlewares.use('/__document', (_req, res) => { res.setHeader('Content-Type', 'text/html'); res.end('<div id="app"></div><script type="module" src="/@id/virtual:document-session"></script>') })
      vite.middlewares.use('/__input', (_req, res) => { res.setHeader('Content-Type', 'application/json'); res.end(JSON.stringify(active)) })
    },
    resolveId: id => id === 'virtual:document-session' ? '\0virtual:document-session' : null,
    load(id) {
      if (id !== '\0virtual:document-session') return
      return `import '/src/style.css';import {createApp,h,ref,onMounted,nextTick} from 'vue';import Viewport from '/src/components/Viewport.vue';
        const item=await (await fetch('/__input')).json();const workflow=item.binding.workflow;
        workflow.caseStatus=item.binding.case_status;workflow.pluginRevision=item.binding.revision;
        createApp({setup(){const viewer=ref(null);onMounted(async()=>{await nextTick();
          if(item.source==='mesh')viewer.value.showMesh();else viewer.value.showGeometry();
          window.documentSession={ready:()=>viewer.value.confirmDisplayed(item.binding.case_path),
            capture:()=>viewer.value.captureDocumentFigures({casePath:item.binding.case_path,source:item.source,plane:item.plane,clip:item.clip,
              schematic:item.schematic,sourceBasis:Object.fromEntries(item.delivery.views.map(view=>[view.id,view.source_basis]))})};});
          return ()=>h('div',{style:'height:900px;width:1500px'},h(Viewport,{ref:viewer,workflow,active:true,
            caseScopeKey:item.binding.case_path+':'+item.binding.revision,caseGeneration:1,currentNode:item.source==='mesh'?'mesh_overview':'geom_params'}))}}).mount('#app');`
    },
  }],
})
let active, browser
const results = []
try {
  await server.listen()
  browser = await chromium.launch({ headless: true, args: ['--no-sandbox', '--disable-dev-shm-usage'] })
  for (const target of targets) {
    let page
    const row = { case_path: target.case_path }
    try {
      const query = new URLSearchParams({ case_path: target.case_path })
      const binding = await json('codex-bridge/binding?' + query), delivery = await json('case/diagrams?' + query)
      const recipe = delivery.capture_recipe
      if (!recipe) throw new Error('The connected server does not advertise the generic diagram policy. Update its source before batch generation.')
      row.case_name = binding.name
      const folder = path.join(output, binding.case_id); mkdirSync(folder, { recursive: true, mode: 0o700 })
      if (delivery.capture_status === 'current' && !force) { row.status = 'already_current'; results.push(row); continue }
      if (delivery.review) throw new Error('Existing human review retained; review the proposed replacement separately.')
      const source = target.source || recipe.source
      if (source && !recipe.available_sources.includes(source)) throw new Error('The requested source is not available in this saved Case.')
      if (source === 'mesh' && target.clip) throw new Error('Batch mesh capture preserves the saved viewer section; a geometry-only clip override cannot be applied to mesh actors.')
      if (!source && !delivery.views.some(view => view.status !== 'waiting_geometry')) {
        row.status = 'waiting_for_surfaces'; row.reason = recipe.reason
        results.push(row); writeFileSync(path.join(output, 'results.json'), JSON.stringify(results, null, 2), { mode: 0o600 })
        console.log(JSON.stringify(row)); continue
      }
      const plane = target.plane || recipe.plane
      if (!['xy', 'xz', 'yz'].includes(plane)) throw new Error('Use an explicit XY/XZ/YZ plan plane.')
      const command = { mode: 'generate', document_revision: delivery.document_revision }
      let imageHashes = {}
      if (source) {
        active = { binding, delivery, source, plane, clip: target.clip, schematic: await json('case/schematic?' + query) }
        page = await browser.newPage({ viewport: { width: 1550, height: 1000 } })
        const errors = []; page.on('pageerror', error => errors.push(error.message))
        await page.goto(`http://127.0.0.1:${server.httpServer.address().port}/__document`)
        await page.waitForFunction(() => window.documentSession, null, { timeout: 60000 })
        let ready
        const deadline = Date.now() + viewerTimeoutMs
        while (Date.now() < deadline) {
          ready = await page.evaluate(() => window.documentSession.ready())
          if (ready.status !== 'pending') break
          await page.waitForTimeout(100)
        }
        if (ready?.status !== 'ready') throw new Error('Viewer is not ready: ' + JSON.stringify({ ready, errors }))
        command.captures = await page.evaluate(() => window.documentSession.capture())
        await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
        for (const [view, capture] of Object.entries(command.captures)) {
          const raw = Buffer.from(capture.image_data_url.split(',')[1], 'base64'); imageHashes[view] = hash(raw)
          writeFileSync(path.join(folder, view + '.png'), raw, { mode: 0o600 })
        }
        row.source = source; row.plane = plane; row.browser_errors = [...errors]
        if (errors.length) throw new Error('Renderer errors: ' + errors.join('; '))
      } else { command.allow_envelope = true; row.reason = recipe.reason }
      writeFileSync(path.join(folder, 'capture-request.json'), JSON.stringify({ case_path: target.case_path, expected_revision: binding.revision, command }), { mode: 0o600 })
      if (apply) {
        let saved
        try { saved = await json('case/diagrams', { case_path: target.case_path, expected_revision: binding.revision, command }) }
        catch (error) {
          const observed = await json('case/diagrams?' + query)
          if (!source || !Object.keys(imageHashes).every(view => observed.capture_images?.[view] === imageHashes[view])) throw error
          saved = { documentation: observed }; row.response_recovered = true
        }
        const current = await json('codex-bridge/binding?' + query)
        if (current.revision !== binding.revision) throw new Error('Scientific input revision changed during documentation; retain the images and inspect the Case.')
        row.bundle = saved.documentation.bundle
        row.status = source ? 'rendered' : 'waiting_for_surfaces'
        row.native_inputs_unchanged = true
        const html = await request('case/guide?' + query)
        writeFileSync(path.join(folder, 'simulation-plan.html'), html, { mode: 0o600 })
        const review = await browser.newPage({ viewport: { width: 1550, height: 1100 } }), errors = []
        try {
          review.on('console', message => { if (message.type() === 'error') errors.push(message.text()) })
          await review.goto(new URL('case/guide?' + query + '#schematic', base).href)
          if (source && await review.locator('svg image').count() !== 2) throw new Error('Saved HTML does not contain both real-surface images.')
          await review.locator('#schematic').screenshot({ path: path.join(folder, 'document.png') })
          if (errors.length) throw new Error('Document image/console error: ' + errors.join('; '))
          row.html_verified = true
        } finally { await review.close() }
      } else row.status = source ? 'captured_not_saved' : 'waiting_for_surfaces'
    } catch (error) { row.status = 'failed'; row.error = error.message }
    finally { await page?.close() }
    results.push(row); writeFileSync(path.join(output, 'results.json'), JSON.stringify(results, null, 2), { mode: 0o600 })
    console.log(JSON.stringify(row))
  }
} finally { await browser?.close(); await server.close() }
writeFileSync(path.join(output, 'results.json'), JSON.stringify(results, null, 2), { mode: 0o600 })
if (results.some(row => row.status === 'failed')) process.exitCode = 1

import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdtempSync, readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const fixture = process.env.OFW_YACV_FIXTURE
const artifacts = mkdtempSync(path.join(tmpdir(), 'ofw-yacv-native-'))
let server, url, preview
const savedAnnotations = []
test.skip(!fixture, 'Explicit native gate: set OFW_YACV_FIXTURE to a build123d-produced artifact directory')
test.beforeAll(async () => {
  if (!fixture) return
  preview = JSON.parse(readFileSync(path.join(fixture, 'preview.json'), 'utf8'))
  const session = { session_id: 'gs_' + 'a'.repeat(32), version: 1, cursor: 0, base_revision: null,
    spec: JSON.parse(readFileSync(path.join(fixture, 'model-spec.json'), 'utf8')), preview,
    validation: JSON.parse(readFileSync(path.join(fixture, 'validation.json'), 'utf8')), groups: [], history: [], compute: { stage: 'ready' } }
  server = await createServer({ root, configFile: false, cacheDir: path.join(artifacts, 'vite'),
    optimizeDeps: { include: ['vue', 'axios', 'three', 'konva', '@lucide/vue'] },
    server: { host: '127.0.0.1', port: 0, watch: null }, plugins: [vue(), {
      name: 'native-cad-display-fixture',
      configureServer(s) {
        s.middlewares.use('/api/native-bodies', (req, res) => {
          const body = preview.bodies.find(body => req.url === '/' + body.surface_artifact)
          if (!body) { res.statusCode = 404; res.end(); return }
          res.setHeader('Content-Type', 'model/stl'); res.end(readFileSync(path.join(fixture, body.surface_artifact)))
        })
        s.middlewares.use('/api/geometry-studio', async (req, res) => {
          let body = ''
          if (req.method === 'POST') for await (const chunk of req) body += chunk
          const requestCase = body ? JSON.parse(body).case_path : new URL(req.url, 'http://fixture').searchParams.get('case_path')
          if (req.url.startsWith('/sessions/annotations')) {
            const payload = JSON.parse(body); savedAnnotations.push(payload)
            res.setHeader('Content-Type', 'application/json'); res.end(JSON.stringify({ annotation_id: payload.annotation_id })); return
          }
          const directory = requestCase?.endsWith('-tiny') ? path.join(fixture, 'tiny') : requestCase?.endsWith('-located') ? path.join(fixture, 'located') : fixture
          const responseSession = directory === fixture ? session : { ...session, session_id: 'gs_' + 'b'.repeat(32),
            spec: JSON.parse(readFileSync(path.join(directory, 'model-spec.json'), 'utf8')),
            validation: JSON.parse(readFileSync(path.join(directory, 'validation.json'), 'utf8')),
            preview: JSON.parse(readFileSync(path.join(directory, 'preview.json'), 'utf8')) }
          responseSession.preview = { ...responseSession.preview, triangle_count: responseSession.preview.triangles.length }
          if (req.url.includes('/artifact/model.glb')) {
            res.setHeader('Content-Type', 'model/gltf-binary'); res.end(readFileSync(path.join(directory, 'model.glb'))); return
          }
          res.setHeader('Content-Type', 'application/json')
          res.end(JSON.stringify(req.url.startsWith('/capabilities')
            ? { adapters: [{ adapter: 'build123d', available: true, kernel: 'Native fixture' }] }
            : req.url.startsWith('/examples') ? { examples: [] }
              : req.url.startsWith('/current') ? { revision: null } : responseSession))
        })
        s.middlewares.use('/fixture.html', (_req, res) => {
          res.setHeader('Content-Type', 'text/html'); res.end('<div id="app"></div><script type="module" src="/@id/virtual:native-studio"></script>')
        })
      },
      resolveId(id) { if (id === 'virtual:native-studio') return '\0virtual:native-studio' },
      load(id) {
        if (id !== '\0virtual:native-studio') return
        const modules = preview.bodies.map(body => ({ ...body, name: body.id, entity_id: body.id,
          stl_url: '/native-bodies/' + body.surface_artifact, face_layout: 'contiguous-triangles',
          faces: preview.faces.filter(face => face.body_id === body.id).map(face => ({ ...face, face_id: face.id })) }))
        return `import {createApp,h,reactive,ref} from 'vue';import Studio from '/src/components/GeometryStudio.vue';
          import Canvas from '/src/components/StlPreviewCanvas.vue';import '/src/style.css';
          const viewer=ref(null),state=reactive({selected:null});window.nativeFixture={state,ready:()=>viewer.value?.confirmDisplayed()};
          createApp({render:()=>new URLSearchParams(location.search).has('workbench')
            ?h('main',{style:'width:100vw;height:100vh'},[h(Canvas,{ref:viewer,modules:${JSON.stringify(modules)},
              bboxMin:${JSON.stringify(preview.bounds.min)},bboxMax:${JSON.stringify(preview.bounds.max)},selectionMode:'face',
              onGeometrySelect:result=>state.selected=result})])
            :h(Studio,{open:true,standalone:true,casePath:new URLSearchParams(location.search).has('tiny')?'/fixture/cad-tiny':new URLSearchParams(location.search).has('located')?'/fixture/cad-located':'/fixture/cad',caseId:'Native CAD acceptance'})}).mount('#app');`
      },
    }] })
  await server.listen(); url = `http://127.0.0.1:${server.httpServer.address().port}/fixture.html`
})
test.afterAll(async () => { await server?.close() })
test.beforeEach(async ({ page }) => {
  page.on('pageerror', error => { throw error })
  page.on('console', message => { if (['error', 'warning'].includes(message.type())) console.log('Viewer console:', message.text()) })
  page.on('requestfailed', request => console.log('Viewer failed request:', request.url(), request.failure()?.errorText))
  await page.addInitScript(() => { window.viewerMessages = []; addEventListener('message', event => { if (event.data?.type?.startsWith('openfoam-workbench/')) window.viewerMessages.push(event.data) }) })
  await page.goto(url)
  try { await expect(page.getByTitle('Annotate geometry screenshot')).toBeEnabled({ timeout: 30000 }) }
  catch (error) {
    console.log('Viewer diagnostics', await page.evaluate(() => window.viewerMessages))
    for (const frame of page.frames().slice(1)) console.log('Frame public state', await frame.evaluate(() => {
      const viewer = document.querySelector('model-viewer')
      return { url: location.href, text: document.body.innerText.slice(-1500), hasViewer: !!viewer, loaded: viewer?.loaded,
        visible: viewer?.modelIsVisible, src: viewer?.src, capture: typeof viewer?.toDataURL, materials: viewer?.model?.materials?.map(item => item.name) }
    }))
    throw error
  }
})

async function pickPoint(frame) {
  return frame.locator('model-viewer').evaluate(viewer => {
    const box = viewer.getBoundingClientRect()
    for (let y = .35; y <= .65; y += .1) for (let x = .35; x <= .65; x += .1) {
      const clientX = box.x + x * box.width, clientY = box.y + y * box.height
      const material = viewer.materialFromPoint(clientX, clientY)
      if (material?.name?.includes(':face:')) return { x: clientX, y: clientY, id: material.name }
    }
    throw new Error('No visible CAD face at the expected camera bounds')
  })
}

test('real native CAD is visible and viewer selection reaches the Studio face tree', async ({ page }) => {
  const frame = page.frameLocator('iframe[title="Yet Another CAD Viewer"]')
  await expect.poll(() => frame.locator('model-viewer').evaluate(viewer => viewer.modelIsVisible)).toBe(true)
  const materialIds = await frame.locator('model-viewer').evaluate(viewer => viewer.model.materials.map(material => material.name))
  expect(preview.faces.every(face => materialIds.includes(face.id))).toBe(true)
  const point = await pickPoint(frame)
  const iframeBox = await page.locator('iframe').boundingBox()
  await page.mouse.click(iframeBox.x + point.x, iframeBox.y + point.y)
  await page.getByTestId('open-parameter-links').click()
  const face = preview.faces.find(face => face.id === point.id)
  await expect(page.getByRole('button', { name: new RegExp(face.label + '$') })).toHaveClass(/bg-blue-100/)
  await page.screenshot({ path: path.join(artifacts, 'native-yacv-face-selection.png') })
})

test('Studio captures the real viewer in Konva and downloads scoped editable annotation context', async ({ page }) => {
  await page.getByTitle('Annotate geometry screenshot').click()
  await expect(page.getByRole('dialog', { name: 'Annotate & Ask AI' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Prepare for external chat' })).toBeEnabled()
  await page.getByRole('button', { name: 'Circle', exact: true }).click()
  const box = await page.getByTestId('annotation-stage').boundingBox()
  await page.mouse.move(box.x + box.width * .35, box.y + box.height * .35)
  await page.mouse.down(); await page.mouse.move(box.x + box.width * .6, box.y + box.height * .6, { steps: 8 }); await page.mouse.up()
  await page.getByLabel('Annotation intent').fill('Shorten this bracket; preserve the mounting surface.')
  await page.getByRole('button', { name: 'Prepare for external chat' }).click()
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Annotation packet', exact: true }).click()
  const packet = JSON.parse(readFileSync(await (await download).path(), 'utf8'))
  expect(packet.case_path).toBe('/fixture/cad')
  expect(packet.geometry_context.session_version).toBe(1)
  expect(packet.geometry_context.document_id).toBe('gd_' + 'a'.repeat(32))
  expect(packet.geometry_context.annotation_space).toContain('not CAD topology')
  expect(packet.geometry_context.artifact_url).toContain('revision=1')
  expect(packet.camera.coordinate_system).toContain('Y-up')
  expect(packet.annotation_document.marks).toHaveLength(1)
  expect(packet.original_image_data_url).toMatch(/^data:image\/png;base64,/)
  expect(packet.image_data_url).not.toBe(packet.original_image_data_url)
  for (const key of ['original_image_data_url', 'image_data_url']) {
    const png = Buffer.from(packet[key].split(',')[1], 'base64')
    expect(png.readUInt32BE(16)).toBe(packet.annotation_document.width)
    expect(png.readUInt32BE(20)).toBe(packet.annotation_document.height)
  }
  const pixels = await page.evaluate(async image => {
    const source = new Image(); source.src = image; await source.decode()
    const canvas = document.createElement('canvas'); canvas.width = source.width; canvas.height = source.height
    const context = canvas.getContext('2d'); context.drawImage(source, 0, 0)
    const data = context.getImageData(0, 0, source.width, source.height).data
    let colored = 0
    for (let i = 0; i < data.length; i += 4) {
      const cyan = data[i + 2] > data[i] + 30 && data[i + 1] > data[i] + 30
      const selectedOrange = data[i] > data[i + 1] + 20 && data[i + 1] > data[i + 2] + 20
      if (cyan || selectedOrange) colored++
    }
    return { width: source.width, height: source.height, colored }
  }, packet.original_image_data_url)
  expect(pixels.width).toBeGreaterThan(100); expect(pixels.colored).toBeGreaterThan(100)
  await page.getByRole('button', { name: 'Save annotation for AI', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Annotation saved', exact: true })).toBeDisabled()
  expect(savedAnnotations.at(-1).packet).toEqual(packet)
  expect(savedAnnotations.at(-1).version).toBe(1)
  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: 'Open annotation', exact: true }).click()
  await (await chooser).setFiles({ name: 'geometry-annotation.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(packet)) })
  await expect(page.getByRole('dialog', { name: 'Annotate & Ask AI' })).toBeVisible()
  await expect(page.getByLabel('Annotation intent')).toHaveValue('Shorten this bracket; preserve the mounting surface.')
  await expect(page.getByRole('button', { name: /^1 · circle/ })).toBeVisible()
  await page.getByRole('button', { name: 'Prepare for external chat' }).click()
  const reopenedDownload = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Annotation packet', exact: true }).click()
  const reopened = JSON.parse(readFileSync(await (await reopenedDownload).path(), 'utf8'))
  expect(reopened.annotation_document).toEqual(packet.annotation_document)
  expect(reopened.geometry_context).toEqual(packet.geometry_context)
  expect(reopened.user_intent).toBe(packet.user_intent)
})

test('selection messages from another source or an old revision cannot change the current selection', async ({ page }) => {
  await page.getByTestId('open-parameter-links').click()
  const face = preview.faces[0]
  await page.getByRole('button', { name: new RegExp(face.label + '$') }).click()
  await page.evaluate(otherId => {
    const frame = document.querySelector('iframe')
    const data = { type: 'openfoam-workbench/yacv-selection', session_id: 'gs_' + 'a'.repeat(32), revision: 1, kind: 'face', face_id: otherId }
    dispatchEvent(new MessageEvent('message', { origin: location.origin, source: window, data }))
    dispatchEvent(new MessageEvent('message', { origin: location.origin, source: frame.contentWindow, data: { ...data, revision: 0 } }))
  }, preview.faces[1].id)
  await expect(page.getByRole('button', { name: new RegExp(face.label + '$') })).toHaveClass(/bg-blue-100/)
})

test('Workbench renderer loads each body once and preserves exact CAD face identity when picking', async ({ page }) => {
  const requests = []
  page.on('request', request => { if (request.url().includes('/native-bodies/')) requests.push(request.url()) })
  await page.goto(url + '?workbench=1')
  await expect.poll(() => page.evaluate(async () => (await window.nativeFixture.ready())?.status)).toBe('ready')
  expect(requests).toHaveLength(preview.bodies.length)
  const box = await page.getByTestId('geometry-three-canvas').boundingBox()
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2)
  await expect.poll(() => page.evaluate(() => nativeFixture.state.selected?.bodyId)).toBe(preview.bodies[0].id)
  const selected = await page.evaluate(() => nativeFixture.state.selected)
  expect(preview.faces.map(face => face.id)).toContain(selected.patchId)
  expect(selected.faceMetadata.entity_kind).toBe('cad_face')
  expect(selected.bodyPatchIds).toHaveLength(preview.faces.length)
})

test('YACV bounding dimensions respect m cm and mm without rescaling the canonical GLB', async ({ page }) => {
  const frame = page.frames().find(frame => frame.url().includes('/yacv/'))
  const initial = frame.url()
  for (const [unit, scale, label] of [['m', '1', '2 m'], ['cm', '100', '200 cm'], ['mm', '1000', '2000 mm']]) {
    const url = new URL(initial)
    url.searchParams.set('lengthUnit', unit); url.searchParams.set('lengthScale', scale)
    await frame.goto(url.toString())
    await expect.poll(() => frame.locator('svg text').allTextContents()).toContain(label)
    await expect(frame.getByRole('button', { name: /Sandbox/ })).toHaveCount(0)
    await expect.poll(() => frame.locator('model-viewer').evaluate(viewer => viewer.getDimensions().x)).toBeGreaterThan(1.9)
  }
})

test('centimetre-sized metre-based CAD keeps visible engineering dimensions', async ({ page }) => {
  await page.goto(url + '?tiny=1')
  await expect(page.getByTitle('Annotate geometry screenshot')).toBeEnabled()
  const frame = page.frames().find(frame => frame.url().includes('/yacv/'))
  await expect.poll(() => frame.locator('svg text').allTextContents()).toContain('0.02 m')
  const dimensions = await frame.locator('model-viewer').evaluate(viewer => viewer.getDimensions().x)
  expect(dimensions).toBeCloseTo(.02, 5)
})

test('transformed CAD face back surfaces retain exact model bounds', async ({ page }) => {
  await page.goto(url + '?located=1')
  await expect(page.getByTitle('Annotate geometry screenshot')).toBeEnabled()
  const frame = page.frames().find(frame => frame.url().includes('/yacv/'))
  await expect.poll(() => frame.locator('svg text').allTextContents()).toContain('60 mm')
  const dimensions = await frame.locator('model-viewer').evaluate(viewer => {
    const size = viewer.getDimensions(); return [size.x, size.y, size.z].sort((a,b) => a-b)
  })
  for (const [i, expected] of [.005,.02,.06].entries()) expect(dimensions[i]).toBeCloseTo(expected, 5)
})

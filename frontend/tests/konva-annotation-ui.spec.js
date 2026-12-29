import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const artifacts = mkdtempSync(path.join(tmpdir(), 'ofw-konva-annotation-'))
let server, url
test.beforeAll(async () => {
  server = await createServer({ root: frontend, configFile: false, cacheDir: path.join(artifacts, 'vite'),
    server: { host: '127.0.0.1', port: 0, watch: null }, plugins: [vue(), {
      name: 'annotation-fixture',
      configureServer(s) { s.middlewares.use('/fixture.html', (_req, res) => {
        res.setHeader('Content-Type', 'text/html')
        res.end('<html><body><div id="app"></div><script type="module" src="/@id/virtual:annotation"></script></body></html>')
      }) },
      resolveId(id) { if (id === 'virtual:annotation') return '\0virtual:annotation' },
      load(id) {
        if (id !== '\0virtual:annotation') return
        return `import {createApp,h,reactive} from 'vue'; import Konva from 'konva';
          import Editor from '/src/components/KonvaAnnotator.vue'; import '/src/style.css';
          const svg='<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="800"><rect width="1200" height="800" fill="#e2e8f0"/><path d="M100 100H1000V700H100Z" fill="#94a3b8"/></svg>';
          const state=reactive({open:true,image:'data:image/svg+xml;charset=utf-8,'+encodeURIComponent(svg),submitted:null,workflowUndos:0});
          window.addEventListener('keydown',event=>{if(event.ctrlKey&&event.key==='z')state.workflowUndos++});
          window.annotationFixture={state,stages:()=>Konva.stages.filter(s=>s.container()?.isConnected)};
          createApp({setup(){return ()=>h('main',[
            h('button',{onClick:()=>state.open=true},'Reopen annotation'),
            h(Editor,{open:state.open,screenshot:state.image,casePath:'/fixture/case',
              cameraState:{position:[1,2,3]},geometryContext:{input_revision:'a'.repeat(64),view:{mode:'mesh',field:'U'}},
              resolveMarks:marks=>marks.map(mark=>({...mark,world_hits:mark.points.map(p=>({patch_name:'inlet',point:[...p,0]}))})),
              onClose:()=>state.open=false,onSubmit:payload=>state.submitted=payload})]);}}).mount('#app');`
      },
    }] })
  await server.listen(); url = `http://127.0.0.1:${server.httpServer.address().port}/fixture.html`
})
test.afterAll(async () => { await server?.close() })
test.beforeEach(async ({ page }) => {
  page.on('pageerror', error => { throw error })
  await page.goto(url)
  await expect(page.getByRole('button', { name: 'Prepare for external chat' })).toBeEnabled()
})

async function draw(page, tool, a, b) {
  await page.getByRole('button', { name: tool, exact: true }).click()
  const box = await page.getByTestId('annotation-stage').boundingBox()
  await page.mouse.move(box.x + a[0] * box.width, box.y + a[1] * box.height)
  await page.mouse.down()
  await page.mouse.move(box.x + b[0] * box.width, box.y + b[1] * box.height, { steps: 12 })
  await page.mouse.up()
}
async function later(page) { await page.getByRole('button', { name: 'Later', exact: true }).click() }
async function submit(page) {
  await page.getByRole('button', { name: 'Prepare for external chat' }).click()
  return page.evaluate(() => window.annotationFixture.state.submitted.request)
}

test('real Konva shapes export source-resolution PNG and editable context with stable numbered notes', async ({ page }) => {
  await draw(page, 'Arrow', [.1, .15], [.3, .3])
  await page.locator('[data-annotation-input]').fill('入口方向')
  await page.getByRole('button', { name: /^1 · arrow/ }).click()
  await expect(page.locator('[data-annotation-input]')).toHaveValue('入口方向')
  await page.getByRole('button', { name: 'Save note', exact: true }).click()
  await draw(page, 'Circle', [.4, .2], [.6, .4]); await later(page)
  await draw(page, 'Rectangle', [.65, .45], [.85, .65]); await later(page)
  await draw(page, 'Line', [.15, .7], [.35, .7]); await later(page)
  await draw(page, 'Pencil', [.45, .7], [.6, .8]); await later(page)
  await page.getByLabel('Annotation intent').fill('检查标记区域')
  await page.screenshot({ path: path.join(artifacts, 'konva-annotation.png'), fullPage: true })
  console.log('Konva annotation evidence:', artifacts)
  const result = await submit(page)
  expect(result.case_path).toBe('/fixture/case')
  expect(result.annotation_document.renderer).toBe('konva')
  expect(result.annotation_document.marks.map(mark => mark.shape.className)).toEqual(['Arrow', 'Ellipse', 'Rect', 'Line', 'Line'])
  expect(result.annotations.map(mark => mark.tool)).toEqual(['arrow', 'circle', 'rectangle', 'line', 'pencil'])
  expect(result.annotations[0].annotation).toBe('入口方向')
  expect(result.annotations[0].points[0][0]).toBeCloseTo(.1, 2)
  expect(result.annotations[0].points[1][0]).toBeCloseTo(.3, 2)
  expect(result.annotations[0].world_hits[0].patch_name).toBe('inlet')
  expect(result.camera.position).toEqual([1, 2, 3])
  expect(result.geometry_context.view).toEqual({ mode: 'mesh', field: 'U' })
  expect(result.user_intent).toContain('Mark 1 (arrow): 入口方向')
  const dimensions = await page.evaluate(async image => {
    const img = new Image(); img.src = image; await img.decode()
    const canvas = document.createElement('canvas'); canvas.width = img.width; canvas.height = img.height
    const ctx = canvas.getContext('2d'); ctx.drawImage(img, 0, 0)
    const pixels = ctx.getImageData(0, 0, img.width, img.height).data
    let red = 0
    for (let i = 0; i < pixels.length; i += 4) if (pixels[i] > 150 && pixels[i + 1] < 80) red++
    return { width: img.width, height: img.height, red }
  }, result.image_data_url)
  expect(dimensions).toMatchObject({ width: 1200, height: 800 }); expect(dimensions.red).toBeGreaterThan(300)
  expect(result.original_image_data_url).toContain('data:image/svg+xml')
  expect(await page.evaluate(() => window.annotationFixture.stages().length)).toBe(0)
})

test('selection drag and resize update normalized marks across responsive scaling', async ({ page }) => {
  await draw(page, 'Rectangle', [.2, .2], [.4, .4]); await later(page)
  await page.getByRole('button', { name: 'Select', exact: true }).click()
  let box = await page.getByTestId('annotation-stage').boundingBox()
  await page.mouse.move(box.x + box.width * .2, box.y + box.height * .3)
  await page.mouse.down(); await page.mouse.move(box.x + box.width * .3, box.y + box.height * .4, { steps: 8 }); await page.mouse.up()
  const anchor = await page.evaluate(() => {
    const stage = window.annotationFixture.stages()[0]
    const p = stage.findOne('Transformer').findOne('.bottom-right').getAbsolutePosition()
    const rect = stage.container().getBoundingClientRect()
    return { x: rect.x + p.x, y: rect.y + p.y }
  })
  await page.mouse.move(anchor.x, anchor.y); await page.mouse.down()
  await page.mouse.move(anchor.x + 40, anchor.y + 40, { steps: 8 }); await page.mouse.up()
  await page.setViewportSize({ width: 1050, height: 760 })
  const result = await submit(page), mark = result.annotation_document.marks[0]
  expect(mark.shape.attrs.x / 1200).toBeCloseTo(.3, 2)
  expect(mark.shape.attrs.y / 800).toBeCloseTo(.3, 2)
  expect(mark.shape.attrs.scaleX).toBeGreaterThan(1.1)
  expect(result.annotations[0].points[1][0]).toBeCloseTo(.3, 2)
})

test('grouped notes, object erase and undo/redo keep data consistent with visible marks', async ({ page }) => {
  await page.getByRole('button', { name: 'Group note', exact: true }).click()
  await draw(page, 'Line', [.15, .2], [.35, .2])
  await draw(page, 'Arrow', [.15, .4], [.35, .4])
  await page.getByRole('button', { name: 'Finish group', exact: true }).click()
  await page.locator('[data-annotation-input]').fill('同一处需要加密')
  await page.getByRole('button', { name: 'Save note', exact: true }).click()
  await page.getByRole('button', { name: 'Erase', exact: true }).click()
  const box = await page.getByTestId('annotation-stage').boundingBox()
  await page.mouse.click(box.x + box.width * .25, box.y + box.height * .2)
  await page.keyboard.press('Control+z')
  await page.keyboard.press('Control+Shift+z')
  expect(await page.evaluate(() => window.annotationFixture.state.workflowUndos)).toBe(0)
  const result = await submit(page)
  expect(result.annotation_document.marks).toHaveLength(1)
  expect(result.annotations).toHaveLength(1)
  expect(result.annotations[0]).toMatchObject({ tool: 'sketch', stroke_count: 1, annotation: '同一处需要加密' })
  expect(result.annotations[0].stroke_tools).toEqual(['arrow'])
})

test('closing, image failure and repeated opening release stages and reject late image loads', async ({ page }) => {
  await draw(page, 'Rectangle', [.2, .2], [.4, .4]); await later(page)
  await page.getByRole('button', { name: 'Close annotation' }).click()
  expect(await page.evaluate(() => window.annotationFixture.stages().length)).toBe(0)
  await page.getByRole('button', { name: 'Reopen annotation' }).click()
  await expect(page.getByRole('button', { name: 'Prepare for external chat' })).toBeEnabled()
  await page.evaluate(() => { window.annotationFixture.state.image = 'data:image/png;base64,broken' })
  await expect(page.getByRole('alert')).toContainText('Screenshot could not be loaded')
  await expect(page.getByRole('button', { name: 'Prepare for external chat' })).toBeDisabled()
  expect(await page.evaluate(() => window.annotationFixture.stages().length)).toBe(0)
  let release
  await page.route('**/delayed.svg', route => new Promise(resolve => { release = async () => { await route.fulfill({ contentType: 'image/svg+xml', body: '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10" />' }); resolve() } }))
  await page.evaluate(() => { window.annotationFixture.state.image = '/delayed.svg' })
  await expect.poll(() => Boolean(release)).toBe(true)
  await page.getByRole('button', { name: 'Close annotation' }).click(); await release()
  expect(await page.evaluate(() => window.annotationFixture.stages().length)).toBe(0)
  await page.screenshot({ path: path.join(artifacts, 'annotation-lifecycle.png') })
})

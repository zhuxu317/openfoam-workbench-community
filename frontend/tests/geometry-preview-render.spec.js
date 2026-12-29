import { expect, test } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const artifacts = mkdtempSync(path.join(tmpdir(), 'ofw-geometry-render-'))
let server, url
test.beforeAll(async () => {
  server = await createServer({ configFile: false,
    root: path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..'),
    cacheDir: path.join(artifacts, 'cache'), server: { host: '127.0.0.1', port: 0, watch: null },
    plugins: [vue(), {
      name: 'geometry-render-test', resolveId: id => id === 'virtual:render-test' ? '\0virtual:render-test' : null,
      configureServer(s) { s.middlewares.use('/__render', (_req, res) => {
        res.setHeader('Content-Type', 'text/html')
        res.end('<html><head><meta name="viewport" content="width=device-width, initial-scale=1"></head><body style="margin:0"><div id="app"></div><script type="module" src="/@id/virtual:render-test"></script></body></html>')
      }) },
      load(id) {
        if (id !== '\0virtual:render-test') return
        return `import {createApp,h,reactive} from 'vue';
          import * as THREE from 'three';
          import Viewer from '/src/components/StlPreviewCanvas.vue';
          import {geometryPreviewBounds} from '/src/utils/cameraViewState.js';
          import {geometryPreviewColors} from '/src/utils/geometryBrowser.js';
          import {savedBoxPreviewModules} from '/src/utils/draftGeometryPreview.js';
          window.THREE=THREE;
          const modules=[], targets=[];
          for(let z=0;z<3;z++)for(let y=0;y<2;y++)for(let x=0;x<6;x++) {
            const name='Object_'+z+'_'+y+'_'+x; targets.push(name);
            for(const [id,height,base] of [[name,1,z*1.5+0.15],['Support_'+name,0.15,z*1.5]]) {
              modules.push({name:id,role:'visual',primitives:[{kind:'cube',size:[1,1,height],center:false,
                matrix:[1,0,0,x*1.25-3.5,0,1,0,y*1.25-1.125,0,0,1,base,0,0,0,1]}]});
            }
          }
          modules.push({name:'Ceiling',role:'visual',primitives:[{kind:'cube',size:[10,6,0.1],center:false,
            matrix:[1,0,0,-5,0,1,0,-3,0,0,1,6,0,0,0,1]}]});
          const workflow=reactive({geometry:{case_path:'/tmp/draft-case',params:{source:'openscad',modules,preview_bounds:{min:[-5,-3,0],max:[5,3,6.1]}}},
            configurationDraft:{materials:[{name:'Cardboard',parameters:{geometry_targets:{status:'example',value:targets}}},
              {name:'Wood',parameters:{geometry_targets:{status:'example',value:targets.map(n=>'Support_'+n)}}}]}});
          const state=reactive({camera:{position:[12,-14,9],focalPoint:[0,0,2],viewUp:[0,0,1]},
            visibility:{Atmosphere_Open:false,Ceiling:false},selection:'',rawBounds:false,draftOnly:false,domain:null});
          window.fixture={workflow,state};
          createApp({render(){const activeModules=state.draftOnly?savedBoxPreviewModules(workflow):workflow.geometry.params.modules;
            const b=state.rawBounds?{min:[0,0,0],max:[0,0,0]}:geometryPreviewBounds(workflow.geometry,activeModules);
            return h(Viewer,{ref:el=>window.viewer=el,style:'height:100vh;width:100vw',
              modules:activeModules,bboxMin:b.min,bboxMax:b.max,domainMin:state.domain?.min,domainMax:state.domain?.max,
              cameraState:state.camera,patchVisibility:state.visibility,selectedBodyId:state.selection,
              faceColors:geometryPreviewColors(workflow)});}}).mount('#app');`
      },
    }],
  })
  await server.listen(); url = `http://127.0.0.1:${server.httpServer.address().port}/__render`
})
test.afterAll(async () => { await server?.close() })

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    window.renderErrors = []
    window.addEventListener('error', e => window.renderErrors.push(e.message))
    window.__THREE_DEVTOOLS__ = new EventTarget()
    window.__THREE_DEVTOOLS__.addEventListener('observe', ({ detail: object }) => {
      if (!object.isWebGLRenderer) return
      const render = object.render.bind(object)
      object.render = (scene, camera) => { window.draw = { scene, camera, renderer: object }; return render(scene, camera) }
    })
  })
  await page.goto(url)
  await expect.poll(() => page.evaluate(() => window.viewer?.confirmDisplayed())).toMatchObject({ status: 'ready' })
})

async function stats(page) {
  return page.evaluate(() => {
    const { scene, camera } = window.draw
    const meshes = []
    scene.traverse(object => { if (object.isMesh && object.userData.moduleName) meshes.push({
      name: object.userData.moduleName, uuid: object.uuid, color: object.material.color.toArray(),
      transparent: object.material.transparent, opacity: object.material.opacity,
    }) })
    return { meshes, near: camera.near, far: camera.far, position: camera.position.toArray(), camera: camera.uuid }
  })
}

// Sample interior points on visible planar box faces. Constant Lambert lighting
// should not turn a single plane into unrelated colors, even across triangles.
async function planePixels(page, injectBadNear = false) {
  return page.evaluate(injectBadNear => {
    const { scene, camera, renderer } = window.draw
    if (injectBadNear) { camera.near = 1e-7; camera.updateProjectionMatrix() }
    const T = window.THREE, meshes = [], visible = []
    scene.traverseVisible(object => {
      if (!object.isMesh) return
      visible.push(object)
      if (object.userData.moduleName?.startsWith('Object_')) meshes.push(object)
    })
    renderer.render(scene, camera)
    const copy = document.createElement('canvas'); copy.width = renderer.domElement.width; copy.height = renderer.domElement.height
    const ctx = copy.getContext('2d'); ctx.drawImage(renderer.domElement, 0, 0)
    const image = ctx.getImageData(0, 0, copy.width, copy.height).data
    let sampled = 0, maxSpread = 0
    for (const mesh of meshes) {
      const box = new T.Box3().setFromObject(mesh)
      for (const axis of [0, 1, 2]) for (const sign of [0, 1]) {
        const lo = box.min.toArray(), hi = box.max.toArray(), colors = []
        const other = [0, 1, 2].filter(a => a !== axis)
        for (const u of [0.25, 0.5, 0.75]) for (const v of [0.25, 0.5, 0.75]) {
          const p = [...lo]; p[axis] = sign ? hi[axis] : lo[axis]
          p[other[0]] += u * (hi[other[0]] - lo[other[0]]); p[other[1]] += v * (hi[other[1]] - lo[other[1]])
          const world = new T.Vector3(...p), projected = world.clone().project(camera)
          if (Math.abs(projected.x) > 0.97 || Math.abs(projected.y) > 0.97 || Math.abs(projected.z) > 1) continue
          const ray = new T.Raycaster(); ray.setFromCamera(new T.Vector2(projected.x, projected.y), camera)
          const hit = ray.intersectObjects(visible)[0]
          if (hit?.object !== mesh || hit.point.distanceTo(world) > 0.001) continue
          const x = Math.floor((projected.x + 1) * 0.5 * copy.width), y = Math.floor((1 - projected.y) * 0.5 * copy.height)
          // Discard raster-edge samples: their antialiasing mixes adjacent faces.
          let interior = true
          for (const dx of [-2, 0, 2]) for (const dy of [-2, 0, 2]) {
            ray.setFromCamera(new T.Vector2((x + dx + 0.5) / copy.width * 2 - 1, 1 - (y + dy + 0.5) / copy.height * 2), camera)
            const pixelHit = ray.intersectObjects(visible)[0]
            if (pixelHit?.object !== mesh || pixelHit.face.normal.getComponent(axis) !== (sign ? 1 : -1)) interior = false
          }
          if (!interior) continue
          const i = (y * copy.width + x) * 4
          colors.push([...image.slice(i, i + 3)])
        }
        if (colors.length < 5) continue
        sampled++
        for (const channel of [0, 1, 2]) maxSpread = Math.max(maxSpread,
          Math.max(...colors.map(c => c[channel])) - Math.min(...colors.map(c => c[channel])))
      }
    }
    return { sampled, maxSpread }
  }, injectBadNear)
}

test('missing per-module bounds render a solid array without fragmented planes across views and scales', async ({ page }) => {
  const initial = await stats(page)
  expect(initial.meshes).toHaveLength(73)
  expect(new Set(initial.meshes.map(m => m.name)).size).toBe(73)
  expect(initial.meshes.every(m => !m.transparent && m.opacity === 1)).toBe(true)
  for (const [index, position] of [[12, -14, 9], [-12, -14, 7], [12, 14, 8], [6, -9, 6]].entries()) {
    await page.evaluate(position => { window.fixture.state.camera = { position, focalPoint: [0, 0, 2], viewUp: [0, 0, 1] } }, position)
    await expect.poll(() => page.evaluate(() => window.viewer.confirmDisplayed())).toMatchObject({ status: 'ready' })
    const current = await stats(page)
    expect(current.near).toBeGreaterThan(0.05)
    expect(current.far / current.near).toBeLessThan(1000)
    const pixels = await planePixels(page)
    expect(pixels.sampled).toBeGreaterThan(10)
    expect(pixels.maxSpread).toBeLessThanOrEqual(5)
    await page.screenshot({ path: path.join(artifacts, `array-view-${index}.png`) })
  }
  await page.setViewportSize({ width: 430, height: 860 })
  await expect.poll(() => page.evaluate(() => window.viewer.confirmDisplayed())).toMatchObject({ status: 'ready' })
  expect((await planePixels(page)).sampled).toBeGreaterThan(5)
  await page.screenshot({ path: path.join(artifacts, 'array-mobile.png') })
  expect(await page.evaluate(() => window.renderErrors)).toEqual([])
})

test('saved box parameters render before OpenSCAD preview or mesh exists', async ({ page }) => {
  await page.evaluate(() => {
    window.fixture.workflow.geometry.params.modules = []
    window.fixture.workflow.configurationDraft.geometry = { boxes: [
      { name: 'ProvisionalBox', purpose: 'visual', position_m: [0, 0, 0], size_m: [1, 1, 1] },
    ] }
    window.fixture.state.draftOnly = true
  })
  await expect.poll(() => page.evaluate(() => window.viewer.confirmDisplayed())).toMatchObject({ status: 'ready' })
  expect((await stats(page)).meshes.map(mesh => mesh.name)).toEqual(['ProvisionalBox'])
  expect(await page.evaluate(() => window.renderErrors)).toEqual([])
  await page.screenshot({ path: path.join(artifacts, 'provisional-box.png') })
})

test('a domain guide touching a solid stays a wireframe without coplanar fill artifacts', async ({ page }) => {
  await page.evaluate(() => {
    window.fixture.workflow.geometry.params.modules = [{name:'Object_guide',role:'visual',
      bbox_min:[0,0,0],bbox_max:[1,1,1],primitives:[{kind:'cube',size:[1,1,1],center:false,
        matrix:[1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]}]}]
    window.fixture.state.domain = {min:[0,0,0],max:[1,1,1]}
    window.fixture.state.visibility = {}
    window.fixture.state.camera = {position:[3,-4,3],focalPoint:[0.5,0.5,0.5],viewUp:[0,0,1]}
  })
  await expect.poll(() => page.evaluate(() => window.viewer.confirmDisplayed())).toMatchObject({status:'ready'})
  const guide = await page.evaluate(() => {
    const group = window.draw.scene.children.flatMap(child => child.children)
      .find(object => object.userData.moduleName === 'Atmosphere_Open')
    return {fills:group.children.filter(object => object.isMesh).length,
      edges:group.children.filter(object => object.isLineSegments).length}
  })
  expect(guide).toEqual({fills:0,edges:1})
  for (const position of [[3,-4,3],[-3,-4,2],[3,4,2]]) {
    await page.evaluate(position => {window.fixture.state.camera = {position,focalPoint:[0.5,0.5,0.5],viewUp:[0,0,1]}}, position)
    const pixels = await planePixels(page)
    expect(pixels.sampled).toBeGreaterThan(1)
    expect(pixels.maxSpread).toBeLessThanOrEqual(5)
  }
  expect(await page.evaluate(() => window.renderErrors)).toEqual([])
})

test('color-only material and group changes update all bodies without camera or geometry replacement', async ({ page }) => {
  const initial = await stats(page)
  const cartons = initial.meshes.filter(m => m.name.startsWith('Object_'))
  expect(new Set(cartons.map(m => m.color.join(','))).size).toBe(1)
  await page.evaluate(() => {
    window.fixture.state.selection = 'Object_0_0_0'
    window.fixture.workflow.configurationDraft.materials[0].name = 'Steel'
  })
  await expect.poll(async () => (await stats(page)).meshes.find(m => m.name === 'Object_0_0_1').color).not.toEqual(cartons[0].color)
  let updated = await stats(page)
  updated.position.forEach((value, axis) => expect(value).toBeCloseTo(initial.position[axis], 9))
  expect(updated.camera).toBe(initial.camera)
  expect(updated.meshes.map(m => m.uuid)).toEqual(initial.meshes.map(m => m.uuid))
  expect(updated.meshes[0].color).not.toEqual(updated.meshes[2].color)
  await page.evaluate(() => {
    window.fixture.state.selection = ''
    window.fixture.workflow.geometryGroups = [{ group_id: 'selection:one', name: 'One group', entity_kind: 'body',
      member_ids: ['Object_0_0_0', 'Support_Object_0_0_0'] }]
  })
  await expect.poll(async () => { const m = (await stats(page)).meshes; return m[0].color.join() === m[1].color.join() }).toBe(true)
  expect(await page.evaluate(() => window.renderErrors)).toEqual([])
})

test('degenerate external bounds use distance fallback instead of destroying depth precision', async ({ page }) => {
  await page.evaluate(() => {
    window.fixture.state.rawBounds = true
    window.fixture.state.camera = { position: [13, -14, 9], focalPoint: [0, 0, 2], viewUp: [0, 0, 1] }
  })
  await expect.poll(async () => (await stats(page)).near).toBeGreaterThan(0.1)
  expect((await planePixels(page)).maxSpread).toBeLessThanOrEqual(5)
})

test('pixel regression detects the old near-plane defect even with opaque materials', async ({ page }) => {
  expect((await planePixels(page)).maxSpread).toBeLessThanOrEqual(5)
  expect((await planePixels(page, true)).maxSpread).toBeGreaterThan(10)
})

test('STL bodies and individual CAD faces retain source colors, visibility and selection after color updates', async ({ page }) => {
  const stl = 'solid plane\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid plane\n'
  await page.route('**/api/render-fixture/*.stl', route => route.fulfill({ contentType: 'application/octet-stream', body: stl }))
  await page.evaluate(() => {
    window.fixture.workflow.geometry.params.modules = [
      { name: 'ImportedBody', stl_url: '/api/render-fixture/body.stl', display_color: [1, 0, 0] },
      { name: 'CadBody', entity_id: 'cad-body', faces: [
        { face_id: 'face-a', stl_url: '/api/render-fixture/a.stl', display_color: [0, 1, 0] },
        { face_id: 'face-b', stl_url: '/api/render-fixture/b.stl', display_color: [0, 0, 1] },
      ] },
    ]
    window.fixture.state.visibility = { 'face-b': false }
  })
  await expect.poll(() => page.evaluate(() => window.viewer.confirmDisplayed())).toMatchObject({ status: 'ready' })
  const initial = await stats(page)
  expect(initial.meshes).toHaveLength(3)
  expect(initial.meshes.every(mesh => !mesh.transparent)).toBe(true)
  expect(initial.meshes.map(mesh => mesh.color).sort()).toEqual([[1, 0, 0], [0, 1, 0], [0, 0, 1]].sort())
  await page.evaluate(() => {
    window.fixture.state.selection = 'cad-body'
    window.fixture.workflow.geometry.params.modules[0].display_color = [0, 1, 1]
  })
  await expect.poll(async () => (await stats(page)).meshes.find(mesh => mesh.name === 'ImportedBody').color).toEqual([0, 1, 1])
  expect((await stats(page)).meshes.map(m => m.uuid)).toEqual(initial.meshes.map(m => m.uuid))
  const visible = await page.evaluate(() => {
    const faces = {}; window.draw.scene.traverse(o => { if (o.userData.patchId) faces[o.userData.patchId] = o.visible }); return faces
  })
  expect(visible).toEqual({ 'face-a': true, 'face-b': false })
  expect(await page.evaluate(() => window.renderErrors)).toEqual([])
})

import { expect, test } from '@playwright/test'

const detail = {
  stage: 'scene_validation', status: 'rejected',
  msg: 'Generated geometry and device changes were not accepted. The previous draft is unchanged.',
  scene_rejections: [{ collection: 'probes', index: 1, name: 'bad_probe',
    reason: 'Device failed schema validation.', issues: [{ path: ['position', 1], message: 'Expected a number.' }] }],
}
const preview = {
  case_name: 'scene_fixture', case_path: '/fixture/scene_fixture', scad_url: '',
  preview_kind: 'csg', bbox_min: [0, 0, 0], bbox_max: [1, 1, 1], parameters: [], repair_log: [],
  modules: [{ name: 'Body', role: 'solid', material: 'steel', label: 'Body', well_formed: true,
    bbox_min: [0, 0, 0], bbox_max: [1, 1, 1], n_triangles: 12,
    primitives: [{ kind: 'cube', size: [1, 1, 1], matrix: [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1] }] }],
}

for (const width of [1440, 820]) {
  test(`rejected scene keeps preview and devices, then permits corrected retry (${width}px)`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 })
    const errors = []
    const writes = []
    let mode = 'reject'
    page.on('pageerror', error => errors.push(error.message))
    await page.route('**/api/**', route => {
      const path = new URL(route.request().url()).pathname
      if (route.request().method() !== 'GET') writes.push(path)
      if (path === '/api/openscad/generate_code') return mode === 'reject'
        ? route.fulfill({ status: 422, json: { detail } })
        : route.fulfill({ json: { scad_code: 'cube(2);', narration: 'Validated draft.', scene_rejections: [],
          scene_settings: { probes: [{ name: 'accepted_probe', position: [0, 0, 1], fields: ['T'] }] } } })
      if (path === '/api/openscad/from_references_stream') return route.fulfill({
        contentType: 'application/x-ndjson', body: JSON.stringify({ kind: 'error', detail }),
      })
      if (path === '/api/openscad/preview_csg') return route.fulfill({ json: preview })
      if (path === '/api/openscad/templates') return route.fulfill({ json: [] })
      if (path === '/api/copilot/providers') return route.fulfill({ json: {
        providers: [{ name: 'codex', models: [{ id: 'test' }], default_model: 'test' }], selected_default: 'codex',
      } })
      return route.fulfill({ json: { items: [], templates: [], cases: [], messages: [] } })
    })
    await page.goto('/')
    await page.evaluate(async initialPreview => {
      const { createApp, h, ref } = await import('/node_modules/.vite/deps/vue.js')
      const { default: Viewport } = await import('/src/components/Viewport.vue')
      const viewport = ref()
      const events = []
      const host = document.createElement('div')
      host.id = 'scene-fixture'
      host.style.cssText = 'position:fixed;inset:0;background:white;z-index:10000'
      document.body.append(host)
      createApp({ render: () => h(Viewport, {
        ref: viewport, workflow: { geometry: null, monitors: {}, initial: {}, suppression: {} },
        onCopilotEvent: event => events.push(event), onUpdate: () => { throw new Error('Rejected scene mutated workflow') },
      }) }).mount(host)
      const draft = await viewport.value.startAiFreeformDraft('scene_fixture')
      Object.assign(draft, { scadCode: 'cube(1);', preview: initialPreview, previewScadCode: 'cube(1);',
        accurateScadCode: 'cube(1);', prompt: 'Add a probe',
        sceneSettings: { sprinklers: [], ignitors: [], initial_regions: [], probes: [{ name: 'retained', position: [0, 0, 0], fields: ['T'] }] } })
      window.sceneFixture = { draft, viewport: viewport.value, events }
    }, preview)
    const host = page.locator('#scene-fixture')
    const update = host.getByRole('button', { name: 'update OpenSCAD with AI', exact: true })
    await expect(update).toBeVisible()
    await page.screenshot({ path: `/tmp/ofw-scene-before-${width}.png` })
    await update.click()
    await expect(host.getByText(/probes \/ bad_probe/).first()).toBeVisible()
    await expect(host.getByText(/position\.1: Expected a number/).first()).toBeVisible()
    expect(await page.evaluate(() => ({ code: window.sceneFixture.draft.scadCode,
      preview: window.sceneFixture.draft.preview.preview_kind,
      probe: window.sceneFixture.draft.sceneSettings.probes[0].name })))
      .toEqual({ code: 'cube(1);', preview: 'csg', probe: 'retained' })
    expect(writes.filter(path => /preview|compile|checkpoint/.test(path))).toEqual([])
    await page.screenshot({ path: `/tmp/ofw-scene-rejected-${width}.png` })
    expect(await host.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true)

    const refineError = await page.evaluate(async () => {
      try { await window.sceneFixture.viewport.refineFreeformScad('Move the probe') }
      catch (error) { return error.response?.data?.detail?.stage }
    })
    expect(refineError).toBe('scene_validation')
    await page.evaluate(() => { window.sceneFixture.draft.referenceFiles = [new File(['x'], 'reference.txt', { type: 'text/plain' })] })
    await update.click()
    await expect.poll(() => page.evaluate(() => window.sceneFixture.draft.error)).toContain('bad_probe')
    expect(await page.evaluate(() => window.sceneFixture.draft.preview.preview_kind)).toBe('csg')
    expect(writes.filter(path => /preview|compile|checkpoint/.test(path))).toEqual([])

    await page.evaluate(() => { window.sceneFixture.draft.referenceFiles = [] })
    mode = 'valid'
    await update.click()
    await expect.poll(() => page.evaluate(() => window.sceneFixture.draft.sceneSettings.probes[0].name)).toBe('accepted_probe')
    await expect.poll(() => page.evaluate(() => window.sceneFixture.draft.preview?.preview_kind)).toBe('csg')
    expect(writes.filter(path => path.endsWith('/preview_csg'))).toHaveLength(1)
    expect(await page.evaluate(() => window.sceneFixture.draft.error)).toBe('')
    expect(errors).toEqual([])
  })
}

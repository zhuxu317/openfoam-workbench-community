import { expect, test } from '@playwright/test'

for (const component of ['ThreeViewport', 'StlPreviewCanvas']) {
  test(`${component} Body picking follows visible surfaces, not a hidden outer shell`, async ({ page }) => {
    const errors = []
    page.on('pageerror', error => errors.push(error.message))
    await page.goto('/')
    await page.route('**/picking-fixture/*.stl', route => {
      const z = route.request().url().includes('outer') ? 1 : 0
      const vertices = [[-1, -1, z], [1, -1, z], [1, 1, z], [-1, -1, z], [1, 1, z], [-1, 1, z]]
      const facets = [0, 3].map(start => `facet normal 0 0 1\nouter loop\n${vertices.slice(start, start + 3).map(v => `vertex ${v.join(' ')}`).join('\n')}\nendloop\nendfacet`).join('\n')
      return route.fulfill({ contentType: 'text/plain', body: `solid fixture\n${facets}\nendsolid fixture` })
    })
    await page.evaluate(async name => {
      const { createApp, h, reactive } = await import('/node_modules/.vite/deps/vue.js')
      const { default: Viewer } = await import(`/src/components/${name}.vue`)
      const state = reactive({ mode: 'face', visibility: {}, selected: null, context: null, surfaceColor: null })
      window.pickingFixture = state
      const points = z => [-1, -1, z, 1, -1, z, 1, 1, z, -1, -1, z, 1, 1, z, -1, 1, z]
      const patches = ['outer', 'inner'].map((id, index) => ({ name: id, patch_id: id, body_id: `${id}-body`, vertices: points(1 - index), indices: [0, 1, 2, 3, 4, 5], color: [0.2, 0.7, 0.6] }))
      const modules = ['outer', 'inner'].map(id => ({ name: id, entity_id: `${id}-body`, faces: [{ face_id: id, stl_url: `/picking-fixture/${id}.stl` }] }))
      const host = document.createElement('div')
      host.id = 'picking-fixture'
      host.style.cssText = 'position:fixed;inset:0;background:white;z-index:10000'
      document.body.append(host)
      createApp({ render: () => h(Viewer, {
        modules, bboxMin: [-1, -1, 0], bboxMax: [1, 1, 1],
        meshData: { patches, bounds: { min: [-1, -1, 0], max: [1, 1, 1] }, blocks: [{ id: 'outer-proxy', name: 'outer proxy', vertices: points(1), indices: [0, 1, 2, 3, 4, 5], edge_vertices: [-1, -1, 1, 1, -1, 1] }] },
        cameraState: { position: [0, 0, 5], focalPoint: [0, 0, 0], viewUp: [0, 1, 0], viewAngle: 45 },
        selectionMode: state.mode, patchVisibility: state.visibility,
        ...(name === 'ThreeViewport' ? { surfaceColor: state.surfaceColor } : {}),
        onGeometrySelect: value => { state.selected = value },
        onGeometryContext: value => { state.context = value },
      }) }).mount(host)
    }, component)
    const canvas = page.locator('#picking-fixture canvas')
    await expect(canvas).toBeVisible()
    const box = await canvas.boundingBox()
    const click = () => page.mouse.click(box.x + box.width * 0.5, box.y + box.height * 0.5)
    await expect.poll(async () => { await click(); return page.evaluate(() => window.pickingFixture.selected?.bodyId) }).toBe('outer-body')
    if (component === 'ThreeViewport') {
      await page.evaluate(() => { window.pickingFixture.mode = 'pointer' })
      const original = await canvas.screenshot()
      await page.evaluate(() => { window.pickingFixture.surfaceColor = [0.7, 0.2, 0.3] })
      await expect.poll(async () => (await canvas.screenshot()).equals(original)).toBe(false)
    }
    await page.evaluate(() => { window.pickingFixture.visibility = { outer: false }; window.pickingFixture.mode = 'body' })
    await expect.poll(async () => { await click(); return page.evaluate(() => window.pickingFixture.selected?.bodyId) }).toBe('inner-body')
    await page.mouse.click(box.x + box.width * 0.5, box.y + box.height * 0.5, { button: 'right' })
    expect(await page.evaluate(() => window.pickingFixture.context.bodyId)).toBe('inner-body')
    await page.evaluate(() => { window.pickingFixture.mode = 'face' })
    await click()
    expect(await page.evaluate(() => window.pickingFixture.selected.patchId)).toBe('inner')
    await page.evaluate(() => { window.pickingFixture.visibility = { outer: false, inner: false }; window.pickingFixture.mode = 'body' })
    await expect.poll(async () => { await click(); return page.evaluate(() => window.pickingFixture.selected) }).toBeNull()
    await page.evaluate(() => { window.pickingFixture.visibility = {}; window.pickingFixture.mode = 'body' })
    await expect.poll(async () => { await click(); return page.evaluate(() => window.pickingFixture.selected?.bodyId) }).toBe('outer-body')
    await page.screenshot({ path: `/tmp/${component}-visible-picking.png` })
    expect(errors).toEqual([])
  })
}

test('Geometry and Mesh background menus switch Pointer, Body and Surface', async ({ page }) => {
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/case/checkpoint', route => route.fulfill({ json: {} }))
  await page.goto('/')
  await page.getByRole('button', { name: /load case/i }).first().click()
  await page.locator('tr').filter({ has: page.getByText('showcase_data_center_ventilation_refined_scad_v1', { exact: true }) }).getByRole('button', { name: 'Load', exact: true }).click()
  for (const view of ['geometry', 'mesh']) {
    await page.getByRole('button', { name: view, exact: true }).click()
    if (view === 'mesh') await expect(page.locator('[data-boundary-rendering]')).toHaveAttribute('data-mesh-ready', 'true', { timeout: 60000 })
    const menu = page.getByTestId(view === 'geometry' ? 'geometry-selection-context-menu' : 'mesh-patch-context-menu')
    const canvas = page.locator('canvas:visible').last()
    await expect(canvas).toBeVisible()
    for (const label of ['Body', 'Surface', 'Pointer']) {
      const bounds = await canvas.boundingBox()
      await page.mouse.click(bounds.x + bounds.width * 0.5, bounds.y + 180, { button: 'right' })
      await expect(menu).toBeVisible()
      await menu.getByRole('button', { name: label, exact: true }).click()
      await expect(menu).toHaveCount(0)
      await page.mouse.click(bounds.x + bounds.width * 0.5, bounds.y + 180, { button: 'right' })
      await expect(menu.getByRole('button', { name: label, exact: true })).toHaveAttribute('aria-pressed', 'true')
      await page.keyboard.press('Escape')
      await expect(menu).toHaveCount(0)
      if (view === 'mesh' && label === 'Body') {
        const viewer = page.locator('[data-boundary-rendering]')
        await expect.poll(async () => Number(await viewer.getAttribute('data-group-visible-cells'))).toBeGreaterThan(0)
        const before = await viewer.getAttribute('data-group-visible-cells')
        await page.mouse.click(bounds.x + bounds.width * 0.5, bounds.y + bounds.height * 0.5, { button: 'right' })
        await expect(viewer).toHaveAttribute('data-selected-body-id', 'scad_FluidDomain')
        await menu.getByRole('button', { name: 'Hide Body', exact: true }).click()
        await expect(viewer).toHaveAttribute('data-group-visible-cells', '0')
        await page.mouse.click(bounds.x + bounds.width * 0.5, bounds.y + 180, { button: 'right' })
        await menu.getByRole('button', { name: 'Show All', exact: true }).click()
        await expect(viewer).toHaveAttribute('data-group-visible-cells', before)
      }
      if (view === 'mesh' && label === 'Pointer') {
        const viewer = page.locator('[data-boundary-rendering]')
        await page.mouse.click(bounds.x + bounds.width * 0.5, bounds.y + bounds.height * 0.5)
        await expect(viewer).toHaveAttribute('data-selected-surface-cells', '0')
      }
    }
    const bounds = await canvas.boundingBox()
    await page.mouse.click(bounds.x + bounds.width * 0.5, bounds.y + 180, { button: 'right' })
    await expect(menu).toBeVisible()
    await page.screenshot({ path: `/tmp/${view}-selection-modes.png` })
    await page.keyboard.press('Escape')
  }
  expect(errors).toEqual([])
})

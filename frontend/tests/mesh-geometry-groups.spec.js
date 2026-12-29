import { expect, test } from '@playwright/test'
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'

async function meshPixelCounts(page, canvas) {
  return page.evaluate(async encoded => {
    const image = new Image()
    image.src = `data:image/png;base64,${encoded}`
    await image.decode()
    const target = document.createElement('canvas')
    target.width = image.width; target.height = image.height
    const context = target.getContext('2d')
    context.drawImage(image, 0, 0)
    const rgba = context.getImageData(0, 0, image.width, image.height).data
    const counts = { orange: 0, cyan: 0, nonwhite: 0 }
    for (let i = 0; i < rgba.length; i += 4) {
      if (rgba[i] > 180 && rgba[i + 1] > 40 && rgba[i + 1] < 150 && rgba[i + 2] < 60) counts.orange++
      if (rgba[i + 1] > rgba[i] + 30 && rgba[i + 2] > rgba[i] + 30) counts.cyan++
      if (Math.min(rgba[i], rgba[i + 1], rgba[i + 2]) < 220) counts.nonwhite++
    }
    return counts
  }, (await canvas.screenshot()).toString('base64'))
}

test('Data Center mesh reuses Geometry groups without changing physical Patch identity', async ({ page }) => {
  const errors = []
  const mutations = []
  page.on('pageerror', error => errors.push(error.message))
  page.on('request', request => {
    if (request.method() !== 'GET' && /\/api\/(solver|freecad|openscad)\//.test(request.url())) mutations.push(request.url())
  })
  await page.route('**/api/case/checkpoint', route => route.fulfill({ json: {} }))
  await page.goto('/')
  await page.getByRole('button', { name: /load case/i }).first().click()
  await page.locator('tr').filter({ has: page.getByText('showcase_data_center_ventilation', { exact: true }) }).getByRole('button', { name: 'Load', exact: true }).click()
  await page.getByRole('button', { name: 'mesh', exact: true }).click()
  const groups = page.getByTestId('mesh-geometry-group')
  await expect(groups).toHaveCount(6, { timeout: 60000 })
  const rack = groups.filter({ hasText: 'Rack surfaces' })
  await expect.poll(async () => Number(await rack.getAttribute('data-matched-cells'))).toBeGreaterThan(0)
  const viewer = page.locator('[data-boundary-rendering="opaque-surface-with-edges"]')
  const before = Number(await viewer.getAttribute('data-group-visible-cells'))
  const rackCount = Number(await rack.getAttribute('data-matched-cells'))
  await rack.getByTitle('Hide mesh group Rack surfaces', { exact: true }).click()
  await expect(viewer).toHaveAttribute('data-group-visible-cells', String(before - rackCount))
  await rack.getByTitle('Show mesh group Rack surfaces', { exact: true }).click()
  await expect(viewer).toHaveAttribute('data-group-visible-cells', String(before))
  await rack.getByTitle('Isolate mesh group Rack surfaces', { exact: true }).click()
  await expect(viewer).toHaveAttribute('data-group-visible-cells', String(rackCount))
  const canvas = viewer.locator('canvas').first()
  const pixels = (await canvas.screenshot()).toString('base64')
  expect(await page.evaluate(async encoded => {
    const image = new Image()
    image.src = `data:image/png;base64,${encoded}`
    await image.decode()
    const target = document.createElement('canvas')
    target.width = image.width; target.height = image.height
    const context = target.getContext('2d')
    context.drawImage(image, 0, 0)
    const data = context.getImageData(0, 0, image.width, image.height).data
    let colored = 0
    for (let i = 0; i < data.length; i += 4) if (data[i + 1] > data[i] + 30 && data[i + 1] > data[i + 2] + 10) colored++
    return colored
  }, pixels)).toBeGreaterThan(500)
  await page.screenshot({ path: '/tmp/prepfoam-mesh-rack-group.png' })
  await page.getByRole('button', { name: 'Show all groups', exact: true }).click()
  await expect(viewer).toHaveAttribute('data-group-visible-cells', String(before))
  await expect(viewer.getByText('FluidDomain', { exact: true }).first()).toBeVisible()
  const bounds = await canvas.boundingBox()
  const menu = page.getByTestId('mesh-patch-context-menu')
  let picked = null
  for (const y of [0.4, 0.5, 0.6, 0.3]) {
    for (const x of [0.4, 0.5, 0.3, 0.6]) {
      const point = { x: bounds.x + bounds.width * x, y: bounds.y + bounds.height * y }
      await page.mouse.click(point.x, point.y, { button: 'right' })
      if (await menu.getAttribute('data-face-id')) { picked = point; break }
      await page.keyboard.press('Escape')
    }
    if (picked) break
  }
  expect(picked).not.toBeNull()
  const faceId = await menu.getAttribute('data-face-id')
  const pickedGroupName = await menu.getByRole('button', { name: /^Hide group:/ }).first().textContent()
  await menu.getByRole('button', { name: 'Hide Face', exact: true }).click()
  await expect(menu).toHaveCount(0)
  await expect.poll(async () => Number(await viewer.getAttribute('data-group-visible-cells'))).toBeLessThan(before)
  await page.mouse.click(picked.x, picked.y, { button: 'right' })
  await expect(menu).toBeVisible()
  expect(await menu.getAttribute('data-face-id')).not.toBe(faceId)
  const groupButton = menu.getByRole('button', { name: /^Hide group:/ }).first()
  if (await groupButton.count()) {
    const afterFace = Number(await viewer.getAttribute('data-group-visible-cells'))
    await groupButton.click()
    await expect.poll(async () => Number(await viewer.getAttribute('data-group-visible-cells'))).toBeLessThan(afterFace)
    await page.mouse.click(picked.x, picked.y, { button: 'right' })
  }
  await menu.getByRole('button', { name: 'Show All', exact: true }).click()
  await expect(viewer).toHaveAttribute('data-group-visible-cells', String(before))
  await page.mouse.click(picked.x, picked.y, { button: 'right' })
  await menu.getByRole('button', { name: pickedGroupName, exact: true }).click()
  await expect.poll(async () => Number(await viewer.getAttribute('data-group-visible-cells'))).toBeLessThan(before)
  await page.getByRole('button', { name: 'Show all groups', exact: true }).click()
  await expect(viewer).toHaveAttribute('data-group-visible-cells', String(before))
  await page.mouse.click(bounds.x + bounds.width * 0.5, bounds.y + bounds.height - 45, { button: 'right' })
  await expect(menu.getByRole('button', { name: 'Show All', exact: true })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(menu).toHaveCount(0)
  await page.mouse.click(picked.x, picked.y, { button: 'right' })
  await expect(menu).toBeVisible()
  await page.getByText(/^viewport$/i).click()
  await expect(menu).toHaveCount(0)
  await page.screenshot({ path: '/tmp/prepfoam-mesh-context-menu-restored.png' })
  await page.setViewportSize({ width: 1280, height: 800 })
  await page.screenshot({ path: '/tmp/prepfoam-mesh-groups-compact.png' })
  await page.getByRole('button', { name: 'geometry', exact: true }).click()
  await page.getByRole('button', { name: 'mesh', exact: true }).click()
  await expect(groups).toHaveCount(6)
  await expect(viewer).toHaveAttribute('data-group-visible-cells', String(before))
  await page.getByTestId('simulation-tree-splitter').dblclick()
  await page.setViewportSize({ width: 430, height: 860 })
  await page.getByRole('button', { name: 'Hide Patches panel', exact: true }).click()
  await expect(canvas).toBeVisible()
  await page.screenshot({ path: '/tmp/prepfoam-mesh-groups-mobile.png' })
  expect(errors).toEqual([])
  expect(mutations).toEqual([])
})

test('Refined Data Center selects and hides a holed ceiling, then picks an interior surface', async ({ page }) => {
  const errors = [], mutations = []
  page.on('pageerror', error => errors.push(error.message))
  page.on('request', request => {
    if (request.method() !== 'GET' && /\/api\/(solver|freecad|openscad)\//.test(request.url())) mutations.push(request.url())
  })
  await page.route('**/api/case/checkpoint', route => route.fulfill({ json: {} }))
  await page.goto('/')
  await page.getByRole('button', { name: /load case/i }).first().click()
  await page.locator('tr').filter({ has: page.getByText('showcase_data_center_ventilation_refined_scad_v1', { exact: true }) }).getByRole('button', { name: 'Load', exact: true }).click()
  await page.getByRole('button', { name: 'mesh', exact: true }).click()
  const viewer = page.locator('[data-boundary-rendering="opaque-surface-with-edges"]')
  await expect.poll(async () => Number(await viewer.getAttribute('data-group-visible-cells')), { timeout: 60000 }).toBeGreaterThan(10000)
  await expect(page.getByTestId('mesh-geometry-group')).toHaveCount(6)
  const caseHashes = () => ['.viscfd_metadata.json', 'constant/polyMesh/boundary', 'constant/polyMesh/points', 'constant/polyMesh/faces'].map(file =>
    createHash('sha256').update(readFileSync(new URL(`../../data/cases/showcase_data_center_ventilation_refined_scad_v1/${file}`, import.meta.url))).digest('hex'))
  // The existing load endpoint reconciles metadata; inspection must not write after hydration.
  const hydratedHashes = caseHashes()
  await page.getByRole('button', { name: 'Hide Patches panel', exact: true }).click()
  const before = Number(await viewer.getAttribute('data-group-visible-cells'))
  const canvas = viewer.locator('canvas').first()
  const bounds = await canvas.boundingBox()
  const menu = page.getByTestId('mesh-patch-context-menu')
  let ceilingPoint
  for (const y of [0.4, 0.3, 0.5, 0.6]) {
    for (const x of [0.5, 0.4, 0.6, 0.3, 0.7]) {
      const point = { x: bounds.x + bounds.width * x, y: bounds.y + bounds.height * y }
      await page.mouse.click(point.x, point.y, { button: 'right' })
      const position = JSON.parse(await menu.getAttribute('data-pick-position'))
      if (Math.abs(position[2] - 3.2) < 0.00001 && Number(await menu.getAttribute('data-surface-cells')) > 100) { ceilingPoint = point; break }
      await page.keyboard.press('Escape')
    }
    if (ceilingPoint) break
  }
  expect(ceilingPoint, 'the actual holed room ceiling must be pickable').toBeTruthy()
  await expect(menu).toHaveAttribute('data-face-id', '')
  const ceilingCells = Number(await menu.getAttribute('data-surface-cells'))
  const ceilingSeed = await menu.getAttribute('data-source-cell')
  expect(ceilingCells).toBeLessThan(before)
  await expect(viewer).toHaveAttribute('data-selected-surface-cells', String(ceilingCells))
  await page.keyboard.press('Escape')
  // Left click uses the same surface selection as the context menu.
  await page.mouse.click(ceilingPoint.x, ceilingPoint.y)
  await expect(viewer).toHaveAttribute('data-selected-source-cell', ceilingSeed)
  await expect(viewer).toHaveAttribute('data-selected-surface-cells', String(ceilingCells))
  await page.screenshot({ path: '/tmp/prepfoam-mesh-ceiling-selected.png' })
  const selectedColors = await meshPixelCounts(page, canvas)
  expect(selectedColors.orange).toBeGreaterThan(500)
  expect(selectedColors.cyan).toBeGreaterThan(500)
  await page.mouse.click(ceilingPoint.x, ceilingPoint.y, { button: 'right' })
  await menu.getByRole('button', { name: 'Hide surface', exact: true }).click()
  await expect(viewer).toHaveAttribute('data-group-visible-cells', String(before - ceilingCells))
  await page.screenshot({ path: '/tmp/prepfoam-mesh-ceiling-hidden.png' })
  await page.mouse.click(ceilingPoint.x, ceilingPoint.y, { button: 'right' })
  expect(await menu.getAttribute('data-source-cell')).not.toBe(ceilingSeed)
  const interiorPosition = JSON.parse(await menu.getAttribute('data-pick-position'))
  expect(interiorPosition).toHaveLength(3)
  expect(interiorPosition[2]).toBeLessThan(3.19)
  expect(Number(await menu.getAttribute('data-surface-cells'))).toBeGreaterThan(0)
  await page.screenshot({ path: '/tmp/prepfoam-mesh-interior-selected.png' })
  await menu.getByRole('button', { name: /^Hide (Face|surface)$/ }).click()
  await expect.poll(async () => Number(await viewer.getAttribute('data-group-visible-cells'))).toBeLessThan(before - ceilingCells)
  await page.mouse.click(ceilingPoint.x, ceilingPoint.y, { button: 'right' })
  await menu.getByRole('button', { name: 'Show All', exact: true }).click()
  await expect(viewer).toHaveAttribute('data-group-visible-cells', String(before))
  await expect(viewer).toHaveAttribute('data-selected-surface-cells', '0')
  await page.mouse.move(ceilingPoint.x, ceilingPoint.y)
  await page.mouse.down()
  await page.mouse.move(ceilingPoint.x + 30, ceilingPoint.y + 25, { steps: 5 })
  await page.mouse.up()
  await expect(viewer).toHaveAttribute('data-selected-surface-cells', '0')
  await page.setViewportSize({ width: 430, height: 860 })
  await page.getByTestId('simulation-tree-splitter').dblclick()
  await expect(canvas).toBeVisible()
  await page.screenshot({ path: '/tmp/prepfoam-mesh-surfaces-mobile.png' })
  expect((await meshPixelCounts(page, canvas)).nonwhite).toBeGreaterThan(500)
  expect(caseHashes()).toEqual(hydratedHashes)
  expect(errors).toEqual([])
  expect(mutations).toEqual([])
})

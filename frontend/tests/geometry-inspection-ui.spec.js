import { expect, test } from '@playwright/test'

async function loadCase(page, caseName) {
  await page.getByRole('button', { name: /load case/i }).first().click()
  const row = page.locator('tr').filter({ hasText: caseName }).first()
  await expect(row).toBeVisible()
  await row.getByRole('button', { name: 'Load', exact: true }).click()
  await page.getByRole('button', { name: 'geometry', exact: true }).click()
}

test('hybrid Data Center geometry supports face inspection without changing mesh patches', async ({ page }) => {
  const runtimeErrors = []
  page.on('pageerror', error => runtimeErrors.push(error.message))
  page.on('console', message => {
    if (message.type() === 'error') runtimeErrors.push(message.text())
  })

  await page.goto('/')
  await loadCase(page, 'showcase_data_center_ventilation')

  const sources = page.getByTestId('geometry-source-node')
  await expect(sources).toHaveCount(2)
  await expect(page.getByText('Imported CAD · model.step', { exact: true })).toBeVisible()
  await expect(page.getByText('OpenSCAD · auxiliary.scad', { exact: true })).toBeVisible()

  await page.getByRole('button', { name: 'Expand body Fluid domain' }).click()
  await expect(page.getByTestId('geometry-face-node')).toHaveCount(86)
  await expect(page.getByText('Room envelope', { exact: true })).toBeVisible()
  await expect(page.getByText('Rack surfaces', { exact: true })).toBeVisible()
  await expect(page.getByTestId('geometry-group').filter({ hasText: 'Supply inlet candidates' })).toContainText('inlet')

  const firstFace = page.getByTestId('geometry-face-node').first()
  const hideFace = firstFace.getByRole('button', { name: /^Hide face / })
  await hideFace.click()
  await expect(firstFace.getByRole('button', { name: /^Show face / })).toBeVisible()

  await page.getByRole('button', { name: 'Open enclosure', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Close enclosure', exact: true })).toBeVisible()

  await page.getByLabel('Clip geometry').check()
  await expect(page.getByTestId('geometry-section-controls').getByRole('slider')).toBeVisible()

  const canvas = page.locator('canvas:visible').last()
  await expect(canvas).toBeVisible()
  await expect.poll(() => canvas.evaluate(element => element.toDataURL('image/png').length)).toBeGreaterThan(1000)
  expect(runtimeErrors).toEqual([])
})

for (const showcase of [
  {
    caseName: 'showcase_fm_cardboard_box_rack_geometry',
    bodies: ['Corrugated cardboard boxes', 'Wood pallets'],
  },
  {
    caseName: 'showcase_urban_heatwave_campus',
    bodies: ['Campus buildings', 'General land', 'Hardscape and parking', 'Grass and green space', 'Water and wetland'],
  },
]) {
  test(`${showcase.caseName} keeps Imported CAD bodies separate from OpenSCAD guides`, async ({ page }) => {
    const runtimeErrors = []
    page.on('pageerror', error => runtimeErrors.push(error.message))
    page.on('console', message => {
      if (message.type() === 'error') runtimeErrors.push(message.text())
    })

    await page.goto('/')
    await loadCase(page, showcase.caseName)

    await expect(page.getByTestId('geometry-source-node')).toHaveCount(2)
    await expect(page.getByText('Imported CAD · showcase geometry', { exact: true })).toBeVisible()
    await expect(page.getByText('OpenSCAD · auxiliary.scad', { exact: true })).toBeVisible()
    await expect(page.getByTestId('geometry-body-node')).toHaveCount(showcase.bodies.length + 1)
    for (const body of showcase.bodies) await expect(page.getByText(body, { exact: true })).toBeVisible()

    const firstBody = page.getByTestId('geometry-body-node').first()
    await firstBody.getByRole('button', { name: /^Hide body / }).click()
    await expect(firstBody.getByRole('button', { name: /^Show body / })).toBeVisible()
    await firstBody.getByRole('button', { name: /^Show body / }).click()

    const canvas = page.locator('canvas:visible').last()
    await expect(canvas).toBeVisible()
    await expect.poll(() => canvas.evaluate(element => element.toDataURL('image/png').length)).toBeGreaterThan(1000)
    expect(runtimeErrors).toEqual([])
  })
}

test('FM source parameters locate real dimensions in the hybrid CAD viewport', async ({ page }) => {
  const runtimeErrors = []
  const mutations = []
  page.on('pageerror', error => runtimeErrors.push(error.message))
  page.on('request', request => {
    if (request.method() !== 'GET' && /\/api\/(geometry|freecad|openscad)\//.test(request.url())) {
      mutations.push(request.url())
    }
  })
  await page.goto('/')
  await loadCase(page, 'showcase_fm_cardboard_box_rack_geometry')
  await page.getByRole('button', { name: 'Parameters', exact: true }).click()
  const panel = page.getByTestId('imported-geometry-parameters')
  await expect(panel).toBeVisible()
  await expect(panel.locator('[data-parameter="source:count_x"]')).toContainText('6')
  await expect(panel.locator('[data-parameter="source:count_y"]')).toContainText('2')
  await expect(panel.locator('[data-parameter="source:count_z"]')).toContainText('3')
  await expect(panel.locator('input')).toHaveCount(0)

  const canvas = page.locator('canvas:visible').last()
  await expect.poll(() => canvas.evaluate(element => element.toDataURL().length)).toBeGreaterThan(1000)
  await expect.poll(() => canvas.evaluate(element => Math.abs(
    element.clientWidth - element.parentElement.clientWidth,
  ))).toBeLessThanOrEqual(1)
  const before = await canvas.evaluate(element => element.toDataURL())
  await panel.locator('[data-parameter="source:flue_x"]').hover()
  await expect(page.getByTestId('geometry-parameter-hint')).toContainText('Flue gap (X)')
  await expect(page.getByTestId('geometry-parameter-dimension')).toBeVisible()
  await expect(page.getByTestId('geometry-parameter-dimension')).toContainText('0.15m')
  await expect.poll(() => canvas.evaluate(element => Math.abs(
    element.clientWidth - element.parentElement.clientWidth,
  ))).toBeLessThanOrEqual(1)
  await expect.poll(() => canvas.evaluate(element => element.toDataURL())).not.toBe(before)
  await page.screenshot({ path: '/tmp/prepfoam-fm-parameter-hover.png' })

  await canvas.hover()
  await expect(page.getByTestId('geometry-parameter-hint')).toHaveCount(0)
  await expect.poll(() => canvas.evaluate(element => element.toDataURL())).toBe(before)
  await panel.locator('[data-parameter="source:box_z"]').focus()
  await expect(page.getByTestId('geometry-parameter-hint')).toContainText('Box height')
  await expect(page.getByTestId('geometry-parameter-dimension')).toContainText('1.07m')
  await page.setViewportSize({ width: 1280, height: 800 })
  await expect.poll(() => canvas.evaluate(element => Math.abs(
    element.clientWidth - element.parentElement.clientWidth,
  ))).toBeLessThanOrEqual(1)
  expect(mutations).toEqual([])
  expect(runtimeErrors).toEqual([])
})

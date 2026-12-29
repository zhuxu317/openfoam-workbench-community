import { expect, test } from '@playwright/test'

const cases = [
  'showcase_fm_cardboard_box_rack_geometry_refined_scad_v1',
  'showcase_data_center_ventilation_refined_scad_v1',
  'showcase_drivaer_external_aero_refined_scad_v2',
  'showcase_urban_heatwave_campus_refined_scad_v1',
  'showcase_urban_heatwave_campus_multimodal_v2',
  'showcase_alpine_terrain_wind_refined_scad_v1',
]

for (const name of cases) test(`refined showcase geometry and mesh: ${name}`, async ({ page }) => {
  test.setTimeout(180000)
  const errors = [], mutations = []
  page.on('pageerror', error => errors.push(error.message))
  page.on('request', request => {
    if (request.method() !== 'GET' && /\/api\/(solver|freecad|openscad)\//.test(request.url())) mutations.push(request.url())
  })
  await page.route('**/api/case/checkpoint', route => route.fulfill({ json: {} }))
  await page.goto('/')
  await page.getByRole('button', { name: /load case/i }).first().click()
  await page.locator('tr').filter({ has: page.getByText(name, { exact: true }) }).getByRole('button', { name: 'Load', exact: true }).click()
  await page.getByRole('button', { name: 'geometry', exact: true }).click()
  await expect(page.locator('canvas').first()).toBeVisible({ timeout: 60000 })
  if (name === 'showcase_urban_heatwave_campus_multimodal_v2') {
    const evidence = page.getByTestId('geometry-evidence')
    await evidence.locator('summary').first().click()
    await expect(evidence.locator('summary').first()).toContainText('(195)')
    await evidence.getByLabel('Filter dimension evidence').fill('illustrative_estimate')
    await expect(evidence.locator('details')).toHaveCount(76)
    await evidence.getByLabel('Filter dimension evidence').fill('excluded')
    await expect(evidence.locator('details')).toHaveCount(15)
    await expect(evidence.locator('details').first()).toContainText('Not modelled')
    await evidence.getByLabel('Filter dimension evidence').fill('506437297')
    await expect(evidence.locator('details')).toHaveCount(1)
    await expect(evidence.locator('details').first()).toContainText('12 m')
    await evidence.locator('details summary').click()
    await expect(evidence).toContainText('official levels derived')
  }
  await page.screenshot({ path: `/tmp/${name}-geometry.png` })
  await page.getByRole('button', { name: 'mesh', exact: true }).click()
  const viewer = page.locator('[data-boundary-rendering="opaque-surface-with-edges"]')
  await expect.poll(async () => Number(await viewer.getAttribute('data-boundary-surface-actors')), { timeout: 120000 }).toBeGreaterThan(0)
  if (name.includes('data_center')) {
    await expect(page.getByTestId('mesh-geometry-group')).toHaveCount(6)
    await page.getByTitle('Isolate mesh group Rack surfaces', { exact: true }).click()
  } else {
    for (const patch of ['Atmosphere_Open', 'Ceiling', 'Floor', '2-D internal grid']) {
      const checkbox = viewer.getByRole('checkbox', { name: patch, exact: true })
      if (await checkbox.count()) await checkbox.uncheck()
    }
  }
  const meshBounds = await viewer.locator('canvas').first().boundingBox()
  await page.mouse.move(meshBounds.x + meshBounds.width * 0.5, meshBounds.y + meshBounds.height * 0.6)
  await page.mouse.wheel(0, name.includes('urban') || name.includes('terrain') ? -150 : -450)
  const canvas = viewer.locator('canvas').first()
  const png = (await canvas.screenshot()).toString('base64')
  expect(await page.evaluate(async encoded => {
    const image = new Image()
    image.src = `data:image/png;base64,${encoded}`
    await image.decode()
    const canvas = document.createElement('canvas')
    canvas.width = image.width; canvas.height = image.height
    const context = canvas.getContext('2d')
    context.drawImage(image, 0, 0)
    const pixels = context.getImageData(0, 0, image.width, image.height).data
    let nonwhite = 0
    for (let i = 0; i < pixels.length; i += 4) if (Math.min(pixels[i], pixels[i + 1], pixels[i + 2]) < 210) nonwhite++
    return nonwhite
  }, png)).toBeGreaterThan(2000)
  await page.screenshot({ path: `/tmp/${name}-mesh.png` })
  if (name === 'showcase_urban_heatwave_campus_multimodal_v2') {
    for (const patch of ['Ground_GeneralLand', 'Ground_Green', 'Ground_Hardscape', 'Ground_Water']) {
      await viewer.getByRole('checkbox', { name: patch, exact: true }).uncheck()
    }
    await viewer.getByRole('checkbox', { name: 'Patch names', exact: true }).uncheck()
    await viewer.getByRole('checkbox', { name: 'Boundary face edges', exact: true }).uncheck()
    await page.screenshot({ path: `/tmp/${name}-mesh-buildings.png` })
  }
  if (name.includes('data_center')) await expect(page.getByTestId('mesh-geometry-group')).toHaveCount(6)
  expect(errors).toEqual([])
  expect(mutations).toEqual([])
})

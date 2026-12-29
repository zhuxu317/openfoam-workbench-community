import { expect, test } from '@playwright/test'

const compact = process.env.PREPFOAM_THU_COMPACT === '1'
const caseName = compact ? 'showcase_thu_historic_campus_compact_v2' : 'showcase_thu_historic_campus_v2'
const buildingCount = compact ? 11 : 71

async function coloredPixels(page, canvas) {
  const encoded = (await canvas.screenshot()).toString('base64')
  return page.evaluate(async data => {
    const image = new Image()
    image.src = `data:image/png;base64,${data}`
    await image.decode()
    const sample = document.createElement('canvas')
    sample.width = image.width; sample.height = image.height
    const context = sample.getContext('2d')
    context.drawImage(image, 0, 0)
    const pixels = context.getImageData(0, 0, image.width, image.height).data
    let count = 0
    for (let i = 0; i < pixels.length; i += 4) {
      const rgb = [pixels[i], pixels[i + 1], pixels[i + 2]]
      if (Math.max(...rgb) - Math.min(...rgb) > 20 && Math.min(...rgb) < 190) count++
    }
    return count
  }, encoded)
}

async function mainCanvas(container) {
  const canvases = container.locator('canvas')
  const index = await canvases.evaluateAll(nodes => nodes.map((node, index) => ({ index, area: node.clientWidth * node.clientHeight })).sort((a, b) => b.area - a.area)[0].index)
  return canvases.nth(index)
}

test('THU gallery entry preserves internal-case provenance and loads its real cover', async ({ page }) => {
  await page.route('**/api/**', route => route.request().method() === 'GET' ? route.continue() : route.abort())
  await page.goto('/')
  const title = 'Tsinghua Compact · Photo-informed Geometry'
  const card = page.locator('article').filter({ has: page.getByText(title, { exact: true }) })
  await expect(card).toHaveCount(1)
  await card.scrollIntoViewIfNeeded()
  await expect(card).toHaveText(title)
  await expect(card.getByRole('button', {name:title,exact:true})).toHaveAttribute('title', /\nCase · /)
  const cover = card.getByAltText(title)
  await expect.poll(() => cover.evaluate(image => image.complete && image.naturalWidth > 400)).toBeTruthy()
  await page.screenshot({ path: '/tmp/thu-campus-gallery.png' })
})

test('THU teaching case: independent landmarks, evidence and real boundary mesh', async ({ page }) => {
  test.setTimeout(180000)
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  if (compact) {
    await page.route('**/src/components/VtkMeshViewer.vue*', async route => {
      await new Promise(resolve => setTimeout(resolve, 35000))
      await route.continue()
    })
  }
  await page.route('**/api/case/checkpoint', route => route.fulfill({ json: {} }))
  await page.goto('/')
  await page.getByRole('button', { name: /load case/i }).first().click()
  await page.locator('tr').filter({ has: page.getByText(caseName, { exact: true }) }).getByRole('button', { name: 'Load', exact: true }).click()
  await page.getByRole('button', { name: 'geometry', exact: true }).click()
  await expect(page.locator('canvas').first()).toBeVisible({ timeout: 60000 })
  const evidence = page.getByTestId('geometry-evidence')
  await evidence.locator('summary').first().click()
  await expect(evidence.locator('summary').first()).toContainText(`(${buildingCount})`)
  await evidence.getByLabel('Filter dimension evidence').fill('Tsinghua_Auditorium')
  await expect(evidence.locator('details')).toHaveCount(1)
  await expect(evidence.locator('details').first()).toContainText('27 m')
  await evidence.locator('details summary').click()
  await expect(evidence).toContainText('official reported')
  const groups = page.getByTestId('geometry-group')
  await page.getByRole('button', { name: 'Body groups', exact: true }).click()
  await expect(groups.filter({ hasText: 'Historic landmarks' })).toHaveCount(1)
  await expect(groups.filter({ hasText: 'Surrounding buildings' })).toHaveCount(1)
  await expect(groups.filter({ hasText: 'Grass and gardens' })).toHaveCount(1)
  await expect(groups.filter({ hasText: 'Water surfaces' })).toHaveCount(1)
  if (compact) await expect(groups.filter({ hasText: 'Recreation ground' })).toHaveCount(1)
  const geometryCanvas = await mainCanvas(page)
  await expect.poll(() => coloredPixels(page, geometryCanvas), { timeout: 90000 }).toBeGreaterThan(10000)
  await page.screenshot({ path: '/tmp/thu-campus-geometry.png' })
  await geometryCanvas.screenshot({ path: '/tmp/thu-campus-cover.png' })
  await page.getByTitle('Isolate Historic landmarks', { exact: true }).click()
  await expect(page.getByTitle('Show Surrounding buildings', { exact: true })).toBeVisible()
  await expect(page.getByTitle('Show General ground', { exact: true })).toBeVisible()
  await page.screenshot({ path: '/tmp/thu-campus-landmarks.png' })
  for (const group of ['Surrounding buildings', 'General ground', 'Grass and gardens', 'Water surfaces']) {
    await page.getByTitle(`Show ${group}`, { exact: true }).click()
  }
  if (compact) await page.getByTitle('Show Recreation ground', { exact: true }).click()
  await page.getByRole('button', { name: 'mesh', exact: true }).click()
  if (compact) {
    await page.waitForTimeout(31000)
    await expect(page.getByText('prepFoam startup error', { exact: true })).toHaveCount(0)
  }
  const viewer = page.locator('[data-boundary-rendering="opaque-surface-with-edges"]')
  await expect.poll(async () => Number(await viewer.getAttribute('data-boundary-surface-actors')), { timeout: 120000 }).toBeGreaterThan(buildingCount - 1)
  for (const patch of ['Atmosphere_Open', 'Ceiling', 'Floor']) {
    const checkbox = viewer.getByRole('checkbox', { name: patch, exact: true })
    if (await checkbox.count()) await checkbox.uncheck()
  }
  await viewer.getByRole('checkbox', { name: 'Patch names', exact: true }).uncheck()
  await expect(viewer.getByRole('checkbox', { name: 'Second_Gate', exact: true })).toBeVisible()
  await expect(viewer.getByRole('checkbox', { name: 'Tsinghua_Auditorium', exact: true })).toBeVisible()
  await expect(viewer.getByRole('checkbox', { name: 'Old_Tsinghua_School', exact: true })).toBeVisible()
  await page.screenshot({ path: '/tmp/thu-campus-mesh.png' })
  for (const patch of ['Ground_General', 'Ground_Green', 'Ground_Water']) {
    await viewer.getByRole('checkbox', { name: patch, exact: true }).uncheck()
  }
  if (compact) await viewer.getByRole('checkbox', { name: 'Ground_Recreation', exact: true }).uncheck()
  await viewer.getByRole('checkbox', { name: 'Boundary face edges', exact: true }).uncheck()
  await expect.poll(async () => coloredPixels(page, await mainCanvas(viewer)), { timeout: 30000 }).toBeGreaterThan(2000)
  await page.screenshot({ path: '/tmp/thu-campus-mesh-buildings.png' })
  await expect(page.getByText('prepFoam startup error', { exact: true })).toHaveCount(0)
  expect(errors).toEqual([])
})

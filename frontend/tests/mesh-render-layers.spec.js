import { expect, test } from '@playwright/test'

const caseName = 'demo_mixer_0p3s_20261103'

async function authenticate(page) {
  const username = process.env.PREPFOAM_DEMO_USERNAME
  const password = process.env.PREPFOAM_DEMO_PASSWORD
  if (!username || !password) return
  await page.setExtraHTTPHeaders({
    Authorization: `Basic ${Buffer.from(`${username}:${password}`).toString('base64')}`,
  })
}

test('mesh layers remain stable across angle, zoom and repeated view switches', async ({ page }, testInfo) => {
  await authenticate(page)
  const runtimeErrors = []
  page.on('pageerror', error => runtimeErrors.push(error.message))
  const response = await page.request.get('/api/case/list')
  expect(response.ok()).toBe(true)
  const { cases } = await response.json()
  const savedCase = cases.find(record => record.name === caseName)
  expect(savedCase, `Install the ${caseName} case fixture`).toBeDefined()
  await page.goto(`/?workspace=foam-generic&case_path=${encodeURIComponent(savedCase.path)}#cell=Geometry`)
  await page.getByRole('button', { name: 'mesh', exact: true }).click()

  const viewer = page.locator('section[data-boundary-surface-actors]').last()
  const layers = page.getByTestId('mesh-display-layers')
  await expect(layers).toBeVisible({ timeout: 60_000 })
  await expect(viewer).toHaveAttribute('data-boundary-rendering', 'opaque-surface-with-edges')
  await expect(page.getByText('mesh boundary only · no solid geometry overlay')).toHaveCount(0)
  await page.getByRole('button', { name: 'Hide Patches panel' }).click()
  await expect(page.getByTitle('Show Patches panel')).toBeVisible()
  await page.getByTitle('Show Patches panel').click()
  await expect(viewer).not.toHaveAttribute('data-boundary-surface-actors', '0')
  const initialActors = await viewer.getAttribute('data-total-mesh-actors')

  await page.getByRole('button', { name: 'View from +X', exact: true }).last().click()
  await page.waitForTimeout(350)
  await page.screenshot({
    path: testInfo.outputPath('mixer-mesh-x.png'),
    fullPage: true,
  })

  const canvas = viewer.locator('canvas').last()
  await canvas.hover()
  await page.mouse.wheel(0, -700)
  await page.waitForTimeout(250)
  await page.screenshot({
    path: testInfo.outputPath('mixer-mesh-zoom.png'),
    fullPage: true,
  })

  for (let index = 0; index < 3; index += 1) {
    await page.getByRole('button', { name: 'results', exact: true }).click()
    await expect(viewer).toBeHidden()
    await page.getByRole('button', { name: 'mesh', exact: true }).click()
    await expect(viewer).toHaveAttribute('data-total-mesh-actors', initialActors)
  }
  expect(runtimeErrors).toEqual([])
})

test('hiding or deleting an interactive slice restores the unsliced mesh', async ({ page }) => {
  await authenticate(page)
  const runtimeErrors = []
  page.on('pageerror', error => runtimeErrors.push(error.message))
  await page.goto('/')
  await page.getByRole('button', { name: /load case/i }).first().click()
  const row = page.locator('tr').filter({ hasText: 'benchmark_mccaffrey_21p7kw' }).first()
  await expect(row).toBeVisible({ timeout: 30_000 })
  await row.getByRole('button', { name: 'Load', exact: true }).click()
  await page.getByRole('button', { name: 'mesh', exact: true }).click()

  const viewer = page.locator('section[data-boundary-surface-actors]').last()
  await expect(page.getByTestId('mesh-display-layers')).toBeVisible({ timeout: 60_000 })
  await page.getByTitle('Add Z center slice').click()
  await expect(viewer).toHaveAttribute('data-slice-tool-active', 'true')
  await expect.poll(async () => Number(await viewer.getAttribute('data-visible-slice-actors'))).toBeGreaterThan(0)

  const visibility = page.locator('input[title="Show or hide this slice"]')
  await visibility.uncheck()
  await expect(viewer).toHaveAttribute('data-slice-tool-active', 'false')
  await expect(viewer).toHaveAttribute('data-visible-slice-actors', '0')

  await visibility.check()
  await expect(viewer).toHaveAttribute('data-slice-tool-active', 'true')
  await page.getByTitle('Delete slice').click()
  await expect(viewer).toHaveAttribute('data-slice-tool-active', 'false')
  await expect(viewer).toHaveAttribute('data-visible-slice-actors', '0')
  await page.screenshot({
    path: '../docs/evidence/case-view-isolation/mesh-slice-cancelled.png',
    fullPage: true,
  })
  expect(runtimeErrors).toEqual([])
})

test('surface-film asset invalidation does not delete data during a render pass', async ({ page }) => {
  await authenticate(page)
  const runtimeErrors = []
  page.on('pageerror', error => runtimeErrors.push(error.message))
  await page.goto('/')
  await page.getByRole('button', { name: /load case/i }).first().click()
  const row = page.locator('tr').filter({ hasText: 'benchmark_fm_rack_2x6x3' }).first()
  await expect(row).toBeVisible({ timeout: 30_000 })
  await row.getByRole('button', { name: 'Load', exact: true }).click()
  await page.getByRole('button', { name: 'mesh', exact: true }).click()

  const viewer = page.locator('section[data-surface-film-actors]').last()
  await expect(viewer).toHaveAttribute('data-surface-film-actors', '1', { timeout: 60_000 })
  await expect(page.getByText(/Surface film · 31,260 cells/)).toBeVisible()

  await viewer.evaluate(async (element) => {
    const { invalidateCaseAssets } = await import('/src/stores/caseAssets.js')
    let instance = element.__vueParentComponent
    while (instance && instance.type?.__name !== 'VtkMeshViewer') instance = instance.parent
    if (!instance?.props?.workflow) throw new Error('VtkMeshViewer workflow is unavailable')
    const workflow = instance.props.workflow
    invalidateCaseAssets(workflow.geometry.case_path)
    workflow.suppression.surface_film_revision = Date.now()
  })

  await expect(viewer).toHaveAttribute('data-surface-film-actors', '1', { timeout: 60_000 })
  await expect(page.getByTestId('mesh-display-layers').getByText(/94\.2% directional-face coverage/)).toBeVisible()
  await page.waitForTimeout(500)
  expect(runtimeErrors).toEqual([])
})

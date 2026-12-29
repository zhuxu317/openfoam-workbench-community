import { expect, test } from '@playwright/test'

const caseA = 'benchmark_mccaffrey_21p7kw'
const caseB = 'FM_rack_test_xu'

async function authenticate(page) {
  const username = process.env.PREPFOAM_DEMO_USERNAME
  const password = process.env.PREPFOAM_DEMO_PASSWORD
  if (username && password) {
    await page.setExtraHTTPHeaders({
      Authorization: `Basic ${Buffer.from(`${username}:${password}`).toString('base64')}`,
    })
  }
}

async function chooseCase(page, name) {
  const row = page.locator('tr').filter({ hasText: name }).first()
  await expect(row).toBeVisible()
  await row.getByRole('button', { name: 'Load', exact: true }).click()
}

async function openPicker(page) {
  await page.getByRole('button', { name: /load case/i }).first().click()
}

function vectorAttribute(locator, attribute) {
  return locator.getAttribute(attribute).then(value => String(value || '').split(',').map(Number))
}

function assertAxis(position, target, axis, sign) {
  const delta = position.map((value, index) => value - target[index])
  const dominant = Math.abs(delta[axis])
  expect(dominant).toBeGreaterThan(1e-4)
  expect(Math.sign(delta[axis])).toBe(sign)
  delta.forEach((value, index) => {
    if (index !== axis) expect(Math.abs(value)).toBeLessThan(dominant * 1e-4)
  })
}

test('case opens on Geometry while Mesh warms once in the background', async ({ page }) => {
  await authenticate(page)
  let meshWarmRequests = 0
  let meshWarmCompleted = false
  await page.route('**/api/results/mesh_preview_cache', async route => {
    meshWarmRequests += 1
    await new Promise(resolve => setTimeout(resolve, 800))
    await route.fulfill({ response: await route.fetch() })
    meshWarmCompleted = true
  })

  await page.goto('/')
  await openPicker(page)
  await chooseCase(page, caseA)
  await expect(page.getByText(new RegExp(`loaded · ${caseA}`))).toBeVisible({ timeout: 30_000 })

  const geometry = page.getByRole('button', { name: 'geometry', exact: true })
  const mesh = page.getByRole('button', { name: 'mesh', exact: true })
  await expect(geometry).toHaveAttribute('aria-pressed', 'true')
  await expect(mesh).toHaveAttribute('aria-pressed', 'false')
  await expect(page.getByText('Geometry › Parameters')).toBeVisible()
  await expect.poll(() => meshWarmRequests).toBe(1)
  await expect.poll(() => meshWarmCompleted, { timeout: 30_000 }).toBe(true)
  expect(meshWarmRequests).toBe(1)
  await expect(geometry).toHaveAttribute('aria-pressed', 'true')
  await page.screenshot({
    path: '../docs/evidence/case-view-isolation/case-load-geometry-first.png',
    fullPage: true,
  })
})

test('case switch clears old render state and rejects a delayed response', async ({ page }) => {
  await authenticate(page)
  let delayed = false
  await page.route('**/api/case/load', async route => {
    const body = route.request().postDataJSON()
    if (!delayed && String(body?.case_path || '').endsWith(`/${caseA}`)) {
      delayed = true
      await new Promise(resolve => setTimeout(resolve, 900))
    }
    await route.fulfill({ response: await route.fetch() })
  })

  await page.goto('/')
  await openPicker(page)
  await chooseCase(page, caseA)
  await expect(page.getByTestId('case-loading-state')).toBeVisible()
  await chooseCase(page, caseB)
  await expect(page.getByText(new RegExp(`loaded · ${caseB}`))).toBeVisible({ timeout: 30_000 })
  await page.waitForTimeout(1100)
  await expect(page.getByText(new RegExp(`loaded · ${caseA}`))).toHaveCount(0)

  await page.getByRole('button', { name: 'mesh', exact: true }).click()
  await expect(page.getByTestId('no-mesh-state')).toContainText('No mesh available for this case')
  await page.getByRole('button', { name: 'results', exact: true }).click()
  await expect(page.getByTestId('no-results-state')).toContainText('No results available for this case')

  await openPicker(page)
  await chooseCase(page, caseA)
  await expect(page.getByText(new RegExp(`loaded · ${caseA}`))).toBeVisible({ timeout: 30_000 })
  await page.getByRole('button', { name: 'mesh', exact: true }).click()
  await expect(page.locator('section[data-boundary-surface-actors]').last())
    .not.toHaveAttribute('data-boundary-surface-actors', '0', { timeout: 30_000 })
})

test('camera and orientation gizmo stay shared across Geometry, Mesh and Results', async ({ page }) => {
  await authenticate(page)
  const runtimeErrors = []
  page.on('pageerror', error => runtimeErrors.push(error.message))

  await page.goto('/')
  await openPicker(page)
  await chooseCase(page, caseA)
  await expect(page.getByText(new RegExp(`loaded · ${caseA}`))).toBeVisible({ timeout: 30_000 })
  const gizmo = page.getByTestId('orientation-gizmo')
  await expect(gizmo).toBeVisible({ timeout: 30_000 })

  await page.getByRole('button', { name: 'View from +X', exact: true }).last().click()
  await page.waitForTimeout(350)
  let position = await vectorAttribute(gizmo, 'data-camera-position')
  let target = await vectorAttribute(gizmo, 'data-camera-target')
  assertAxis(position, target, 0, 1)
  const geometryState = await gizmo.getAttribute('data-camera-position')

  await page.getByRole('button', { name: 'mesh', exact: true }).click()
  await expect(gizmo).toHaveAttribute('data-camera-position', geometryState)
  const meshViewer = page.locator('section[data-boundary-surface-actors]').last()
  await expect(meshViewer).toHaveAttribute('data-boundary-rendering', 'opaque-surface-with-edges')
  await expect(meshViewer).toHaveAttribute('data-boundary-surface-actors', '4')
  await expect(meshViewer).toHaveAttribute('data-boundary-edge-actors', '4')
  const actorCount = await meshViewer.getAttribute('data-total-mesh-actors')

  const layers = page.getByTestId('mesh-display-layers')
  await layers.getByText('Boundary face edges').click()
  await page.screenshot({
    path: '../docs/evidence/case-view-isolation/mesh-boundary-surfaces-only.png',
    fullPage: true,
  })
  await layers.getByText('Boundary face edges').click()

  await page.getByRole('button', { name: 'View from -Y', exact: true }).last().click()
  await page.waitForTimeout(350)
  position = await vectorAttribute(gizmo, 'data-camera-position')
  target = await vectorAttribute(gizmo, 'data-camera-target')
  assertAxis(position, target, 1, -1)

  await page.getByRole('button', { name: 'results', exact: true }).click()
  const source = page.getByTitle('Choose the active workspace case or an immutable Benchmark run')
  await source.selectOption('benchmark')
  await expect(page.getByText(/G5 · t=30 s/)).toBeVisible({ timeout: 30_000 })
  await page.getByRole('button', { name: 'View from +Z', exact: true }).last().click()
  await page.waitForTimeout(350)
  position = await vectorAttribute(gizmo, 'data-camera-position')
  target = await vectorAttribute(gizmo, 'data-camera-target')
  assertAxis(position, target, 2, 1)
  const resultsState = await gizmo.getAttribute('data-camera-position')

  const field = page.getByTitle('Result field')
  if (await field.locator('option[value="U"]').count()) {
    await field.selectOption('U')
    await page.waitForTimeout(500)
    await expect(gizmo).toHaveAttribute('data-camera-position', resultsState)
  }
  const time = page.getByTitle('Result time')
  if (await time.locator('option').count() > 1) {
    await time.selectOption({ index: 0 })
    await page.waitForTimeout(500)
    await expect(gizmo).toHaveAttribute('data-camera-position', resultsState)
  }

  await page.getByRole('button', { name: 'geometry', exact: true }).click()
  await expect(gizmo).toHaveAttribute('data-camera-position', resultsState)
  await page.getByRole('button', { name: 'mesh', exact: true }).click()
  await expect(meshViewer).toHaveAttribute('data-total-mesh-actors', actorCount)
  await page.getByRole('button', { name: 'geometry', exact: true }).click()
  await page.screenshot({
    path: '../docs/evidence/case-view-isolation/shared-camera-gizmo.png',
    fullPage: true,
  })
  expect(runtimeErrors).toEqual([])
})

test('localized initial-condition edits preserve the Geometry camera', async ({ page }) => {
  await authenticate(page)
  await page.goto('/')
  await openPicker(page)
  await chooseCase(page, caseA)
  await expect(page.getByText(new RegExp(`loaded · ${caseA}`))).toBeVisible({ timeout: 30_000 })

  const gizmo = page.getByTestId('orientation-gizmo')
  await expect(gizmo).toBeVisible({ timeout: 30_000 })
  const initialConditions = page.getByRole('button', { name: /Initial Conditions/ }).first()
  const localizedRegions = page.getByRole('button', { name: /Localized regions/ })
  await initialConditions.click()
  if (!await localizedRegions.isVisible()) await initialConditions.click()
  await localizedRegions.click()
  await expect(page.getByText('Initial Conditions › Localized regions')).toBeVisible()

  const boxLabel = page.getByText('Box (min → max)').first()
  if (!await boxLabel.count()) {
    await page.getByRole('button', { name: /Add generic region/ }).click()
  }
  await expect(boxLabel).toBeVisible()

  await page.getByRole('button', { name: 'View from +X', exact: true }).last().click()
  await page.waitForTimeout(350)
  const position = await gizmo.getAttribute('data-camera-position')
  const target = await gizmo.getAttribute('data-camera-target')

  const firstCoordinate = boxLabel.locator('..').locator('input[type="number"]').first()
  await firstCoordinate.focus()
  await firstCoordinate.press('ArrowUp')
  await expect(gizmo).toHaveAttribute('data-camera-position', position)
  await expect(gizmo).toHaveAttribute('data-camera-target', target)
})

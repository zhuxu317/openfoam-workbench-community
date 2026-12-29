import { expect, test } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const caseName = 'measurement_e2e_disposable'
const repositoryRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const sourceCase = path.join(repositoryRoot, 'data/cases/benchmark_mccaffrey_21p7kw')
const disposableCase = path.join(repositoryRoot, 'data/cases', caseName)

test.beforeAll(() => {
  fs.rmSync(disposableCase, { recursive: true, force: true })
  fs.cpSync(sourceCase, disposableCase, { recursive: true })
  for (const name of ['.viscfd_metadata.json', '.prepfoam_revisions.json', '.prepfoam_copilot.json']) {
    const target = path.join(disposableCase, name)
    if (!fs.existsSync(target)) continue
    const rewritten = fs.readFileSync(target, 'utf8')
      .replaceAll(sourceCase, disposableCase)
      .replaceAll('benchmark_mccaffrey_21p7kw', caseName)
    fs.writeFileSync(target, rewritten)
  }
})

test.afterAll(() => {
  fs.rmSync(disposableCase, { recursive: true, force: true })
})

async function loadBenchmark(page) {
  await page.getByRole('button', { name: /load case/i }).first().click()
  const row = page.locator('tr').filter({ hasText: caseName }).first()
  await expect(row).toBeVisible()
  await row.getByRole('button', { name: 'Load', exact: true }).click()
  await page.getByRole('button', { name: 'geometry', exact: true }).click()
  await expect(page.getByRole('button', { name: /Geometry selection mode/ }).first()).toBeVisible()
  await page.waitForTimeout(1200)
}

async function clearMeasurements(page) {
  const measure = page.getByRole('button', { name: /Geometry selection mode/ }).first()
  await measure.click()
  const clear = page.getByRole('button', { name: 'Clear all measurements' }).first()
  if (await clear.isEnabled()) await clear.click()
  else await measure.click()
}

test('Geometry measurement workflow is interactive, persistent, and non-destructive', async ({ page }) => {
  const runtimeErrors = []
  page.on('pageerror', error => runtimeErrors.push(error.message))
  page.on('console', message => {
    if (message.type() === 'error') runtimeErrors.push(message.text())
  })

  await page.goto('/')
  await loadBenchmark(page)
  await clearMeasurements(page)

  const canvas = page.locator('canvas:visible').last()
  const box = await canvas.boundingBox()
  expect(box).not.toBeNull()
  const candidateFractions = [
    [0.50, 0.685], [0.49, 0.685], [0.51, 0.685],
    [0.50, 0.50], [0.50, 0.62], [0.42, 0.62], [0.58, 0.62],
    [0.42, 0.50], [0.58, 0.50], [0.50, 0.72],
  ]

  const measure = page.getByRole('button', { name: /Geometry selection mode/ }).first()
  await measure.click()
  await page.getByRole('button', { name: 'Point-to-point distance' }).click()
  let first = null
  for (const [xFraction, yFraction] of candidateFractions) {
    const candidate = { x: box.x + box.width * xFraction, y: box.y + box.height * yFraction }
    await page.mouse.click(candidate.x, candidate.y)
    if (await page.getByText('First point set. Select the second point.').count()) {
      first = candidate
      break
    }
  }
  expect(first).not.toBeNull()
  await expect(page.getByText('First point set. Select the second point.')).toBeVisible()
  const second = { x: first.x + Math.max(8, box.width * 0.02), y: first.y }
  await page.mouse.click(second.x, second.y)
  await expect(page.getByText(/Distance [\d.]+ m/).first()).toBeVisible()
  await page.screenshot({ path: '../docs/evidence/measurement/02-distance-measurement.png', fullPage: true })

  await page.getByRole('button', { name: 'mm', exact: true }).click()
  await expect(page.getByText(/Distance [\d.]+ mm/).first()).toBeVisible()
  await page.screenshot({ path: '../docs/evidence/measurement/03-mm-and-management.png', fullPage: true })

  await page.keyboard.press('Escape')
  await measure.click()
  await page.getByRole('button', { name: 'Polyline length' }).click()
  await page.mouse.click(first.x, first.y)
  await page.mouse.dblclick(second.x, second.y, { delay: 80 })
  await expect(page.getByText(/Polyline [\d.]+ mm/).first()).toBeVisible()
  await page.keyboard.press('Escape')

  await measure.click()
  await page.getByRole('button', { name: 'Face / patch area' }).click()
  await page.mouse.click(first.x, first.y)
  await expect(page.getByText(/OpenSCAD module area/).first()).toBeVisible()
  await page.screenshot({ path: '../docs/evidence/measurement/04-area-measurement.png', fullPage: true })
  await measure.click()
  await page.getByRole('button', { name: 'Body volume + surface' }).click()
  await page.mouse.click(first.x, first.y)
  await expect(page.getByText(/Fuel_NaturalGas_BurnerInlet ·/).first()).toBeVisible()
  await page.screenshot({ path: '../docs/evidence/measurement/05-area-volume-measurements.png', fullPage: true })

  await page.waitForTimeout(1400)
  await loadBenchmark(page)
  await expect(page.getByText(/Distance [\d.]+ mm/).first()).toBeVisible()

  const distanceRow = page.locator('div.rounded.border').filter({ hasText: /Distance [\d.]+ mm/ }).first()
  await distanceRow.getByTitle('Hide').click()
  await expect(distanceRow.getByTitle('Show')).toBeVisible()
  await distanceRow.getByTitle('Show').click()
  await distanceRow.getByTitle('Pin').click()
  await expect(distanceRow.getByTitle('Unpin')).toBeVisible()
  await distanceRow.getByTitle('Copy value').click()

  const reloadedCanvas = page.locator('canvas:visible').last()
  const reloadedBox = await reloadedCanvas.boundingBox()
  const countBeforePan = await page.getByText(/Distance [\d.]+ mm/).count()
  await page.mouse.move(reloadedBox.x + reloadedBox.width * 0.65, reloadedBox.y + reloadedBox.height * 0.55)
  await page.mouse.down({ button: 'middle' })
  await page.mouse.move(reloadedBox.x + reloadedBox.width * 0.69, reloadedBox.y + reloadedBox.height * 0.58, { steps: 6 })
  await page.mouse.up({ button: 'middle' })
  expect(await page.getByText(/Distance [\d.]+ mm/).count()).toBe(countBeforePan)

  const bodyRow = page.locator('div.rounded.border').filter({ hasText: /Fuel_NaturalGas_BurnerInlet ·/ }).last()
  await bodyRow.click()
  await page.keyboard.press('Delete')
  await expect(page.getByText(/Fuel_NaturalGas_BurnerInlet ·/)).toHaveCount(0)

  await clearMeasurements(page)
  await page.waitForTimeout(1200)
  expect(runtimeErrors).toEqual([])
})

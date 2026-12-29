import { expect, test } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const repositoryRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const sourceName = 'benchmark_mccaffrey_21p7kw'
const caseName = 'ignitor_overlay_e2e_disposable'
const sourceCase = path.join(repositoryRoot, 'data/cases', sourceName)
const disposableCase = path.join(repositoryRoot, 'data/cases', caseName)

function prepareCase() {
  fs.rmSync(disposableCase, { recursive: true, force: true })
  fs.cpSync(sourceCase, disposableCase, { recursive: true })
  const sidecar = path.join(disposableCase, '.viscfd_metadata.json')
  const text = fs.readFileSync(sidecar, 'utf8')
    .replaceAll(sourceCase, disposableCase)
    .replaceAll(sourceName, caseName)
  const metadata = JSON.parse(text)
  metadata.case_name = caseName
  metadata.workflow.caseName = caseName
  metadata.workflow.sources = [{
    name: 'visual_pilot',
    enabled: true,
    source_mode: 'fuel',
    delivery_mode: 'surface_patch',
    patch_name: 'VisualPilot_Inlet',
    patch_creation: {
      parent_patch: 'Floor',
      center: [0, 0, 0],
      normal: [0, 0, 1],
      radius: 0.15,
      half_thickness: 0.01,
    },
    position: [0, 0, 0],
    radius: 0.15,
    start_time: 0,
    duration: 30,
    target_hrr: 21700,
    fuel_species: 'CH4',
    heat_of_combustion: 50000000,
    inlet_temperature: 293.15,
    time_series: [],
    pilot_power: 0,
  }]
  fs.writeFileSync(sidecar, `${JSON.stringify(metadata, null, 2)}\n`)
}

async function authenticate(page) {
  const username = process.env.PREPFOAM_DEMO_USERNAME
  const password = process.env.PREPFOAM_DEMO_PASSWORD
  if (username && password) {
    await page.setExtraHTTPHeaders({
      Authorization: `Basic ${Buffer.from(`${username}:${password}`).toString('base64')}`,
    })
  }
}

async function rosePixelCount(page) {
  return page.locator('canvas:visible').last().evaluate((canvas) => {
    const gl = canvas.getContext('webgl2') || canvas.getContext('webgl')
    const pixels = new Uint8Array(canvas.width * canvas.height * 4)
    gl.readPixels(0, 0, canvas.width, canvas.height, gl.RGBA, gl.UNSIGNED_BYTE, pixels)
    let count = 0
    for (let index = 0; index < pixels.length; index += 16) {
      const red = pixels[index]
      const green = pixels[index + 1]
      const blue = pixels[index + 2]
      if (red > 125 && red > green * 1.45 && red > blue * 1.18) count += 1
    }
    return count
  })
}

test.beforeAll(prepareCase)
test.afterAll(() => fs.rmSync(disposableCase, { recursive: true, force: true }))

test('ignitor face and direction arrow render on desktop and mobile geometry views', async ({ page }, testInfo) => {
  await authenticate(page)
  await page.goto('/')
  await page.getByRole('button', { name: /load case/i }).first().click()
  const row = page.locator('tr').filter({ hasText: caseName }).first()
  await expect(row).toBeVisible()
  await row.getByRole('button', { name: 'Load', exact: true }).click()
  await expect(page.getByTestId('geometry-ignitors-node')).toBeVisible({ timeout: 30_000 })
  await page.getByTestId('geometry-ignitors-node').click()
  await expect(page.getByText('Geometry › Ignitors')).toBeVisible()
  await expect(page.getByText('visual_pilot', { exact: true })).toBeVisible()
  await expect(page.locator('canvas:visible').last()).toBeVisible({ timeout: 30_000 })
  await page.waitForTimeout(1200)
  expect(await rosePixelCount(page)).toBeGreaterThan(20)
  await page.screenshot({ path: testInfo.outputPath('ignitor-overlay-desktop.png'), fullPage: true })

  await page.setViewportSize({ width: 430, height: 844 })
  await page.waitForTimeout(800)
  await expect(page.locator('canvas:visible').last()).toBeVisible()
  expect(await rosePixelCount(page)).toBeGreaterThan(5)
  await page.screenshot({ path: testInfo.outputPath('ignitor-overlay-mobile.png'), fullPage: true })
})

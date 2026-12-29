import { test, expect } from '@playwright/test'
import fs from 'node:fs'

test.skip(process.env.PREPFOAM_LIVE_MANUAL_NATIVE !== '1', 'Creates an isolated Case on the configured development server.')

test('manual v2206 box setup creates, saves, prepares and exports native inputs', async ({ page }) => {
  test.setTimeout(180_000)
  const name = process.env.PREPFOAM_LIVE_MANUAL_CASE || `manual_pimple_linux_${Date.now().toString(36)}`
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto('/')
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  if (process.env.PREPFOAM_LIVE_MANUAL_CASE) {
    await page.getByRole('row').filter({ has: page.getByText(name, { exact: true }) })
      .getByRole('button', { name: 'Load', exact: true }).click()
    await page.locator('.edit-menu summary').click()
    await page.locator('.edit-menu').getByRole('button', { name: 'Advanced settings', exact: true }).click()
  } else {
    await page.getByLabel('New Case').fill(name)
    await page.getByRole('button', { name: 'Create blank Case' }).click()
  }
  const dialog = page.getByRole('dialog', { name: 'Engineering configuration' })
  await expect(dialog).toBeVisible()
  const alreadySaved = (await dialog.getByLabel('Solver profile').inputValue()) === 'pimpleFoam-v2206'
  if (!alreadySaved) {
    await dialog.getByLabel('Solver profile').selectOption('pimpleFoam-v2206')
    await expect(dialog.getByTestId('native-box-form')).toBeVisible()
    await dialog.getByRole('button', { name: 'Preview changes' }).click()
    await expect(dialog.getByRole('button', { name: 'Save configuration' })).toBeEnabled()
    await dialog.getByRole('button', { name: 'Save configuration' }).click()
    await page.waitForTimeout(500)
    if (!(await dialog.isVisible())) {
      await page.locator('.edit-menu summary').click()
      await page.locator('.edit-menu').getByRole('button', { name: 'Advanced settings', exact: true }).click()
    }
  }
  if (!(await dialog.getByTestId('preparation-status').innerText()).includes('Native inputs generated')) {
    await expect(dialog.getByTestId('preparation-status')).toContainText('Configuration only')
    await dialog.getByTestId('native-preparation').locator('summary').click()
    await dialog.getByRole('button', { name: 'Assess saved inputs' }).click()
    await expect(dialog.getByText('Ready for file preview')).toBeVisible()
    await dialog.getByRole('button', { name: 'Preview native files' }).click()
    await expect(dialog.getByRole('button', { name: 'Apply native files' })).toBeEnabled({ timeout: 30_000 })
    await dialog.getByRole('button', { name: 'Apply native files' }).click()
    await expect(dialog.getByTestId('preparation-status')).toContainText('Native inputs generated', { timeout: 30_000 })
  }

  const list = await page.request.get('/api/codex-bridge/cases', { headers: { 'X-Workbench-UI': '1' } })
  expect(list.ok()).toBe(true)
  const record = (await list.json()).cases.find(row => row.name === name)
  expect(record?.case_id).toBeTruthy()
  const state = await page.request.get(`/api/codex-bridge/cases/${record.case_id}`, { headers: { 'X-Workbench-UI': '1' } })
  expect(state.ok()).toBe(true)
  const saved = await state.json()
  expect(saved.configuration.stage).toBe('native_generated')
  const archive = await page.request.get(`/api/codex-bridge/cases/${record.case_id}/native-export`, {
    headers: { 'X-Workbench-UI': '1' }, params: { expected_revision: saved.revision },
  })
  expect(archive.ok()).toBe(true)
  expect((await archive.body()).subarray(0, 2).toString()).toBe('PK')
  const preparationDetails = dialog.getByTestId('native-preparation')
  if (!(await preparationDetails.evaluate(element => element.open))) await preparationDetails.locator('summary').click()
  const downloadPromise = page.waitForEvent('download')
  await dialog.getByRole('button', { name: 'Export native 0/constant/system' }).click()
  const download = await downloadPromise
  expect(download.suggestedFilename()).toBe(`${name}-native.zip`)
  expect((await fs.promises.readFile(await download.path())).subarray(0, 2).toString()).toBe('PK')
  await page.screenshot({ path: `/tmp/${name}.png` })
  expect(errors).toEqual([])
  console.log(`MANUAL_CASE ${name} ${record.case_id} ${saved.revision} ${record.path}`)
})

test('saved manual boundary role and small mesh are visible in the real browser', async ({ page }) => {
  test.skip(!process.env.PREPFOAM_LIVE_MANUAL_CASE, 'Requires an isolated meshed manual Case.')
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto('/')
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  await page.getByRole('row').filter({ has: page.getByText(process.env.PREPFOAM_LIVE_MANUAL_CASE, { exact: true }) })
    .getByRole('button', { name: 'Load', exact: true }).click()
  await page.getByText('boundary_xmin', { exact: true }).first().click()
  await expect(page.getByTestId('native-patch-fields')).toContainText('inlet')
  await page.getByRole('button', { name: 'mesh', exact: true }).click()
  const mesh = page.locator('[data-mesh-ready="true"]')
  await expect(mesh).toBeVisible({ timeout: 30_000 })
  expect(Number(await mesh.getAttribute('data-boundary-surface-actors'))).toBeGreaterThan(0)
  const screenshot = await mesh.locator('canvas').screenshot()
  const coloredPixels = await page.evaluate(async base64 => {
    const image = new Image()
    image.src = `data:image/png;base64,${base64}`
    await image.decode()
    const canvas = document.createElement('canvas')
    canvas.width = canvas.height = 100
    const context = canvas.getContext('2d')
    context.drawImage(image, 0, 0, 100, 100)
    const pixels = context.getImageData(0, 0, 100, 100).data
    let count = 0
    for (let index = 0; index < pixels.length; index += 4)
      if (pixels[index] < 230 || pixels[index + 1] < 230 || pixels[index + 2] < 230) count++
    return count
  }, screenshot.toString('base64'))
  expect(coloredPixels).toBeGreaterThan(500)
  expect(errors).toEqual([])
})

test('missing inlet U finding opens the precise native input', async ({ page }) => {
  test.skip(!process.env.PREPFOAM_LIVE_MISSING_U_CASE, 'Requires a dedicated damaged QA Case.')
  await page.goto('/')
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  await page.getByRole('row').filter({ has: page.getByText(process.env.PREPFOAM_LIVE_MISSING_U_CASE, { exact: true }) })
    .getByRole('button', { name: 'Load', exact: true }).click()
  await page.getByRole('button', { name: /Check/ }).click()
  await expect(page.getByText('Field U has no boundary entry for patch boundary_xmin.').first()).toBeVisible({ timeout: 30_000 })
  await page.getByRole('button', { name: 'Open input file' }).first().click()
  await expect(page.getByText('Boundary input > boundary_xmin')).toBeVisible()
  const source = page.locator('section').filter({ has: page.getByText('Boundary input > boundary_xmin') })
  await expect(source.locator('textarea')).toHaveValue(/boundaryField/)
})

test('manual Save and update files keeps native inputs aligned with saved form', async ({ page }) => {
  test.skip(!process.env.PREPFOAM_LIVE_MANUAL_CASE, 'Requires the isolated live Case named by PREPFOAM_LIVE_MANUAL_CASE.')
  test.setTimeout(180_000)
  const name = process.env.PREPFOAM_LIVE_MANUAL_CASE
  await page.goto('/')
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  await page.getByRole('row').filter({ has: page.getByText(name, { exact: true }) })
    .getByRole('button', { name: 'Load', exact: true }).click()
  await page.locator('.edit-menu summary').click()
  await page.locator('.edit-menu').getByRole('button', { name: 'Advanced settings', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Engineering configuration' })
  await expect(dialog).toBeVisible()
  await dialog.getByLabel('Inlet Ux').fill('0.035')
  await dialog.getByRole('button', { name: 'Save and update files' }).click()
  await expect(dialog.getByRole('button', { name: 'Save and update files' })).toBeEnabled({ timeout: 90_000 })
  await expect(dialog.getByTestId('preparation-status')).toContainText('Native inputs generated', { timeout: 90_000 })
  await expect(dialog.getByText(/Saved configuration and updated|Saved settings and updated/)).toBeVisible()
  const cases = await (await page.request.get('/api/codex-bridge/cases', { headers: { 'X-Workbench-UI': '1' } })).json()
  const record = cases.cases.find(row => row.name === name)
  const getState = async () => (await (await page.request.get(`/api/codex-bridge/cases/${record.case_id}`, {
    headers: { 'X-Workbench-UI': '1' },
  })).json())
  let saved = await getState()
  expect(saved.configuration.stage).toBe('native_generated')
  expect(saved.configuration.configuration.boundaries.find(row => row.target === 'xmin').parameters.velocity.value[0]).toBe(0.035)
  const nativeInput = await page.request.get(`/api/codex-bridge/cases/${record.case_id}/input`, {
    headers: { 'X-Workbench-UI': '1' }, params: { name: '0/U' },
  })
  expect((await nativeInput.json()).content).toContain('0.035')
  await dialog.getByLabel('Inlet Ux').fill('0.036')
  await dialog.getByRole('button', { name: 'Close engineering draft' }).click()
  await expect(page.getByText('Unsaved changes', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByText('Saved', { exact: true })).toBeVisible({ timeout: 90_000 })
  saved = await getState()
  expect(saved.configuration.stage).toBe('native_generated')
  expect(saved.configuration.configuration.boundaries.find(row => row.target === 'xmin').parameters.velocity.value[0]).toBe(0.036)
})

test('first manual save updates native files without an OpenSCAD detour', async ({ page }) => {
  test.setTimeout(180_000)
  const name = `manual_pimple_first_${Date.now().toString(36)}`
  await page.goto('/')
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  await page.getByLabel('New Case').fill(name)
  await page.getByRole('button', { name: 'Create blank Case' }).click()
  const dialog = page.getByRole('dialog', { name: 'Engineering configuration' })
  await expect(dialog).toBeVisible()
  await dialog.getByLabel('Solver profile').selectOption('pimpleFoam-v2206')
  await dialog.getByLabel('Inlet Ux').fill('0.025')
  await dialog.getByRole('button', { name: 'Save and update files' }).click()
  await expect(dialog.getByText(/Saved configuration and updated \d+ native files/)).toBeVisible({ timeout: 90_000 })
  const list = await (await page.request.get('/api/codex-bridge/cases', { headers: { 'X-Workbench-UI': '1' } })).json()
  const record = list.cases.find(row => row.name === name)
  expect(record?.case_id).toBeTruthy()
  const state = await (await page.request.get(`/api/codex-bridge/cases/${record.case_id}`, {
    headers: { 'X-Workbench-UI': '1' },
  })).json()
  expect(state.configuration.stage).toBe('native_generated')
  expect(state.configuration.configuration.boundaries.find(row => row.target === 'xmin').parameters.velocity.value[0]).toBe(0.025)
  expect(fs.existsSync(`${record.path}/system/controlDict`)).toBe(true)
  expect(fs.existsSync(`${record.path}/0/U`)).toBe(true)
  expect(fs.existsSync(`${record.path}/freeform.scad`)).toBe(false)
  console.log(`FIRST_MANUAL_CASE ${name} ${record.case_id} ${state.revision} ${record.path}`)
})

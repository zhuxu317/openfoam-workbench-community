import { test, expect } from '@playwright/test'

const caseName = process.env.PREPFOAM_LIVE_CHANNEL_CASE
const createName = process.env.PREPFOAM_LIVE_CHANNEL_CREATE_NAME
const galleryCopyName = process.env.PREPFOAM_LIVE_GALLERY_COPY_NAME
const coverCopyName = process.env.PREPFOAM_LIVE_GALLERY_COVER_COPY_NAME
test.skip(!caseName, 'Requires an isolated prepared laminar channel teaching Case.')

test('tutorial chooser creates or reopens an independent parabolic draft through the UI', async ({ page }) => {
  test.skip(!createName, 'Set a unique test Case name for opt-in creation.')
  await page.goto('/')
  const listing = page.waitForResponse(response => response.url().includes('/api/case/list'))
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  await listing
  const existing = page.getByRole('row').filter({ has: page.getByText(createName, { exact: true }) })
  if (await existing.count()) {
    await existing.getByRole('button', { name: 'Open', exact: true }).click()
  } else {
    // WB-IMPORT-LOAD-20261003 removed the Laminar channel tutorial row from Load case and
    // added no replacement route, so opt-in creation through the UI is no longer available.
    // The backend preset and tests/test_channel_teaching.py are unaffected.
    test.skip(true, 'Laminar channel tutorial creation was removed from the Load case UI.')
  }
  await expect(page.getByRole('button', { name: 'Case identity' })).toContainText(createName)
  const dialog = page.getByRole('dialog', { name: 'Engineering configuration' })
  if (!await dialog.isVisible()) {
    await page.locator('.edit-menu summary').click()
    await page.locator('.edit-menu').getByRole('button', { name: 'Advanced settings', exact: true }).click()
  }
  await expect(dialog.getByTestId('inlet-function-editor')).toBeVisible()
  await expect(dialog.getByTestId('inlet-physical-preview')).toContainText('parabolic profile')
})

test('registered Example Case opens an independent copy, leaving the source revision intact', async ({ page }) => {
  test.skip(!galleryCopyName, 'Set a unique opt-in Example Case copy name.')
  const title = 'Function inlet · time-ramped parabolic channel'
  const { user_entries: entries } = await (await page.request.get('/api/case/gallery')).json()
  const source = entries.find(entry => entry.name === title)
  expect(source).toBeTruthy()
  const bindingUrl = `/api/codex-bridge/binding?case_path=${encodeURIComponent(source.case_path)}`
  const before = await (await page.request.get(bindingUrl, { headers: { 'X-Workbench-UI': '1' } })).json()
  await page.goto('/')
  await page.getByRole('button', { name: title, exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Create Example Case copy' })
  await expect(dialog).toContainText('pimpleFoam')
  await expect(dialog).toContainText('0.04 s')
  await expect(dialog).toContainText('without inherited runtime validation')
  await dialog.getByTestId('example-case-copy-name').fill(galleryCopyName)
  await page.screenshot({ path: '/tmp/ofw-example-case-copy-20260930.png', fullPage: true })
  await dialog.getByTestId('example-case-copy-submit').click()
  await expect(page.getByRole('button', { name: 'Case identity' })).toContainText(galleryCopyName, { timeout: 30_000 })
  const after = await (await page.request.get(bindingUrl, { headers: { 'X-Workbench-UI': '1' } })).json()
  expect(after.revision).toBe(before.revision)
  const copiedPath = source.case_path.replace(/[^/]+$/, galleryCopyName)
  const copied = await (await page.request.get(`/api/codex-bridge/binding?case_path=${encodeURIComponent(copiedPath)}`,
    { headers: { 'X-Workbench-UI': '1' } })).json()
  expect(copied.case_id).not.toBe(before.case_id)
  expect(copied.has_results).toBeFalsy()
})

test('registered FM and inlet covers survive reload and FM opens an independent copy', async ({ page }) => {
  test.setTimeout(90_000)
  test.skip(!coverCopyName, 'Set a unique opt-in FM cover copy name.')
  const titles = ['FM Fire · Ren2017 rack fire (2×6×3)', 'Function inlet · time-ramped parabolic channel']
  const { user_entries: entries } = await (await page.request.get('/api/case/gallery')).json()
  const sources = titles.map(title => entries.find(entry => entry.name === title))
  expect(sources.every(Boolean)).toBeTruthy()
  const bindingUrl = `/api/codex-bridge/binding?case_path=${encodeURIComponent(sources[0].case_path)}`
  const sourceBefore = await (await page.request.get(bindingUrl, { headers: { 'X-Workbench-UI': '1' } })).json()
  await page.goto('/')
  for (const title of titles) {
    const card = page.getByTestId('example-case-card').filter({ has: page.getByRole('button', { name: title, exact: true }) })
    const image = card.getByRole('img', { name: title })
    await expect(image).toBeVisible()
    await expect.poll(() => image.evaluate(element => element.complete && element.naturalWidth > 0)).toBe(true)
  }
  await page.getByRole('button', { name: titles[0], exact: true }).scrollIntoViewIfNeeded()
  await page.screenshot({ path: '/tmp/ofw-example-covers-20260930.png', fullPage: true })
  await page.reload()
  for (const title of titles) {
    const image = page.getByTestId('example-case-card').filter({ has: page.getByRole('button', { name: title, exact: true }) })
      .getByRole('img', { name: title })
    await expect.poll(() => image.evaluate(element => element.complete && element.naturalWidth > 0)).toBe(true)
  }
  await page.getByRole('button', { name: titles[0], exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Create Example Case copy' })
  await expect(dialog).toContainText('not full fire or suppression validation')
  await dialog.getByTestId('example-case-copy-name').fill(coverCopyName)
  await page.screenshot({ path: '/tmp/ofw-fm-cover-copy-20260930.png', fullPage: true })
  await dialog.getByTestId('example-case-copy-submit').click()
  await expect(page.getByRole('button', { name: 'Case identity' })).toContainText(coverCopyName, { timeout: 30_000 })
  const sourceAfter = await (await page.request.get(bindingUrl, { headers: { 'X-Workbench-UI': '1' } })).json()
  expect(sourceAfter.revision).toBe(sourceBefore.revision)
  const copyPath = sources[0].case_path.replace(/[^/]+$/, coverCopyName)
  const copy = await (await page.request.get(`/api/codex-bridge/binding?case_path=${encodeURIComponent(copyPath)}`,
    { headers: { 'X-Workbench-UI': '1' } })).json()
  expect(copy.case_id).not.toBe(sourceBefore.case_id)
  expect(copy.has_results).toBeFalsy()
})

test('teaching inlet summary, curves, time scrub and exact patch selection survive reload', async ({ page }) => {
  test.setTimeout(90_000)
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto('/')
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  await page.getByRole('row').filter({ has: page.getByText(caseName, { exact: true }) })
    .getByRole('button', { name: 'Load', exact: true }).click()
  await page.locator('.edit-menu summary').click()
  await page.locator('.edit-menu').getByRole('button', { name: 'Advanced settings', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Engineering configuration' })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByTestId('inlet-function-editor')).toBeVisible()
  const preview = dialog.getByTestId('inlet-physical-preview')
  await expect(preview).toContainText('Boundary definition preview')
  await expect(preview).toContainText('Y origin 0 m')
  await expect(preview.getByRole('img', { name: 'Inlet mean speed versus time' })).toBeVisible()
  await preview.getByRole('slider', { name: 'Time' }).fill('0.015')
  await expect(preview).toContainText('0.0100 m/s')
  await page.screenshot({ path: '/tmp/ofw-channel-teaching-preview-20260930.png', fullPage: true })
  await preview.getByRole('button', { name: 'boundary_xmin' }).click()
  await expect(dialog).not.toBeVisible()
  await expect(page.getByRole('button', { name: 'mesh', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByTestId('mesh-patch-name').filter({ hasText: 'boundary_xmin' })).toHaveClass(/bg-orange-500/, { timeout: 30_000 })
  await page.screenshot({ path: '/tmp/ofw-channel-teaching-mesh-highlight-20260930.png', fullPage: true })
  await page.reload()
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  await page.getByRole('row').filter({ has: page.getByText(caseName, { exact: true }) })
    .getByRole('button', { name: 'Load', exact: true }).click()
  await page.locator('.edit-menu summary').click()
  await page.locator('.edit-menu').getByRole('button', { name: 'Advanced settings', exact: true }).click()
  await page.getByTestId('inlet-physical-preview').getByRole('slider', { name: 'Time' }).fill('0.03')
  await expect(page.getByTestId('inlet-physical-preview')).toContainText('0.0200 m/s')
  expect(errors).toEqual([])
})

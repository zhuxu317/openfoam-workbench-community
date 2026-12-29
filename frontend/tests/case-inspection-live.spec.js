import { test, expect } from '@playwright/test'

const caseName = process.env.PREPFOAM_NATIVE_CASE
test.skip(!caseName, 'Set PREPFOAM_NATIVE_CASE for read-only inspection UI evidence.')

test('saved Case inspection stays readable and traceable across desktop and narrow layouts', async ({ page }) => {
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto('/')
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  const row = page.getByRole('row').filter({ has: page.getByText(caseName, { exact: true }) })
  await expect(row).toBeVisible({ timeout: 30000 })
  await row.getByRole('button', { name: 'Load', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Case identity' })).toContainText(caseName, { timeout: 60000 })
  await expect(page.locator('[data-testid="geometry-sprinklers-node"]')).toContainText('15', { timeout: 60000 })
  await expect(page.locator('.workbench-header')).not.toContainText('configuration_draft')
  await page.getByRole('button', { name: 'Check', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Case inspection' })
  await expect(dialog.getByRole('heading', { name: /No blocking findings|Saved Case needs review|Saved Case has blocking findings/ })).toBeVisible({ timeout: 60000 })
  await expect(dialog).toContainText('Full simulation not yet validated')
  await expect(dialog).toContainText('Short startup test recorded')
  await expect(dialog.getByText('Other observations', { exact: false })).toBeVisible()
  await page.screenshot({ path: '/tmp/ofw-inspection-first-screen.png' })
  await dialog.getByText('Other observations', { exact: false }).click()
  await expect(dialog.getByText('This check cannot confirm sprinkler activation or coupling from files alone.')).toBeVisible()
  await dialog.getByText('Technical details and evidence scope').click()
  await expect(dialog.getByText('configuration_draft', { exact: true })).toBeVisible()
  await page.setViewportSize({ width: 390, height: 700 })
  await dialog.locator('.inspection-content').evaluate(element => { element.scrollTop = element.scrollHeight })
  await expect(dialog.getByRole('button', { name: 'Close inspection' })).toBeVisible()
  await expect(dialog.getByRole('button', { name: 'Review engineering draft' })).toBeVisible()
  const widths = await page.evaluate(() => ({ viewport: innerWidth, document: document.documentElement.scrollWidth,
    dialog: document.querySelector('.inspection')?.scrollWidth, dialogBox: document.querySelector('.inspection')?.clientWidth,
    header: document.querySelector('.workbench-header')?.scrollWidth, headerBox: document.querySelector('.workbench-header')?.clientWidth }))
  expect(widths.dialog).toBeLessThanOrEqual(widths.dialogBox + 1)
  expect(widths.header).toBeLessThanOrEqual(widths.headerBox + 1)
  await page.screenshot({ path: '/tmp/ofw-inspection-narrow-details.png' })
  await dialog.getByRole('button', { name: 'Review engineering draft' }).click()
  await expect(page.getByRole('dialog', { name: 'Engineering configuration' })).toBeVisible()
  expect(errors).toEqual([])
})

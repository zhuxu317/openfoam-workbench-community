import { test, expect } from '@playwright/test'

const caseName = process.env.PREPFOAM_HEADER_CASE
test.skip(!caseName, 'Set PREPFOAM_HEADER_CASE to an existing read-only layout test Case.')

test('Check Case aligns with toolbar actions at compact widths', async ({ page }) => {
  await page.setViewportSize({ width: 988, height: 720 })
  await page.goto('/')
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  const row = page.getByRole('row').filter({ has: page.getByText(caseName, { exact: true }) })
  await expect(row).toBeVisible({ timeout: 30000 })
  await row.getByRole('button', { name: 'Load', exact: true }).click()

  const check = page.getByRole('button', { name: 'Check', exact: true })
  const action = page.getByRole('button', { name: 'Load Case', exact: true })
  await expect(check).toBeEnabled({ timeout: 30000 })
  for (const width of [988, 700]) {
    await page.setViewportSize({ width, height: 720 })
    const checkBox = await check.boundingBox()
    const actionBox = await action.boundingBox()
    expect(Math.abs(checkBox.height - actionBox.height)).toBeLessThanOrEqual(1)
    expect(Math.abs(checkBox.y + checkBox.height / 2 - actionBox.y - actionBox.height / 2)).toBeLessThanOrEqual(1)
    expect(await page.locator('.workbench-header').evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
  }

  await page.locator('.case-name span').evaluate(el => { el.textContent = 'A_very_long_case_name_'.repeat(12) })
  expect(await page.locator('.workbench-header').evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
  await expect(check).toBeVisible()
  await page.screenshot({ path: '/tmp/ofw-header-check-alignment-20260926.png' })
})

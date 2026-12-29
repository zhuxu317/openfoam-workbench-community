import { test, expect } from '@playwright/test'

const caseName = process.env.PREPFOAM_NATIVE_CASE
test.skip(!caseName, 'Set PREPFOAM_NATIVE_CASE to a Case with saved engineering markers.')

test('marker styles are local, independent, and survive reload without writing Case inputs', async ({ page }) => {
  const errors = []
  const writes = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto('/')
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  const row = page.getByRole('row').filter({ has: page.getByText(caseName, { exact: true }) })
  await row.getByRole('button', { name: 'Load', exact: true }).click()
  const sprinklers = page.locator('[data-testid="engineering-marker-row-sprinklers"]')
  const ignition = page.locator('[data-testid="engineering-marker-row-ignitors"]')
  await expect(sprinklers).toContainText('15/15 located', { timeout: 60000 })
  await expect(ignition).toContainText('4/4 located')
  await expect(page.locator('.workbench-header')).not.toContainText('Unsaved changes')
  page.on('request', request => {
    if (/\/api\/(case|geometry|solver|openscad)\//.test(request.url())
      && !/\/api\/case\/(load|copilot_history)(?:[/?]|$)/.test(request.url())
      && !['GET', 'HEAD'].includes(request.method())) writes.push(request.url())
  })

  await sprinklers.click({ button: 'right' })
  const menu = page.locator('[data-testid="engineering-marker-style-menu"]')
  await expect(menu).toBeVisible()
  await menu.locator('[data-testid="engineering-marker-color"]').fill('#24b47e')
  await menu.locator('[data-testid="engineering-marker-size"]').evaluate(input => {
    input.value = '1.8'
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
  await expect(menu).toContainText('1.8×')
  await expect(sprinklers.locator('span[style]')).toHaveCSS('background-color', 'rgb(36, 180, 126)')
  await page.screenshot({ path: '/tmp/ofw-engineering-marker-style.png' })

  await ignition.getByRole('button', { name: 'Style Ignition markers' }).click()
  await expect(menu.locator('[data-testid="engineering-marker-color"]')).toHaveValue('#e11d48')
  await menu.locator('[data-testid="engineering-marker-color"]').fill('#f59e0b')
  await sprinklers.click({ button: 'right' })
  await menu.getByRole('button', { name: 'Restore default style' }).click()
  await expect(menu.locator('[data-testid="engineering-marker-color"]')).toHaveValue('#0284c7')
  await expect(menu).toContainText('1.0×')
  await page.keyboard.press('Escape')
  await expect(menu).toBeHidden()

  await page.reload()
  await page.getByRole('button', { name: 'Load Case', exact: true }).click()
  const reloaded = page.getByRole('row').filter({ has: page.getByText(caseName, { exact: true }) })
  await reloaded.getByRole('button', { name: 'Load', exact: true }).click()
  await expect(page.locator('[data-testid="engineering-marker-row-sprinklers"]')).toContainText('15/15 located', { timeout: 60000 })
  await page.locator('[data-testid="engineering-marker-row-ignitors"]').click({ button: 'right' })
  await expect(menu.locator('[data-testid="engineering-marker-color"]')).toHaveValue('#f59e0b')
  await page.setViewportSize({ width: 430, height: 640 })
  await page.locator('[data-testid="engineering-marker-row-ignitors"]').click({ button: 'right' })
  const menuFits = await menu.evaluate(element => {
    const rect = element.getBoundingClientRect()
    return rect.left >= 0 && rect.top >= 0 && rect.right <= window.innerWidth && rect.bottom <= window.innerHeight
  })
  expect(menuFits).toBe(true)
  await page.getByRole('button', { name: 'Case identity' }).click()
  await expect(menu).toBeHidden()
  await expect(page.locator('.workbench-header')).not.toContainText('Unsaved changes')
  expect(writes).toEqual([])
  expect(errors).toEqual([])
})

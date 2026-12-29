import { expect, test } from '@playwright/test'


async function authenticate(page) {
  const username = process.env.PREPFOAM_DEMO_USERNAME
  const password = process.env.PREPFOAM_DEMO_PASSWORD
  if (username && password) {
    await page.setExtraHTTPHeaders({
      Authorization: `Basic ${Buffer.from(`${username}:${password}`).toString('base64')}`,
    })
  }
}


test('new fire setup defaults to FM v2306 and exposes the atomic rack stages', async ({ page }, testInfo) => {
  await authenticate(page)
  await page.goto('/')
  await page.getByRole('button', { name: 'Solver selection', exact: true }).click()

  const profile = page.getByLabel('Solver capability profile')
  await expect(profile).toHaveValue('fm-firefoam-v2306')
  await expect(profile.locator('option')).toContainText([
    'fireFoam · v2306 · default fire',
    'fireFoam · v2206',
  ])
  await expect(page.getByText(/FM FireFOAM v2306/)).toBeVisible()

  await page.getByLabel('Atomic physics package').selectOption('fm-charring-rack')
  await expect(page.getByLabel('Fire validation stage')).toHaveValue('free_burn')
  await page.getByLabel('Fire validation stage').selectOption('suppression')
  await expect(page.getByText(/Suppression requires a passed/)).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('fm-v2306-profile.png'), fullPage: true })
})

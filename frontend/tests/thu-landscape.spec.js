import { test, expect } from '@playwright/test'

test('THU landscape opens without inheriting the old computational mesh', async ({ page }) => {
  const photo = process.env.PREPFOAM_THU_PHOTO === '1'
  const caseName = photo ? 'showcase_thu_compact_photo_v3' : 'showcase_thu_compact_landscape_v3'
  test.setTimeout(120000)
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/case/checkpoint', route => route.fulfill({ json: {} }))
  await page.goto('/')
  await page.getByRole('button', { name: /load case/i }).first().click()
  await page.locator('tr').filter({ has: page.getByText(caseName, { exact: true }) }).getByRole('button', { name: 'Load', exact: true }).click()
  await page.getByRole('button', { name: 'geometry', exact: true }).click()
  await expect(page.getByText('Tree canopies (illustrative)', { exact: true }).first()).toBeVisible({ timeout: 60000 })
  await expect(page.getByText('Tree trunks (illustrative)', { exact: true }).first()).toBeVisible()
  await page.getByRole('button', { name: 'reset view', exact: true }).click()
  await page.getByRole('button', { name: 'Body groups', exact: true }).click()
  await expect(page.getByTestId('geometry-group').filter({ hasText: 'Trees (visual only)' })).toHaveCount(1)
  const canvases = page.locator('canvas')
  await expect(canvases.first()).toBeVisible()
  const index = await canvases.evaluateAll(nodes => nodes.map((n, i) => ({ i, area: n.clientWidth * n.clientHeight })).sort((a, b) => b.area - a.area)[0].i)
  const canvas = canvases.nth(index)
  await expect.poll(async () => {
    const data = (await canvas.screenshot()).toString('base64')
    return page.evaluate(async encoded => {
      const image = new Image(); image.src = `data:image/png;base64,${encoded}`; await image.decode()
      const c = document.createElement('canvas'); c.width = image.width; c.height = image.height
      const ctx = c.getContext('2d'); ctx.drawImage(image, 0, 0)
      const pixels = ctx.getImageData(0, 0, c.width, c.height).data
      let count = 0
      for (let i = 0; i < pixels.length; i += 4) if (Math.max(...pixels.slice(i, i+3)) - Math.min(...pixels.slice(i, i+3)) > 30) count++
      return count
    }, data)
  }, { timeout: 60000 }).toBeGreaterThan(10000)
  await page.screenshot({ path: '/tmp/thu-landscape-workbench.png' })
  const beforePan = await canvas.screenshot()
  await canvas.dispatchEvent('wheel', { deltaX: 36, deltaY: 18, deltaMode: 0 })
  await expect.poll(async () => (await canvas.screenshot()).equals(beforePan)).toBe(false)
  await page.screenshot({ path: '/tmp/thu-trackpad-pan.png' })
  if (photo) {
    const mode = page.getByRole('combobox', { name: 'Geometry colors' })
    await expect(mode).toHaveValue('source')
    await page.screenshot({ path: '/tmp/thu-photo-source.png' })
    const before = await canvas.screenshot()
    await mode.selectOption('groups')
    await expect.poll(async () => (await canvas.screenshot()).equals(before)).toBe(false)
    await page.screenshot({ path: '/tmp/thu-photo-groups.png' })
    await mode.selectOption('source')
    await expect(mode).toHaveValue('source')
  }
  if (process.env.PREPFOAM_THU_MESH === '1') {
    await page.getByRole('button', { name: 'mesh', exact: true }).click()
    const viewer = page.locator('[data-boundary-rendering="opaque-surface-with-edges"]')
    await expect.poll(async () => Number(await viewer.getAttribute('data-boundary-surface-actors')), { timeout: 90000 }).toBeGreaterThan(14)
    for (const patch of ['Atmosphere_Open', 'Ceiling', 'Floor']) {
      const checkbox = viewer.getByRole('checkbox', { name: patch, exact: true })
      if (await checkbox.count()) await checkbox.uncheck()
    }
    await viewer.getByRole('checkbox', { name: 'Patch names', exact: true }).uncheck()
    for (const patch of ['Second_Gate', 'Tsinghua_Auditorium', 'Old_Tsinghua_School']) {
      await expect(viewer.getByRole('checkbox', { name: patch, exact: true })).toBeVisible()
    }
    await page.screenshot({ path: '/tmp/thu-photo-mesh.png' })
    const meshCanvases = viewer.locator('canvas')
    const meshIndex = await meshCanvases.evaluateAll(nodes => nodes.map((node, i) => ({ i, area: node.clientWidth * node.clientHeight })).sort((a, b) => b.area - a.area)[0].i)
    const meshCanvas = meshCanvases.nth(meshIndex)
    await viewer.getByRole('button', { name: 'Hide Patches panel', exact: true }).click()
    const beforeMeshPan = await meshCanvas.screenshot()
    await meshCanvas.dispatchEvent('wheel', { deltaX: 40, deltaY: 20, deltaMode: 0 })
    await expect.poll(async () => (await meshCanvas.screenshot()).equals(beforeMeshPan)).toBe(false)
    await page.screenshot({ path: '/tmp/thu-mesh-trackpad.png' })
  }
  await expect(page.getByText('prepFoam startup error', { exact: true })).toHaveCount(0)
  expect(errors).toEqual([])
})

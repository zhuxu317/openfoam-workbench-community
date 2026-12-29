import { expect, test } from '@playwright/test'
test('Load Case excludes retired RoomPlan and CAD import; CAD has a separate entry', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Load Case' }).click()
  await expect(page.getByText('Import iPad RoomPlan')).toHaveCount(0)
  await expect(page.getByText('Import CAD', { exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Import .viscfd.zip…' })).toBeVisible()
  await page.getByRole('button', { name: 'Close Load Case' }).click()
  await page.locator('.file-menu summary').click()
  await page.getByRole('button', { name: 'Import CAD as new Case', exact: true }).click()
  await expect(page.locator('details.file-menu')).not.toHaveAttribute('open', '')
  await expect(page.getByRole('heading', { name: 'Import CAD as new Case' })).toBeVisible()
  await expect(page.getByLabel('Imported CAD case name')).toHaveValue('imported_cad_case')
  await expect(page.getByLabel('CAD file')).toBeVisible()
})

test('a saved draft without geometry shows a waiting state, not a raw mesh error', async ({ page }) => {
  const casePath = '/tmp/ofw-pending-browser-fixture'
  await page.route('**/api/case/list', route => route.fulfill({ json: { cases: [{ name: 'pending_browser_fixture', path: casePath, bytes_on_disk: 0, n_time_dirs: 0 }] } }))
  await page.route('**/api/case/load', route => route.fulfill({ json: {
    case_name: 'pending_browser_fixture', bytes_on_disk: 0, has_results: false,
    has_mesh: false, n_time_dirs: 0, schema_version: 1,
    workflow_patch: { geometry: { case_path: casePath, params: { source: 'pending' }, domain: [1, 1, 1] },
      caseStatus: { has_geometry: false, has_mesh: false } },
  } }))
  await page.route('**/api/geometry/mesh-data', route => route.fulfill({ status: 404, json: { detail: {
    code: 'geometry_data_missing', message: 'Geometry preview has not been generated for this Case.',
  } } }))
  await page.route('**/api/case/checkpoint', route => route.fulfill({ json: {} }))
  await page.goto('/')
  await page.getByRole('button', { name: 'Load Case' }).click()
  await page.locator('tr').filter({ hasText: 'pending_browser_fixture' }).getByRole('button', { name: 'Load' }).click()
  await expect(page.getByTestId('geometry-pending-state')).toBeVisible()
  await expect(page.getByRole('progressbar')).toHaveCount(0)
  await expect(page.getByText('neither mesh.msh nor VTK/')).toHaveCount(0)
})

test('saved box parameters appear as a labeled draft preview without a generated mesh', async ({ page }, testInfo) => {
  const casePath = '/tmp/ofw-draft-preview-browser-fixture'
  await page.route('**/api/case/list', route => route.fulfill({ json: { cases: [
    { name: 'draft_preview_browser_fixture', path: casePath, bytes_on_disk: 0, n_time_dirs: 0 },
  ] } }))
  await page.route('**/api/case/load', route => route.fulfill({ json: {
    case_name: 'draft_preview_browser_fixture', bytes_on_disk: 0, has_results: false,
    has_mesh: false, n_time_dirs: 0, schema_version: 2,
    workflow_patch: {
      geometry: { case_path: casePath, params: { source: 'openscad', modules: [],
        domain_bounds: { min: [-1, -1, -1], max: [2, 2, 2] } }, domain: [3, 3, 3] },
      configurationDraft: { schema_version: 2, geometry: { units: 'm',
        domain_min_m: [-1, -1, -1], domain_max_m: [2, 2, 2], boxes: [
          { name: 'DraftBox', purpose: 'visual', position_m: [0, 0, 0], size_m: [1, 1, 1] },
        ] } },
      caseStatus: { has_geometry: true, has_mesh: false },
    },
  } }))
  await page.route('**/api/case/checkpoint', route => route.fulfill({ json: {} }))
  await page.goto('/')
  await page.getByRole('button', { name: 'Load Case' }).click()
  await page.locator('tr').filter({ hasText: 'draft_preview_browser_fixture' }).getByRole('button', { name: 'Load' }).click()
  await expect(page.getByTestId('draft-geometry-preview')).toBeVisible()
  await expect(page.getByText('1 visual body')).toBeVisible()
  await expect(page.getByTestId('geometry-pending-state')).toHaveCount(0)
  await expect(page.locator('canvas').first()).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('draft-preview.png') })
})

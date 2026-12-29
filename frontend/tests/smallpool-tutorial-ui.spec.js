import { test, expect } from '@playwright/test'
import fs from 'node:fs/promises'
import path from 'node:path'


const CASE_NAME = process.env.PREPFOAM_SMALLPOOL_CASE || 'smallPoolFire2D_case'
const EVIDENCE = path.resolve('../docs/evidence/tutorial-initialize')


test('Small Pool Fire 2D keeps the current Mesh UI and projected Patch names', async ({ page }) => {
  await fs.mkdir(EVIDENCE, { recursive: true })
  await page.route('**/api/case/copilot_history**', async route => {
    await route.fulfill({
      contentType: 'application/json',
      body: JSON.stringify(route.request().method() === 'GET' ? { messages: [] } : { saved: true }),
    })
  })
  await page.goto('/')
  await page.getByRole('button', { name: /load case/i }).first().click()
  const row = page.locator('tr').filter({ has: page.getByText(CASE_NAME, { exact: true }) })
  await expect(row).toBeVisible({ timeout: 20_000 })
  await row.getByRole('button', { name: 'Load' }).click()

  await expect(page.getByTestId('mesh-display-layers')).toBeVisible({ timeout: 120_000 })
  await expect(page.getByRole('button', { name: 'mesh', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByTestId('mesh-patch-name').first()).toBeVisible({ timeout: 60_000 })
  await expect(page.getByTestId('mesh-patch-name').filter({ hasText: 'inlet' }).first()).toBeVisible()
  await expect(page.getByText(/drag rotate · middle\/right-drag pan/)).toHaveCount(0)
  await page.screenshot({ path: path.join(EVIDENCE, '04-smallpoolfire2d-mesh-patch-labels.png'), fullPage: true })
})

test('registered smallPoolFire2D copy applies manual dimensions and generates mesh only after explicit confirmation',async({page})=>{
  test.skip(process.env.PREPFOAM_RUN_SMALLPOOL_MANUAL_MESH !== '1','Opt-in: use a disposable Case; edits native dimensions and generates mesh')
  const mutations=[]
  page.on('request',request=>{if(request.method()==='POST'&&/\/api\/blockmesh\/(dimensions|generate)$/.test(new URL(request.url()).pathname))mutations.push({path:new URL(request.url()).pathname,body:request.postDataJSON()})})
  await page.goto('/')
  await page.getByRole('button',{name:/load case/i}).first().click()
  await page.getByRole('row').filter({has:page.getByText(CASE_NAME,{exact:true})}).getByRole('button',{name:'Load',exact:true}).click()
  await expect(page.getByTestId('mesh-display-layers')).toBeVisible({timeout:120000})
  expect(mutations).toEqual([])
  const dimension=page.getByTestId('blockmesh-dimensions').locator('label').filter({hasText:'Sides length'}).getByRole('spinbutton')
  await dimension.fill('0.5')
  expect(mutations).toEqual([])
  await page.getByTestId('apply-blockmesh-dimensions').click()
  await expect.poll(()=>mutations.filter(row=>row.path.endsWith('/dimensions')).length).toBe(1)
  const edit=mutations.find(row=>row.path.endsWith('/dimensions'))
  expect(edit.body.case_path).toContain(CASE_NAME);expect(edit.body.source_fingerprint).toMatch(/^[a-f0-9]{64}$/)
  expect(edit.body.values.side_length).toBe(0.5)
  expect(mutations.filter(row=>row.path.endsWith('/generate'))).toEqual([])
  page.once('dialog',dialog=>dialog.accept())
  await page.getByRole('button',{name:'Generate Mesh in Case',exact:true}).click()
  await expect.poll(()=>mutations.filter(row=>row.path.endsWith('/generate')).length).toBe(1)
  expect(mutations.find(row=>row.path.endsWith('/generate')).body).toMatchObject({case_path:edit.body.case_path,confirm:true,force:false})
  await expect(page.getByTestId('mesh-display-layers')).toBeVisible({timeout:120000})
  await expect(page.getByTestId('mesh-patch-name').filter({hasText:'inlet'}).first()).toBeVisible()
})

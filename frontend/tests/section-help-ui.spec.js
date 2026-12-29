import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdtempSync, mkdirSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const evidence = process.env.PREPFOAM_GROUP_HELP_EVIDENCE || path.join(tmpdir(), 'ofw-group-help-evidence')
mkdirSync(evidence, { recursive: true })
let server, url
test.beforeAll(async () => {
  server = await createServer({ configFile: false, envFile: false, root, cacheDir: mkdtempSync(path.join(tmpdir(), 'ofw-help-ui-')),
    server: { host: '127.0.0.1', port: 0, watch: null }, plugins: [vue(), {
      name: 'section-help-fixture',
      configureServer(s) { s.middlewares.use('/__help', (_, response) => { response.setHeader('Content-Type', 'text/html'); response.end('<div id="app"></div><script type="module" src="/@id/virtual:section-help"></script>') }) },
      resolveId: id => id === 'virtual:section-help' ? '\0virtual:section-help' : null,
      load(id) {
        if (id !== '\0virtual:section-help') return
        return `import{createApp,h,reactive,onMounted,ref}from'vue';import Group from'/src/components/PropertyGroup.vue';import Row from'/src/components/PropertyRow.vue';import Notice from'/src/components/PropertyNotice.vue';import Language from'/src/components/LanguageSelector.vue';import{uiText}from'/src/i18n/index.js';import'/src/style.css';
        window.helpFixture=reactive({show:true,value:1,submits:0,keys:0,context:0,observation:0});
        createApp({setup(){const dialog=ref(null);onMounted(()=>dialog.value.showModal());return()=>h('dialog',{ref:dialog,'aria-label':'Help fixture',style:'width:min(560px,calc(100vw - 24px));padding:12px;max-height:90vh;overflow:auto',onCancel:e=>{e.preventDefault();helpFixture.keys++}},[
          h(Language),h('form',{onSubmit:e=>{e.preventDefault();helpFixture.submits++}},[
            h('div',{style:'width:240px;max-width:100%;overflow:hidden'},[
              helpFixture.show?h(Group,{key:helpFixture.context,'data-observation':helpFixture.observation,title:uiText('project.studyParameters'),help:uiText('project.helpStudyParameters'),helpDetails:[uiText('project.helpStudyParametersDetail')]},{default:()=>h(Row,{label:'Inlet speed',unit:'m/s',editor:'number',modelValue:helpFixture.value,'onUpdate:modelValue':v=>helpFixture.value=v})}):null,
              h(Notice,{tone:'warning'},()=>uiText('project.studyBaselineChanged')),
              h(Notice,{tone:'error'},()=> 'A visible validation error'),
            ]),h('button',{type:'button'},'Outside action'),h('div',{style:'height:500px'},'')
          ])]);}}).mount('#app');`
      },
    }] })
  await server.listen(); url = 'http://127.0.0.1:' + server.httpServer.address().port + '/__help'
})
test.afterAll(async () => { await server?.close() })

test('Section help hover stays brief and click pins details without changing a property or closing its group', async ({ page }) => {
  const writes = []; page.on('request', request => { if (request.method() !== 'GET') writes.push(request.url()) })
  await page.goto(url)
  const help = page.getByRole('button', { name: 'Parameters help', exact: true })
  await help.hover()
  const tooltip = page.getByRole('tooltip')
  await expect(tooltip).toBeVisible(); await expect(tooltip).toContainText('Specify each parameter')
  await expect(tooltip).not.toContainText('Separate values with commas')
  await page.mouse.move(10, 10); await expect(tooltip).toBeHidden()
  await help.click()
  const detail = page.getByRole('dialog', { name: 'Parameters', exact: true })
  await expect(detail).toBeVisible(); await expect(detail).toContainText('Separate values with commas')
  await page.evaluate(() => { helpFixture.observation++ })
  await expect(page.locator('.property-group')).toHaveAttribute('data-observation', '1'); await expect(detail).toBeVisible()
  await expect(page.locator('.property-group')).toHaveAttribute('open', '')
  await expect(page.getByRole('spinbutton', { name: 'Inlet speed' })).toHaveValue('1')
  await page.keyboard.press('Escape'); await expect(detail).toBeHidden(); await expect(help).toBeFocused()
  await expect(page.getByRole('dialog', { name: 'Help fixture' })).toBeVisible()
  await page.keyboard.press('Space'); await expect(detail).toBeVisible(); await detail.getByRole('button', { name: 'Close help' }).click()
  expect(await page.evaluate(() => [helpFixture.submits, helpFixture.keys, helpFixture.value])).toEqual([0, 0, 1])
  expect(writes).toEqual([])
})

test('Section help keyboard details escape clipping and leave warnings units and input editing visible', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 700 }); await page.goto(url)
  const help = page.getByRole('button', { name: 'Parameters help', exact: true })
  await help.focus(); await expect(page.getByRole('tooltip')).toBeVisible(); await page.keyboard.press('Enter')
  const detail = page.getByRole('dialog', { name: 'Parameters', exact: true })
  await expect(detail).toBeVisible()
  expect(await detail.evaluate(node => { const box=node.getBoundingClientRect();return node.matches(':popover-open') && box.left>=0 && box.right<=innerWidth && box.top>=0 && box.bottom<=innerHeight })).toBe(true)
  await page.keyboard.press('Escape')
  await expect(page.locator('.property-unit')).toHaveText('m/s')
  await expect(page.getByRole('alert')).toContainText('visible validation error')
  await expect(page.locator('.property-notice[data-tone=warning]')).toBeVisible()
  await page.getByRole('spinbutton', { name: 'Inlet speed' }).fill('2.5')
  await help.click(); await page.getByRole('button', { name: 'Outside action' }).click()
  await expect(detail).toBeHidden(); await expect(page.getByRole('spinbutton', { name: 'Inlet speed' })).toHaveValue('2.5')
  await page.screenshot({ path: path.join(evidence, 'group-help-narrow.png') })
})

test('Section help touch and Chinese labels open details and context changes remove the old popover', async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 760, height: 850 }, hasTouch: true, isMobile: true })
  const page = await context.newPage()
  try {
    await page.goto(url); await page.getByRole('combobox', { name: 'Interface language' }).selectOption('zh-CN')
    const help = page.getByRole('button', { name: '研究参数帮助', exact: true }); await help.tap()
    const detail = page.getByRole('dialog', { name: '研究参数', exact: true })
    await expect(detail).toContainText('多个取值用逗号分隔')
    expect(await help.evaluate(node => node.getBoundingClientRect().height)).toBeGreaterThanOrEqual(44)
    await page.screenshot({ path: path.join(evidence, 'group-help-zh-details.png') })
    await page.evaluate(() => { helpFixture.context++ })
    await expect(page.locator('.section-help-panel:popover-open')).toHaveCount(0)
    await expect(page.getByRole('alert')).toBeVisible()
    await page.getByRole('button', { name: '研究参数帮助', exact: true }).tap()
    await page.evaluate(() => document.querySelector('dialog').close())
    await expect(page.locator('.section-help-panel:popover-open')).toHaveCount(0)
  } finally { await context.close() }
})

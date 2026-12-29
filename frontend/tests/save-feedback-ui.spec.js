import { test, expect } from '@playwright/test'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
let server, url, cache
test.beforeAll(async () => {
  cache = mkdtempSync(path.join(tmpdir(), 'ofw-save-feedback-'))
  server = await createServer({ configFile: false, envFile: false, root, cacheDir: cache,
    server: { host: '127.0.0.1', port: 0, watch: null }, plugins: [vue(), {
      name: 'save-feedback-fixture',
      configureServer(s) { s.middlewares.use('/__save_feedback', (_, response) => { response.setHeader('Content-Type', 'text/html'); response.end('<div id="app"></div><script type="module" src="/@id/virtual:save-feedback"></script>') }) },
      resolveId: id => id === 'virtual:save-feedback' ? '\0virtual:save-feedback' : null,
      load(id) {
        if (id !== '\0virtual:save-feedback') return
        return `import{createApp,h,reactive}from'vue';import Control from'/src/components/CaseSaveControl.vue';import{setLanguage}from'/src/i18n/index.js';import'/src/style.css';
        window.feedback=reactive({view:'project',saves:0,reviews:0,state:{caseKey:'A:1',savedAt:'',disabled:false,busy:false,error:'',review:false,unsaved:false,statusKey:'common.savedInputs',detail:'Existing inputs',title:'Save Case inputs'}});
        window.feedbackLanguage=setLanguage;
        window.ackFeedback=()=>Object.assign(feedback.state,{savedAt:new Date().toISOString(),disabled:false,busy:false,statusKey:'common.savedStatus',detail:'Saved on server at '+new Date().toISOString()});
        createApp({render:()=>h('div',{class:'fixture-toolbar',style:'display:flex;align-items:center;gap:8px;margin:60px;min-height:64px'},[
          h(Control,{key:feedback.view,state:feedback.state,compact:feedback.view==='workspace',onSave:()=>{feedback.saves++;Object.assign(feedback.state,{busy:true,disabled:true,statusKey:'common.saving'})},onReview:()=>feedback.reviews++}),
          h('button',{class:'peer',style:'height:32px;padding:0 9px;border:1px solid #cbd5e1'},'Check')
        ])}).mount('#app');`
      },
    }] })
  await server.listen(); url = 'http://127.0.0.1:' + server.httpServer.address().port + '/__save_feedback'
})
test.afterAll(async () => { await server?.close(); if (cache) rmSync(cache, { recursive: true, force: true }) })

async function open(page) {
  page.on('pageerror', error => { throw error })
  await page.clock.install()
  await page.goto(url)
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toBeVisible()
}
async function saved(page) {
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.locator('.save-status')).toHaveText('Saving…')
  await page.evaluate(() => ackFeedback())
  await expect(page.locator('.save-status')).toHaveText('Saved')
  await expect(page.locator('.save-status')).toBeVisible()
}
async function positions(page) {
  return page.locator('.save-button,.peer').evaluateAll(elements => elements.map(el => {
    const { x, y, width, height } = el.getBoundingClientRect()
    return { x, y, width, height }
  }))
}

test('Save feedback stays fixed and fades after one second in both toolbar modes', async ({ page }) => {
  await open(page)
  await expect(page.locator('.save-status')).not.toBeVisible()
  for (const view of ['project', 'workspace']) {
    await page.evaluate(view => { feedback.view = view }, view)
    const before = await positions(page)
    await saved(page)
    expect(await positions(page)).toEqual(before)
    await page.clock.fastForward(700)
    await expect(page.locator('.save-status')).toBeVisible()
    await page.getByRole('button', { name: 'Save', exact: true }).focus()
    await page.clock.fastForward(600)
    await expect(page.locator('.save-status')).not.toBeVisible()
    expect(await positions(page)).toEqual(before)
    await expect(page.getByRole('button', { name: 'Save', exact: true })).toBeFocused()
    await expect(page.getByRole('button', { name: 'Save', exact: true })).toHaveAttribute('title', /Saved on server at/)
    await expect(page.getByRole('button', { name: 'Save', exact: true })).toHaveAccessibleDescription(/Saved on server at/)
  }
})

test('Save feedback restarts for a new success while polling and old clean state do not replay it', async ({ page }) => {
  await open(page); await saved(page)
  await page.clock.fastForward(600)
  await saved(page)
  await page.clock.fastForward(600)
  await expect(page.locator('.save-status')).toBeVisible()
  await page.evaluate(() => { feedback.state = { ...feedback.state, detail: 'Same saved state polled again' } })
  await page.clock.fastForward(700)
  await expect(page.locator('.save-status')).not.toBeVisible()
  await page.evaluate(() => Object.assign(feedback.state, { review: true, unsaved: true, statusKey: 'common.unsaved' }))
  await expect(page.locator('.save-status')).toHaveText('Unsaved changes')
  await page.evaluate(() => Object.assign(feedback.state, { review: false, unsaved: false, statusKey: 'common.savedStatus' }))
  expect(await page.locator('.save-status:visible').allTextContents()).toEqual([])
  await expect(page.locator('.save-status')).not.toBeVisible()
})

test('Save feedback keeps saving errors pending files and review states visible beyond five seconds', async ({ page }) => {
  await open(page)
  const before = await positions(page)
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await page.clock.fastForward(6000)
  await expect(page.locator('.save-status')).toHaveText('Saving…')
  await expect(page.locator('.save-status')).toBeVisible()
  const states = [
    ['common.saveFailed', 'Save failed', 'Conflict', false],
    ['common.unsaved', 'Unsaved changes', '', true],
    ['common.filesPending', 'Settings saved · files pending', '', false],
    ['common.externalChanged', 'Saved Case changed', '', false],
    ['common.recoveryUnavailable', 'Recovery unavailable', '', false],
  ]
  for (const [statusKey, text, error, unsaved] of states) {
    await page.evaluate(({ statusKey, error, unsaved }) => Object.assign(feedback.state,
      { busy: false, disabled: false, review: true, savedAt: new Date().toISOString(), statusKey, error, unsaved }), { statusKey, error, unsaved })
    await page.clock.fastForward(6000)
    await expect(page.locator('.save-status')).toHaveText(text)
    await expect(page.locator('.save-status')).toBeVisible()
    expect(await positions(page)).toEqual(before)
  }
  await page.locator('.save-status-review').focus()
  await page.keyboard.press('Enter')
  expect(await page.evaluate(() => feedback.reviews)).toBe(1)
  await page.evaluate(() => Object.assign(feedback.state, { review: false, statusKey: 'common.savedStatus' }))
  await expect(page.locator('.save-status')).not.toBeVisible()
})

test('Save feedback clears on Case changes and remounts and respects Chinese reduced motion', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await open(page); await saved(page)
  await page.clock.fastForward(200)
  await page.evaluate(() => { feedback.view = 'workspace' })
  await expect(page.locator('.save-status')).not.toBeVisible()
  await saved(page)
  await page.evaluate(() => { feedback.state.caseKey = 'B:2' })
  expect(await page.locator('.save-status:visible').allTextContents()).toEqual([])
  await expect(page.locator('.save-status')).not.toBeVisible()
  await page.clock.fastForward(6000)
  await page.evaluate(() => { feedback.state.caseKey = 'A:3'; feedbackLanguage('zh-CN') })
  await expect(page.locator('.save-status')).not.toBeVisible()
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await page.evaluate(() => ackFeedback())
  await expect(page.locator('.save-status')).toHaveText('已保存')
  await expect(page.locator('.save-status')).toHaveAttribute('aria-live', 'polite')
  expect(await page.locator('.save-status').evaluate(el => getComputedStyle(el).transitionDuration)).toBe('0s')
  await page.clock.fastForward(1001)
  await expect(page.locator('.save-status')).not.toBeVisible()
})

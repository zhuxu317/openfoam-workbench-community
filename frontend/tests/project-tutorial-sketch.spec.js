import path from 'node:path'
import { expect, test } from '@playwright/test'
import { build } from 'vite'
import vue from '@vitejs/plugin-vue'

const lessons = [
  ['channel-teaching', 'channel', {length_m:.3,width_m:.04,height_m:.01,flow_m3_s:8e-6,outlet_m2_s2:0}, 'inlet', 'flow_m3_s', '0.48 L/min'],
  ['simple-rotor-tutorial', 'mixer', { omega_rad_s: -2 * Math.PI }, 'motion', 'omega_rad_s', '-60 rpm'],
  ['backward-step-teaching', 'backward_step', { inlet_speed_m_s: 35, step_height_m: 0.0127, outlet_m2_s2: 0 }, 'height', 'step_height_m', '12.7 mm'],
  ['car-aero-tutorial', 'car_aero', { inlet_speed_m_s: 22, body_length_m: 4.5, outlet_m2_s2: 0, reference_area_m2: 2.2 }, 'inlet', 'inlet_speed_m_s', '22 m/s'],
  ['fm-cartons-tutorial', 'fire', { ambient_c: 21 }, 'ambient', 'ambient_c', '21 °C'],
]

let script, style
test.beforeAll(async () => {
  const entry = path.resolve('project-sketch-fixture.js')
  const bundle = await build({
    configFile: false, logLevel: 'error',
    build: { lib: { entry, formats: ['iife'], name: 'Tutorial' }, write: false },
    define: { 'process.env.NODE_ENV': '"production"' },
    plugins: [vue(), {
      name: 'project-sketch-fixture',
      resolveId(id) { if (id === entry) return id },
      load(id) {
        if (id !== entry) return
        return `
          import './src/style.css'
          import { createApp, h, reactive, ref } from 'vue'
          import { setLanguage } from './src/i18n/index.js'
          import Sketch from './src/components/ProjectTutorialSketch.vue'
          const drawing = ref()
          const state = window.lesson = reactive({ selected: '', design: {} })
          window.snapshot = () => drawing.value.snapshot()
          window.language = setLanguage
          createApp({render: () => h(Sketch, {
            ref: drawing, ...state, onSelect: event => {
              window.selection = event
              state.selected = event.label
            }
          })}).mount('#app')
        `
      },
    }],
  })
  const files = (Array.isArray(bundle) ? bundle[0] : bundle).output
  script = files.find(it => it.type === 'chunk').code
  style = files.find(it => it.fileName.endsWith('.css')).source
})

function sketch(tutorialId) {
  const [,model,values,key,field,numeric] = lessons.find(row => row[0] === tutorialId)
  return async ({ page }) => {
    await page.setViewportSize({ width: 600, height: 340 })
    await page.setContent('<div id="app"></div>')
    await page.addStyleTag({ content: style })
    await page.addScriptTag({ content: script })
    await page.evaluate(data => Object.assign(window.lesson, data), { tutorialId, design: { model, values } })
    const root = page.getByTestId('tutorial-sketch')
    const target = root.locator('[role="button"][data-part="' + key + '"]')
    for (const language of ['en', 'zh-CN']) {
      await page.evaluate(lang => window.language(lang), language)
      await expect(target).toContainText(numeric)
      const steps = new Set()
      for (const button of await root.getByRole('button').all()) {
        await button.press('Enter')
        const event = await page.evaluate(() => window.selection)
        expect(event.label).toMatch(language === 'en' ? /[a-zA-Z]/ : /[\u4e00-\u9fff]/)
        if (event.field) expect(Object.keys(values)).toContain(event.field)
        steps.add(event.step)
        await expect(button).toHaveAttribute('aria-pressed', 'true')
      }
      expect([...steps].sort()).toEqual([1, 2, 3])
      await target.locator('rect').click()
      await expect(target).toHaveAttribute('aria-pressed', 'true')
      expect(await page.evaluate(() => window.selection)).toMatchObject({ field, step: 2 })
      const size = await page.evaluate(async () => {
        const image = new Image()
        image.src = await window.snapshot()
        await image.decode()
        const canvas=document.createElement('canvas')
        canvas.width=60
        canvas.height=34
        const ctx=canvas.getContext('2d')
        ctx.drawImage(image,0,0,60,34)
        const pixels=ctx.getImageData(0,0,60,34).data
        const visible=pixels.some((n,i)=>i%4===0&&n<200&&pixels[i+3]>220)
        return [image.src.startsWith('data:image/png;base64,'), image.width, image.height, visible]
      })
      expect(size).toEqual([true, 1500, 850, true])
    }
    await page.setViewportSize({ width: 320, height: 460 })
    await expect(root).toBeVisible()
    expect(await root.evaluate(el => el.scrollWidth <= 320)).toBe(true)
    await root.getByRole('button').last().press('Space')
    const part = root.locator('[data-part="' + key + '"]').first()
    if (model === 'fire') await part.locator('circle').click()
    else await part.click()
    expect(await page.evaluate(() => window.selection)).toMatchObject({ field, step: 2 })
    if(model==='channel'){
      await expect(root).toContainText('0.02 m/s')
      await page.evaluate(()=>{window.lesson.design.values.height_m=.02})
      await expect(root).toContainText('0.01 m/s')
      await expect(root).toContainText('20 mm')
      await expect(root).toContainText('0.48 L/min')
    }
    if (model === 'mixer') {
      await page.evaluate(() => { window.lesson.design.values.omega_rad_s = 2 * Math.PI })
      await expect(target).toContainText('+60 rpm')
      await expect(part.locator('g')).toHaveAttribute('transform', 'scale(1 -1)')
    }
    await page.evaluate(() => { window.lesson.design = { model: 'general', values: {} } })
    await expect(root).toHaveCount(0)
  }
}

test('simple-rotor-tutorial exposes reviewable targets and a drawing-board PNG', sketch('simple-rotor-tutorial'))
test('backward-step-teaching exposes reviewable targets and a drawing-board PNG', sketch('backward-step-teaching'))
test('car-aero-tutorial exposes reviewable targets and a drawing-board PNG', sketch('car-aero-tutorial'))
test('fm-cartons-tutorial exposes reviewable targets and a drawing-board PNG', sketch('fm-cartons-tutorial'))

test('channel-teaching relates flow and geometry in an annotated PNG', sketch('channel-teaching'))

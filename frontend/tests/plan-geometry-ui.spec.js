import {expect,test} from '@playwright/test'
import {build} from 'vite'
import vue from '@vitejs/plugin-vue'
import path from 'node:path'

let js,css

test.beforeAll(async()=>{
  const entry=path.resolve('geometry-fixture.js')
  const bundle=await build({
    configFile:false,envFile:false,logLevel:'error',
    define:{'process.env.NODE_ENV':'"production"','import.meta.env.VITE_PLAN_API':'""'},
    build:{lib:{entry,formats:['iife'],name:'GeometryFixture'},write:false},
    plugins:[vue(),{
      name:'geometry-fixture',
      resolveId:id=>id===entry?id:null,
      load(id){
        if(id!==entry)return
        return `
          import {createApp,h,ref} from 'vue'
          import {setLanguage} from './src/i18n/index.js'
          import {setupText} from './src/utils/guidedSetup.js'
          import {airfoilPlan,rotorExamplePlan} from './src/lib/sectionExample.js'
          import Brief from './src/components/ProjectBrief.vue'
          const brief=ref()
          const dock=document.querySelector('#dock')
          createApp({render:()=>h(Brief,{ref:brief,brief:'Test',dock,onPrepareCase:v=>window.record=v})}).mount('#app')
          window.preview=kind=>{
            setLanguage(kind==='blade'?'en':'zh-CN')
            return brief.value.previewExample((kind==='blade'?rotorExamplePlan:airfoilPlan)(setupText))
          }
        `
      }
    }]
  })
  const files=(Array.isArray(bundle)?bundle[0]:bundle).output
  js=files.find(i=>i.type==='chunk').code
  css=files.find(i=>i.fileName.endsWith('.css')).source
})

test.beforeEach(async({page})=>{
  // No actual workspace or backend. Only validation and proposal confirmation are simulated.
  await page.route('**/*',route=>{
    const request=route.request(),url=new URL(request.url())
    if(url.origin==='https://plan.test'){
      switch(url.pathname){
        case '/':return route.fulfill({contentType:'text/html',body:'<div id="app"></div><div id="dock"></div>'})
        case '/demos/sections.js':return route.fulfill({path:'public/demos/sections.js'})
        case '/api/codex-bridge/info':return route.fulfill({json:{workspace_id:'test',project_drafts:true}})
        case '/api/codex-bridge/project-drafts/validate':return route.fulfill({json:request.postDataJSON()})
        case '/api/codex-bridge/project-drafts/confirm':return route.fulfill({json:{version:1,latest:1}})
      }
    }
    throw Error('Unexpected request '+url.pathname)
  })
  await page.goto('https://plan.test/')
  await page.addStyleTag({content:css})
  await page.addScriptTag({content:js})
})

test('linked 2D changes are reversible and passed on only from a confirmed version',async({page})=>{
  const id=k=>page.getByTestId(k)
  expect(await page.evaluate(()=>window.preview('section'))).toBe(true)
  await expect(id('prepare-confirmed-plan')).toHaveCount(0)
  await id('adopt-brief').click()
  await id('section-slider-alpha').fill('7.5')
  await expect(id('draft-direction')).toHaveAttribute('transform',/rotate\(-7.5\)/)
  await id('section-undo').click()
  await expect(id('section-slider-alpha')).toHaveValue('5')
  await id('section-slider-chord').fill('0.8')
  await id('section-merge').click()
  await expect(id('param-chord')).toHaveValue('0.8')
  await id('section-revert').click()
  await expect(id('param-chord')).toHaveValue('1')
  await id('confirm-brief').click()
  await id('prepare-confirmed-plan').click()
  expect(await page.evaluate(()=>window.record.version)).toBe(1)
  expect(await page.evaluate(()=>window.record.plan.dimension)).toBe('2D')
})

test('public blade trials are independent and comparisons use one camera',async({page})=>{
  const id=k=>page.getByTestId(k)
  await page.setViewportSize({width:390,height:850})
  await page.addStyleTag({content:'*{box-sizing:border-box}'})
  expect(await page.evaluate(()=>window.preview('blade'))).toBe(true)
  await expect(id('rotor-shift')).toHaveText('0.000 mm')
  await expect(id('blade-status')).toHaveText('3D in sync')
  await id('adopt-brief').click()
  await id('param-delta_beta1_90').fill('0.7')
  await id('blade-option-A').click()
  await id('param-delta_camber_50').fill('0.2')
  await id('blade-option-B').click()
  await id('blade-compare').click()
  const A=id('blade-comparison-A'), B=id('blade-comparison-B')
  const points=()=>B.locator('.blade polygon').last().getAttribute('points')
  await expect(B.getByTestId('rotor-shift')).toBeVisible()
  const before=await points()
  await A.locator('.blade').press('ArrowRight')
  expect(await points()).not.toBe(before)
  await B.getByTestId('rotor-station').selectOption('0.9')
  await expect(A.getByTestId('rotor-station')).toHaveValue('0.9')
  await id('blade-option-A').click()
  await expect(id('param-delta_camber_50')).toHaveValue('0')
  await id('blade-option-base').click()
  await expect(id('param-delta_beta1_90')).toHaveValue('0')
  await id('blade-undo').click()
  await expect(id('param-delta_beta1_90')).toHaveValue('0.7')
  expect(await id('blade-choices').evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThan(2)
  expect(await page.evaluate(()=>window.record)).toBeUndefined()
})

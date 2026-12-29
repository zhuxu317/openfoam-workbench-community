import { chromium } from '@playwright/test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'

const pageUrl = process.argv[2] ? pathToFileURL(resolve(process.argv[2])) : new URL('../public/demos.html', import.meta.url)
const browser = await chromium.launch({executablePath:process.env.CHROME_PATH || undefined})
try {
  const page = await browser.newPage({ viewport: { width:1280, height:920 }, offline:true })
  const errors = []
  page.on('pageerror', e => errors.push(e.message))
  page.on('request', r => { if (/^https?:/.test(r.url())) errors.push(r.url()) })
  await page.goto(pageUrl.href)
  const click = id => page.locator('#'+id).click()
  async function visit(id) {
    await page.locator('a[href="#'+id+'"]').click()
    await page.waitForSelector('a[aria-current][href="#'+id+'"]')
  }
  async function image(id) {
    if (process.env.DEMO_SCREENSHOTS)
      await page.screenshot({path:resolve(process.env.DEMO_SCREENSHOTS, id+'.png'),fullPage:true})
  }
  await click('save')
  await click('newM')
  await page.fill('#X','0.4')
  await page.fill('#Z','1')
  await click('save')
  assert.match(await page.innerText('#error'), /carton/)
  await page.fill('#X','0')
  await click('save')
  await click('top')
  await page.locator('#canvas').evaluate(svg=>{
    const p = new DOMPoint(360,118).matrixTransform(svg.getScreenCTM())
    svg.dispatchEvent(new MouseEvent('click',{clientX:p.x,clientY:p.y}))
  })
  const [file] = await Promise.all([page.waitForEvent('download'), click('export')])
  const layout = JSON.parse(await readFile(await file.path(),'utf8'))
  assert.equal(layout.unit,'m')
  assert.deepEqual(layout.points.map(r=>r.type),['sprinkler','monitor'])
  assert.ok(Math.abs(layout.points[1].position[1]-.60)<.02)
  assert.equal(layout.points[1].position[2],1)
  await click('front')
  await image('boxes')
  await visit('rotor')
  await page.fill('#range','15')
  assert.equal(await page.locator('polygon').count(),7)
  await image('rotor')
  await click('fluent')
  assert.match(await page.innerText('#limit'), /unverified|not been verified/)
  await click('freecad')
  assert.match(await page.innerText('#request'), /--cad-only/)
  await visit('study')
  for (const [q,label] of [['0.45','DP2'],['0.6','DP3'],['0.8','No feasible']]) {
    await page.fill('#range',q)
    assert.ok((await page.innerText('#out')).includes(label))
  }
  await visit('thermal')
  assert.match(await page.innerText('#out'), /121.95122/)
  await visit('channel')
  assert.match(await page.innerText('#out'), /0.48 L/)
  for(const name of ['cooling','francis']){
    await visit(name)
    await page.locator('#photo').evaluate(image=>image.decode())
  }
  await visit('boxes')
  assert.equal(await page.locator('#points button').count(),2)
  await click('lang')
  await click('remove')
  assert.equal(await page.locator('#points button').count(),1)
  await page.setViewportSize({width:390,height:844})
  await image('mobile')
  for(const name of ['boxes','rotor','francis','channel','thermal','study','cooling']){
    await visit(name)
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),390,name)
  }
  assert.deepEqual(errors,[])
  console.log('Seven offline demos passed in both languages.')
} finally {
  await browser.close()
}

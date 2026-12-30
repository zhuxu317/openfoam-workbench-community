/** Disposable browser → packaged MCP transport → shared plan → confirmed inputs.
 * Run with the backend Python on PATH and a built frontend. No user profile or live service.
 */
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { mkdir, mkdtemp, readFile, realpath, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'
import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js'
import { preview } from '../../../frontend/node_modules/vite/dist/node/index.js'
import { chromium, expect } from '../../../frontend/node_modules/@playwright/test/index.mjs'

if (process.env.OFW_ISOLATED_TEST !== '1') throw Error('Opt in with OFW_ISOLATED_TEST=1 to run an isolated browser test.')
const root = fileURLToPath(new URL('../../../', import.meta.url))
const home = await realpath(await mkdtemp(path.join(tmpdir(), 'ofw-project-plan-')))
const cases = path.join(home, 'cases')
const server = path.join(home, 'server.cjs')
const env = { HOME: home, TMPDIR: home, PATH: process.env.PATH, NO_PROXY:'127.0.0.1,localhost' }
const client = new Client({name:'project-plan-test',version:'1.0.0'})
let child, browser, site
async function call(name, args={}) {
  const r = await client.callTool({name,arguments:args}, undefined, {timeout:20000})
  assert.ok(!r.isError, name+' failed')
  return { ...JSON.parse(r.content[0].text), images:r.content.filter(item => item.type==='image').length }
}
try {
  await mkdir(cases)
  await build({entryPoints:[path.join(root,'plugins/openfoam-workbench/scripts/entry.mjs')],outfile:server,
    bundle:true,format:'cjs',platform:'node',target:'node20',legalComments:'eof'})
  child = spawn(process.env.OFW_TEST_PYTHON || 'python', ['-m','uvicorn','main:app','--host','127.0.0.1','--port','0'], {
    cwd:path.join(root,'backend'), stdio:['ignore','ignore','pipe'], env:{...env,PREPFOAM_INSTANCE_LOCK:'1',
      PREPFOAM_CASES_ROOT:cases,PREPFOAM_JOB_DB:path.join(home,'jobs.db'),PREPFOAM_PLUGIN_DB:path.join(home,'plugin.db')},
  })
  const backend = await new Promise((resolve,reject)=>{
    const timer = setTimeout(()=>reject(Error('Temporary API startup timed out')),30000)
    timer.unref()
    child.on('error',reject)
    child.on('exit',()=>reject(Error('Could not start isolated backend. Check OFW_TEST_PYTHON and backend dependencies.')))
    let line=''
    child.stderr.on('data',chunk=>{
      line=(line+chunk).slice(-2048)
      const match=line.match(/Uvicorn running on http:\/\/127\.0\.0\.1:(\d+) /)
      if(match){clearTimeout(timer);resolve(Number(match[1]))}
    })
  })
  site=await preview({configFile:false,root:path.join(root,'frontend'),logLevel:'error',envFile:false,
    preview:{host:'127.0.0.1',port:0,proxy:{'/api':{target:'http://127.0.0.1:'+backend,rewrite:p=>p.slice(4)}}}})
  const web=site.httpServer.address().port
  const url='http://127.0.0.1:'+web+'/'
  browser=await chromium.launch({headless:true,executablePath:process.env.CHROME_PATH})
  const context=await browser.newContext({viewport:{width:1200,height:860}})
  await context.addInitScript(()=>{if (window===window.top && location.protocol==='http:') localStorage.setItem('ofw:ui-language:v1','zh-CN')})
  const page=await context.newPage()
  page.setDefaultTimeout(10000)
  const errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  const id=k=>page.getByTestId(k)
  const click=k=>id(k).click()
  await page.goto(url+'?plan=tutorials')
  await page.locator('[data-tutorial="electronics-cooling-ventola"]').click()
  await click('use-project-tutorial')
  await id('plan-copy-name').fill('heat_sink')
  await click('create-plan-copy')
  await id('plan-brief').fill('散热器 70 W，最高温度要低于 85 °C。')
  const target=path.join(cases,'heat_sink')
  assert.equal(new URL(page.url()).searchParams.get('project_case'),target)
  const fields=()=>Promise.all(['0/air/T','0/aluminium/T'].map(f=>readFile(path.join(target,f),'utf8')))
  const original=await fields()
  await click('intent-next')
  await click('goal-0')
  await click('open-board')
  await click('annotation-tool-rectangle')
  const canvas=id('annotation-stage')
  await canvas.scrollIntoViewIfNeeded()
  const {x,y,width,height}=await canvas.boundingBox()
  await page.mouse.move(x+width*.25,y+height*.4)
  await page.mouse.down()
  await page.mouse.move(x+width*.65,y+height*.6,{steps:8})
  await page.mouse.up()
  await click('attach-sketch')
  await id('plan-picture').first().waitFor()
  await click('share-plan')
  await id('ask-plan').waitFor()
  await client.connect(new StdioClientTransport({command:process.execPath,args:[server],
    env:{...env,OFW_CLIENT_HOME:path.join(home,'client')},stderr:'pipe'}))
  assert.equal((await call('workbench_status')).state,'setup_required')
  const setup=await call('workbench_setup',{action:'connect',mode:'local',backend_port:backend,frontend_port:web})
  assert.equal(setup.state,'authorization_pending')
  const owner=await context.newPage()
  await owner.goto(url+'?workspace=foam-generic&case_path='+encodeURIComponent(target)+'#cell=Geometry')
  await owner.getByRole('button',{name:'Connections',exact:true}).click()
  const request=owner.locator('.connection-dialog section').filter({has:owner.getByText(setup.code,{exact:true})})
  await request.getByRole('button',{name:'授权工作区'}).click()
  await owner.getByTestId('workspace-approved').waitFor()
  await expect(owner.getByRole('button',{name:'授权工作区'})).toHaveCount(0)
  assert.equal((await call('workbench_status')).state,'connected')
  await owner.close()
  const binding=await (await page.request.get(url+'api/codex-bridge/binding?case_path='+encodeURIComponent(target),{
    headers:{'X-Workbench-UI':'1'}})).json()
  const route={server_id:'default',workspace_id:binding.workspace_id,case_id:binding.case_id}
  const saved=await call('workbench_open_plan',route)
  assert.equal(saved.guided_url,page.url())
  const design=saved.shared.design
  assert.equal(design.values.heat_source_power_w,70)
  const image=await call('workbench_read_geometry_annotation',{...route,annotation_id:design.sketch_id})
  assert.equal(image.images,2)
  assert.equal(image.packet.annotation_document.marks.length,1)
  design.values.inlet_temperature_k=297.15
  const result=await call('workbench_stage_plan_change',{...route,expected_revision:saved.case_revision,
    request_id:crypto.randomUUID(),plan_revision:saved.plan.revision,draft_revision:saved.shared.revision,
    summary:'进风 24 °C',sections:{design:JSON.stringify(design)}})
  assert.equal(result.status,'pending')
  await page.getByRole('button',{name:/Codex 建议/}).click()
  await page.getByRole('button',{name:/预览 · 进风/}).click()
  await expect(id('plan-diff')).toContainText('297.15')
  await page.getByRole('button',{name:'确认保存方案'}).click()
  await click('plan-step-4')
  await click('prepare-foam')
  await expect(id('foam-diff')).toContainText('297.15')
  assert.deepEqual(await fields(),original)
  await click('confirm-foam')
  await expect(page.getByText('已写入原生输入，未划网格或启动求解。')).toBeVisible()
  const [air,solid]=await fields()
  assert.match(air,/uniform 297\.15;/)
  assert.match(solid,/Q 70(?:\.0)?;/)
  await page.reload()
  await id('plan-picture').first().waitFor()
  await click('prepare-foam')
  await expect(id('foam-diff')).toContainText('与现有配置一致')
  assert.deepEqual(errors,[])
  console.log('Passed isolated Project plan, sketch, approval, MCP proposal and confirmed 70 W / 297.15 K inputs.')

  // A fresh page can turn a reviewed plan into one working copy without a model.
  const flowPage=await context.newPage()
  flowPage.setDefaultTimeout(12000)
  flowPage.on('pageerror',e=>errors.push(e.message))
  const select=k=>flowPage.getByTestId(k)
  await flowPage.goto(url)
  await select('start-project-plan').click()
  await select('channel-records').locator('summary').click()
  await select('sample-DP1').click()
  await select('adopt-brief').click()
  if(await select('open-plan-review').isVisible())await select('open-plan-review').click()
  const sent=flowPage.waitForRequest(req=>req.url().endsWith('/project-drafts/confirm'))
  await select('confirm-brief').click()
  const version=(await sent).postDataJSON()
  await select('prepare-confirmed-plan').click()
  await expect(select('plan-transfer')).toContainText('0.015 m/s')
  await select('confirmed-case-name').fill('reviewed_channel')
  await select('create-confirmed-case').click()
  const tab=context.waitForEvent('page')
  await select('open-prepared-case').click()
  const copy=await tab
  const field=k=>copy.getByTestId(k)
  await field('apply-confirmed-plan').click()
  await field('plan-step-2').click()
  await expect(field('channel-speed')).toContainText('0.015 m/s')
  await copy.getByRole('button',{name:'核对方案',exact:true}).click()
  await copy.getByRole('button',{name:'确认保存方案',exact:true}).click()
  await field('plan-step-4').click()
  await field('prepare-foam').click()
  await expect(field('foam-diff')).toContainText('0.015')
  await field('confirm-foam').click()
  await expect(field('foam-diff')).toHaveCount(0)
  await copy.reload()
  await field('plan-step-2').click()
  await expect(field('channel-speed')).toContainText('0.015 m/s')
  await assert.rejects(readFile(path.join(cases,'reviewed_channel/system/controlDict')), {code:'ENOENT'})

  // Supersede the version after review using a separate tab. The earlier offer must stop.
  const second=await context.newPage()
  await second.goto(url+'?plan=tutorials&saved_plan='+version.plan_id)
  await second.getByTestId('prepare-confirmed-plan').click()
  const stale=second.getByTestId('confirmed-case-name')
  await stale.fill('stale_copy')
  const code=await flowPage.evaluate(async v=>{
    v.expected_version=1
    v.request_id=crypto.randomUUID()
    v.plan.parameters.find(p=>p.id==='flow_m3_s').value=0.48
    return (await fetch('/api/codex-bridge/project-drafts/confirm',{
      method:'POST', headers:{'X-Workbench-UI':'1','Content-Type':'application/json'}, body:JSON.stringify(v)
    })).status
  },version)
  assert.equal(code,200)
  await second.getByTestId('create-confirmed-case').click()
  await expect(second.getByTestId('plan-transfer')).toContainText('检测到更新')
  await assert.rejects(readFile(path.join(cases,'stale_copy/.prepfoam_configuration.json')),{code:'ENOENT'})
  assert.deepEqual(errors,[])
  console.log('Passed: DP1 independent copy, explicit adoption, file diff, reopen and cross-tab version guard.')
} finally {
  await client.close().catch(()=>{})
  await browser?.close()
  if(site)await new Promise(done=>site.httpServer.close(done))
  if(child?.pid && child.exitCode===null && !child.signalCode){
    const exit=once(child,'exit')
    child.kill()
    await exit
  }
  await rm(home,{recursive:true,force:true})
}

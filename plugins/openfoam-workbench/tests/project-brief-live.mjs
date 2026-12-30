/** Disposable browser → packaged MCP transport → pre-Case review.
 * Run with the backend Python on PATH and a built frontend. No user profile or live service.
 */
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { mkdir, readdir, mkdtemp, readFile, realpath, rm } from 'node:fs/promises'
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
  assert.ok(!r.isError, name+' failed: '+(r.isError?r.content[0].text:''))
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
  await context.addInitScript(()=>localStorage.setItem('ofw:ui-language:v1','zh-CN'))
  const page=await context.newPage()
  const errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  const id=k=>page.getByTestId(k)
  const click=k=>id(k).click()
  const plan=process.env.OFW_TEST_PLAN?JSON.parse(await readFile(process.env.OFW_TEST_PLAN,'utf8')):{
    title:'二维剖面',dimension:'2D',
    parameters:[{id:'chord',label:'弦长',unit:'m',value:1,group:'geometry'},
      {id:'alpha',label:'攻角',unit:'°',value:5,group:'flow'},
      {id:'velocity',label:'来流速度',unit:'m/s',value:30,group:'flow'}],
    section:{label:'三角形',points:[[0,0],[1,.1],[1,0]],length:'chord',speed:'velocity',direction_deg:'alpha'},
    boundaries:[],targets:[],questions:['材料？'],next_step:'确认工况。',
  }
  const brief=process.env.OFW_TEST_BRIEF?await readFile(process.env.OFW_TEST_BRIEF,'utf8'):'研究二维剖面绕流'
  page.setDefaultTimeout(7500)
  await page.addInitScript(()=>{
    Object.defineProperty(document,'oai',{value:{annotation:{request:(element,ctx)=>{
      window.sent=ctx.metadata;return {accepted:true}
    }}}})
  })
  await page.goto(url+'?plan=tutorials')
  const initialFiles=await readdir(cases)
  const describe=page.locator('.new>textarea')
  await expect(id('project-tutorials')).toBeVisible()
  await describe.fill(brief)
  await expect(id('suggest-lesson')).toHaveCount(0)
  await expect(id('project-tutorials')).toHaveCount(0)
  const share=async()=>{
    const done=page.waitForResponse(r=>r.url().endsWith('/project-drafts/share'))
    await click('ask-brief')
    assert.equal((await done).status(),200)
    const {workspace_id,page_id,browser_origin}=await page.evaluate(()=>window.sent)
    return {workspace_id,page_id,browser_origin}
  }
  const route=await share()
  await expect(id('draft-plan')).toHaveCount(0)
  await client.connect(new StdioClientTransport({command:process.execPath,args:[server],
    env:{...env,OFW_CLIENT_HOME:path.join(home,'client')},stderr:'pipe'}))
  const setup=await call('workbench_setup',{action:'connect',mode:'local',backend_port:backend,frontend_port:web})
  assert.equal(setup.state,'authorization_pending')
  const auth=await page.request.post(url+'api/codex-bridge/approve',{headers:{'X-Workbench-UI':'1'},data:{code:setup.code}})
  assert.equal(auth.status(),200)
  assert.equal((await call('workbench_status')).state,'connected')
  const read='workbench_read_project_draft',stage='workbench_stage_project_draft'
  async function denied(name,args) {
    const response=await client.callTool({name,arguments:args})
    assert.equal(response.isError,true)
  }
  await denied(read,{...route,browser_origin:'http://127.0.0.1:1'})
  await denied(read,{...route,workspace_id:crypto.randomUUID()})
  const first=await call(read,route)
  assert.equal(first.brief,brief)
  const another=await context.newPage()
  await another.goto(url+'?plan=tutorials')
  await another.locator('.new>textarea').fill(brief)
  const target={...route,revision:first.revision,plan}
  assert.equal((await call(stage,target)).status,'awaiting_review')
  await expect(id('draft-plan')).toBeVisible()
  await expect(id('project-tutorials')).toHaveCount(0)
  await expect(page.getByText('浏览其他教程',{exact:true})).toHaveCount(0)
  await expect(another.getByTestId('draft-plan')).not.toBeVisible()
  await denied(stage,target)
  const adopt=async()=>{
    const ok=page.waitForResponse(r=>r.url().endsWith('/project-drafts/share'))
    await click('adopt-brief');assert.equal((await ok).status(),200)
  }
  await adopt()
  await denied(stage,target)
  console.log('Verified live MCP / browser round trip, target isolation and stale reply rejection. Host gesture stubbed.')
  const change=async(edit)=>{
    const data=await call(read,route)
    assert.equal(data.pending_review,false)
    edit(data.plan)
    await call(stage,{...route,revision:data.revision,plan:data.plan})
    await expect(id('draft-changes')).toBeVisible()
  }
  await change(p=>p.next_step='C · 科研方向，先核对模型假设与实验对照。')
  await expect(id('draft-changes')).toContainText('科研方向')
  await adopt()
  await change(p=>p.parameters.find(v=>v.id==='velocity').value=32)
  await expect(id('draft-changes').locator('div')).toHaveCount(1)
  await expect(id('draft-changes')).toContainText('来流速度 · 30 m/s → 32 m/s')
  if(process.env.OFW_EVIDENCE)await page.screenshot({path:path.join(process.env.OFW_EVIDENCE,'changes.png'),fullPage:true})
  await click('dismiss-brief')
  await expect(id('param-velocity')).toHaveValue('30')
  const route2=await share()
  const second=await call(read,route2)
  const curve=await id('draft-profile').getAttribute('points')
  const done=page.waitForResponse(r=>r.url().endsWith('/project-drafts/close'))
  await id('param-chord').fill('0.75')
  await done
  await denied(stage,{...route2,revision:second.revision,plan})
  assert.notEqual(curve,await id('draft-profile').getAttribute('points'))
  await id('param-alpha').fill('7')
  await expect(id('draft-direction')).toHaveAttribute('transform',/rotate\(-7\)/)
  await page.reload()
  await expect(id('param-chord')).toHaveValue('0.75')
  await expect(id('param-alpha')).toHaveValue('7')
  await expect(id('project-tutorials')).toHaveCount(0)
  await page.setViewportSize({width:390,height:780})
  assert.equal(await page.evaluate(()=>document.querySelector('.planner').scrollWidth<=document.querySelector('.planner').clientWidth+1),true)
  await another.getByTestId('ask-brief').click()
  await expect(another.getByTestId('draft-status')).toContainText('未连接批注')
  await another.getByRole('button',{name:'停止接收'}).click()
  await another.getByTestId('import-draft').click()
  await another.getByTestId('draft-json').fill(JSON.stringify(plan))
  await another.getByTestId('review-json').click()
  await another.getByTestId('adopt-brief').click()
  await expect(another.getByTestId('param-chord')).toHaveValue('1')
  if(process.env.OFW_EVIDENCE)await another.screenshot({path:path.join(process.env.OFW_EVIDENCE,'section.png'),fullPage:true})
  assert.deepEqual((await readdir(cases)).filter(k=>k!=='.prepfoam'),initialFiles.filter(k=>k!=='.prepfoam'))
  assert.deepEqual(errors,[])
  console.log('Passed: research direction, single value, cancel, manual override, reload, 390px, JSON fallback. No cases.')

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

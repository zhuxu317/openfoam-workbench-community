import { createInterface } from "node:readline/promises"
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
  await client.connect(new StdioClientTransport({command:process.execPath,args:[server],
    env:{...env,OFW_CLIENT_HOME:path.join(home,'client')},stderr:'pipe'}))
  const setup=await call('workbench_setup',{action:'connect',mode:'local',backend_port:backend,frontend_port:web})
  assert.equal(setup.state,'authorization_pending')
  const auth=await page.request.post(url+'api/codex-bridge/approve',{headers:{'X-Workbench-UI':'1'},data:{code:setup.code}})
  assert.equal(auth.status(),200)
  assert.equal((await call('workbench_status')).state,'connected')
  const input=createInterface({input:process.stdin,output:process.stdout})
  await page.goto(url+'?plan=tutorials')
  await page.locator('.new>textarea').fill(brief)
  const opened=page.waitForResponse(r=>r.url().endsWith('/project-drafts/share'))
  await click('ask-brief')
  assert.equal((await opened).status(),200)
  const handoff=await page.locator('.brief details textarea').inputValue()
  console.log('Host state',await id('draft-status').innerText())
  const {page_id,browser_origin,workspace_id}=JSON.parse(handoff.split('\n').find(line=>line.startsWith('{')))
  const address={page_id,browser_origin,workspace_id}
  for(let n=0;n<3;n++){
    const {revision,brief:question,plan:prior}=await call('workbench_read_project_draft',address)
    console.log('MCP read',JSON.stringify({question,revision,prior:prior?.parameters,next:prior?.next_step}))
    const change=JSON.parse(await input.question('Provide proposal JSON or updates relative to the reviewed Plan > '))
    const suggestion=prior||plan
    if(change.params)for(const [id,value] of Object.entries(change.params))suggestion.parameters.find(p=>p.id===id).value=value
    if(change.next_step)suggestion.next_step=change.next_step
    if(change.useCurrentProposal!==true)throw Error('unconfirmed')
    console.log('MCP stage',await call('workbench_stage_project_draft',{...address,revision,plan:suggestion}))
    await id('adopt-brief').waitFor()
    await page.screenshot({path:path.join(process.env.OFW_EVIDENCE,'dialog'+n+'.png'),fullPage:true})
    console.log('Browser review',await id('draft-status').innerText(),n>0?await id('draft-changes').innerText():'initial proposal')
    if(n<2){
      const done=page.waitForResponse(r=>r.url().endsWith('/project-drafts/share'))
      await click('adopt-brief');assert.equal((await done).status(),200)
    }
  }
  input.close()
  console.log('Network checks',errors,await readdir(cases))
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

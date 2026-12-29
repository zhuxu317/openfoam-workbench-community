import assert from 'node:assert/strict'
import { promises as fs } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

import { BackendClient } from '../dist/src/backendClient.js'


const extensionRoot = path.dirname(path.dirname(fileURLToPath(import.meta.url)))
const projectRoot = path.dirname(extensionRoot)
const casePath = process.env.PREPFOAM_SMOKE_CASE || path.join(
  projectRoot,
  'data/tutorial_regression/20260802/incompressible_simplefoam_pitzdailyexptinlet',
)
const outputLines = []
const cases = {
  selectedCase: casePath,
  beginApiMutation() {},
  endApiMutation() {},
}
const output = { appendLine: (line) => outputLines.push(line) }
const client = new BackendClient(cases, output)
const messages = []

async function bridge(request) {
  const start = messages.length
  await client.proxy({ type: 'prepfoam:api-request', ...request }, async (message) => {
    messages.push(message)
    return true
  })
  const response = messages.slice(start).find((message) => message.type === 'prepfoam:api-response')
  assert.ok(response, `bridge did not emit a response for ${request.id}`)
  assert.equal(response.error, undefined, response.error)
  return response
}

const response = await bridge({
  id: 'integration-load-case',
  method: 'POST',
  url: '/api/case/load',
  headers: { 'content-type': 'application/json' },
  body: { kind: 'text', value: JSON.stringify({ case_path: casePath }) },
})

assert.equal(response.status, 200, JSON.stringify(response.data))
assert.equal(response.data.case_path, casePath)
assert.equal(response.id, 'integration-load-case')
assert.ok(messages.some((message) => message.type === 'prepfoam:api-progress' && message.phase === 'done'))

const temporaryRoot = await fs.mkdtemp(path.join(os.tmpdir(), 'prepfoam-vscode-workspace-'))
try {
  const temporaryCase = path.join(temporaryRoot, 'direct_case')
  await Promise.all(['constant', 'system'].map((name) => fs.mkdir(path.join(temporaryCase, name), { recursive: true })))
  await Promise.all(['controlDict', 'fvSchemes', 'fvSolution'].map((name) => (
    fs.copyFile(path.join(casePath, 'system', name), path.join(temporaryCase, 'system', name))
  )))
  cases.selectedCase = temporaryCase

  const rootOnlyLoad = await bridge({
    id: 'integration-load-without-zero',
    method: 'POST',
    url: '/api/case/load',
    headers: { 'content-type': 'application/json' },
    body: { kind: 'json', value: { case_path: temporaryCase } },
  })
  assert.equal(rootOnlyLoad.status, 200, JSON.stringify(rootOnlyLoad.data))
  assert.equal(rootOnlyLoad.data.workflow_patch.caseStatus.has_mesh, false)

  const staticResponse = await bridge({
    id: 'integration-static-file',
    method: 'GET',
    url: '/api/results/workspace-static/system/controlDict',
    responseType: 'arraybuffer',
    body: { kind: 'none' },
  })
  assert.equal(staticResponse.status, 200)
  assert.ok(Buffer.from(staticResponse.data, 'base64').toString().includes('FoamFile'))

  const readResponse = await bridge({
    id: 'integration-read-source',
    method: 'POST',
    url: '/api/solver/source/read',
    headers: { 'content-type': 'application/json' },
    body: {
      kind: 'json',
      value: { case_path: temporaryCase, name: 'controlDict', application: 'simpleFoam' },
    },
  })
  assert.equal(readResponse.status, 200, JSON.stringify(readResponse.data))
  const updatedContent = `${readResponse.data.content}\n`
  const writeResponse = await bridge({
    id: 'integration-write-source',
    method: 'POST',
    url: '/api/solver/source/write',
    headers: { 'content-type': 'application/json' },
    body: {
      kind: 'json',
      value: {
        case_path: temporaryCase,
        name: 'controlDict',
        application: 'simpleFoam',
        content: updatedContent,
        revision: readResponse.data.revision,
      },
    },
  })
  assert.equal(writeResponse.status, 200, JSON.stringify(writeResponse.data))
  assert.equal(await fs.readFile(path.join(temporaryCase, 'system', 'controlDict'), 'utf8'), updatedContent)

  const invalidHeader = await fetch(`${client.backendUrl}/health`, {
    headers: { 'X-PrepFoam-Case-Root': '/etc' },
  })
  assert.equal(invalidHeader.status, 400)
} finally {
  client.dispose()
  await fs.rm(temporaryRoot, { recursive: true, force: true })
}

process.stdout.write(`Webview message bridge loaded ${response.data.case_name}, accepted a case without 0/, served an asset, and wrote controlDict through real FastAPI\n`)

process.env.PREPFOAM_SMOKE_BACKEND_URL = 'http://127.0.0.1:1'
const offlineClient = new BackendClient({ selectedCase: undefined }, output)
assert.equal(await offlineClient.checkHealth(false), false)
assert.equal(offlineClient.status, 'offline')
offlineClient.dispose()
delete process.env.PREPFOAM_SMOKE_BACKEND_URL
process.stdout.write('Backend-offline state produced a diagnostic status without starting a service\n')

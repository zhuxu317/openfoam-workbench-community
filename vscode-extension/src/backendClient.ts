import { promisify } from 'node:util'
import { gzip } from 'node:zlib'
import * as vscode from 'vscode'

import {
  apiPathAndQuery,
  assertSelectedCaseName,
  assertSelectedCasePath,
  withCasePath,
} from './security'
import type {
  ApiBody,
  ApiRequestMessage,
  BackendStatus,
  CreationTemplate,
} from './types'
import type { CaseManager } from './caseManager'


type PostMessage = (message: unknown) => Thenable<boolean>

const ALLOWED_WEBVIEW_HEADERS = new Set([
  'accept',
  'content-type',
  'x-llm-provider',
  'x-llm-model',
  'x-llm-reasoning',
  'x-llm-fast',
])
const COMPRESSED_JSON_THRESHOLD = 256 * 1024
const gzipAsync = promisify(gzip)


export class BackendClient implements vscode.Disposable {
  private readonly statusEmitter = new vscode.EventEmitter<BackendStatus>()
  private readonly controllers = new Map<string, AbortController>()
  private healthTimer: NodeJS.Timeout | undefined
  status: BackendStatus = 'checking'

  readonly onDidChangeStatus = this.statusEmitter.event

  constructor(
    private readonly cases: CaseManager,
    private readonly output: vscode.OutputChannel,
  ) {}

  get backendUrl(): string {
    return vscode.workspace.getConfiguration('prepfoam').get<string>(
      'backendUrl',
      'http://127.0.0.1:8000',
    ).replace(/\/+$/, '')
  }

  startHealthPolling(): void {
    void this.checkHealth()
    this.healthTimer = setInterval(() => void this.checkHealth(false), 15_000)
  }

  async checkHealth(showError = true): Promise<boolean> {
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), 5_000)
    try {
      const response = await fetch(`${this.backendUrl}/health`, { signal: controller.signal })
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      this.setStatus('online')
      return true
    } catch (error) {
      this.setStatus('offline')
      const message = `prepFOAM backend is unavailable at ${this.backendUrl}: ${errorMessage(error)}`
      this.output.appendLine(message)
      if (showError) {
        const action = await vscode.window.showErrorMessage(message, 'Open Settings', 'Start Backend')
        if (action === 'Open Settings') {
          await vscode.commands.executeCommand('workbench.action.openSettings', 'prepfoam.backendUrl')
        } else if (action === 'Start Backend') {
          await vscode.commands.executeCommand('prepfoam.startBackend')
        }
      }
      return false
    } finally {
      clearTimeout(timer)
    }
  }

  cancel(requestId: string): void {
    this.controllers.get(requestId)?.abort()
  }

  async loadSelectedCase(): Promise<Record<string, unknown>> {
    const casePath = this.cases.requireSelectedCase()
    const response = await fetch(`${this.backendUrl}/case/load`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-PrepFoam-Case-Root': encodeURIComponent(casePath),
        'X-PrepFoam-Workspace-Trusted': String(vscode.workspace.isTrusted),
      },
      body: JSON.stringify({ case_path: casePath }),
      signal: AbortSignal.timeout(30_000),
    })
    if (!response.ok) throw new Error(await responseError(response))
    return await response.json() as Record<string, unknown>
  }

  async listCreationTemplates(): Promise<CreationTemplate[]> {
    const response = await fetch(`${this.backendUrl}/geometry/templates`, {
      signal: AbortSignal.timeout(5_000),
    })
    if (!response.ok) throw new Error(await responseError(response))
    const payload = await response.json() as { templates?: Array<Record<string, unknown>> }
    return (payload.templates || [])
      .filter((item) => ['openfoam_tutorial', 'openfoam_tutorial_source'].includes(String(item.kind)) && typeof item.case_path === 'string')
      .map((item) => ({
        key: String(item.key || ''),
        name: String(item.name || item.key || 'OpenFOAM template'),
        category: String(item.category || ''),
        solver: String(item.solver || ''),
        casePath: String(item.case_path),
        kind: String(item.kind),
      }))
  }

  async ensureCodexSession(): Promise<Record<string, unknown>> {
    return this.selectedCaseRequest('/agent/session', {})
  }

  async codexTerminalLaunch(): Promise<{
    case_path: string
    recovered: boolean
    argv: string[]
  }> {
    const response = await this.selectedCaseRequest('/agent/terminal-launch', {})
    if (!Array.isArray(response.argv) || response.argv.some((item) => typeof item !== 'string')) {
      throw new Error('Backend returned an invalid Codex terminal launch descriptor')
    }
    return response as {
      case_path: string
      recovered: boolean
      argv: string[]
    }
  }

  async recordFileEvents(change: {
    casePath: string
    paths: string[]
    changes?: Array<{ path: string; kind: string }>
    origin: string
  }): Promise<Record<string, unknown>> {
    if (change.casePath !== this.cases.requireSelectedCase()) {
      throw new Error('File event does not belong to the selected Case')
    }
    return this.selectedCaseRequest('/agent/file-events', {
      origin: change.origin === 'external' ? 'vscode-watcher' : change.origin,
      changes: change.changes || change.paths.map((filePath) => ({
        path: filePath,
        kind: 'changed',
      })),
    })
  }

  async proxy(message: ApiRequestMessage, postMessage: PostMessage): Promise<void> {
    const started = Date.now()
    let mutation = false
    const progress = (phase: string, detail = '') => postMessage({
      type: 'prepfoam:api-progress',
      id: message.id,
      phase,
      detail,
      elapsedMs: Date.now() - started,
    })
    try {
      const casePath = this.cases.selectedCase
      const parsed = apiPathAndQuery(message.url)
      const pathname = parsed.pathname
      const url = new URL(`${this.backendUrl}${pathname}${parsed.search}`)
      if (casePath) assertSelectedCasePath(url.searchParams.get('case_path'), casePath)
      if (casePath) assertSelectedCaseName(url.searchParams.get('case_name'), casePath)
      if (casePath) assertSelectedCasePath(message.params?.case_path, casePath)
      if (casePath) assertSelectedCaseName(message.params?.case_name, casePath)
      appendParams(url, message.params)

      const method = String(message.method || 'GET').toUpperCase()
      mutation = !['GET', 'HEAD', 'OPTIONS'].includes(method)
      if (mutation) this.cases.beginApiMutation()

      const headers = filteredHeaders(message.headers)
      if (casePath) headers.set('X-PrepFoam-Case-Root', encodeURIComponent(casePath))
      if (casePath) headers.set('X-PrepFoam-Workspace-Trusted', String(vscode.workspace.isTrusted))
      const body = await requestBody(message.body, headers, casePath, pathname)
      const controller = new AbortController()
      this.controllers.set(message.id, controller)
      const timeout = Math.min(Math.max(Number(message.timeout || 0), 0), 3_600_000)
      const timeoutHandle = timeout > 0 ? setTimeout(() => controller.abort(), timeout) : undefined

      await progress('running', `${method} ${pathname}`)
      this.output.appendLine(`[api] ${method} ${pathname}`)
      let response: Response
      try {
        response = await fetch(url, { method, headers, body, signal: controller.signal })
      } finally {
        if (timeoutHandle) clearTimeout(timeoutHandle)
        this.controllers.delete(message.id)
      }

      const responseHeaders = Object.fromEntries(response.headers.entries())
      const wantsBinary = ['arraybuffer', 'blob'].includes(message.responseType || '')
      const contentType = response.headers.get('content-type') || ''
      let data: unknown
      let encoding: 'json' | 'text' | 'base64' | 'gzip-base64-json'
      if (wantsBinary || (!contentType.includes('json') && !contentType.startsWith('text/'))) {
        data = Buffer.from(await response.arrayBuffer()).toString('base64')
        encoding = 'base64'
      } else if (contentType.includes('json')) {
        const encoded = await encodeJsonForWebview(await response.json())
        data = encoded.data
        encoding = encoded.encoding
      } else {
        data = await response.text()
        encoding = 'text'
      }

      await postMessage({
        type: 'prepfoam:api-response',
        id: message.id,
        caseScope: message.caseScope,
        status: response.status,
        statusText: response.statusText,
        headers: responseHeaders,
        data,
        encoding,
        message: response.ok ? '' : response.statusText,
      })
      await progress(response.ok ? 'done' : 'failed', `HTTP ${response.status}`)
      this.output.appendLine(`[api] ${response.status} ${method} ${pathname} · ${Date.now() - started} ms`)
    } catch (error) {
      const detail = errorMessage(error)
      await postMessage({ type: 'prepfoam:api-response', id: message.id, caseScope: message.caseScope, error: detail })
      await progress('failed', detail)
      this.output.appendLine(`[api] failed ${message.method} ${message.url} · ${detail}`)
    } finally {
      if (mutation) this.cases.endApiMutation()
    }
  }

  dispose(): void {
    if (this.healthTimer) clearInterval(this.healthTimer)
    for (const controller of this.controllers.values()) controller.abort()
    this.controllers.clear()
    this.statusEmitter.dispose()
  }

  private async selectedCaseRequest(
    pathname: string,
    body: Record<string, unknown>,
  ): Promise<Record<string, unknown>> {
    const casePath = this.cases.requireSelectedCase()
    const response = await fetch(this.backendUrl + pathname, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-PrepFoam-Case-Root': encodeURIComponent(casePath),
        'X-PrepFoam-Workspace-Trusted': String(vscode.workspace.isTrusted),
      },
      body: JSON.stringify({ ...body, case_path: casePath }),
      signal: AbortSignal.timeout(60_000),
    })
    if (!response.ok) throw new Error(await responseError(response))
    return await response.json() as Record<string, unknown>
  }

  private setStatus(status: BackendStatus): void {
    if (this.status === status) return
    this.status = status
    this.statusEmitter.fire(status)
  }
}


export async function encodeJsonForWebview(value: unknown): Promise<{
  data: unknown
  encoding: 'json' | 'gzip-base64-json'
}> {
  const serialized = JSON.stringify(value)
  if (Buffer.byteLength(serialized) < COMPRESSED_JSON_THRESHOLD) {
    return { data: value, encoding: 'json' }
  }
  return {
    data: (await gzipAsync(Buffer.from(serialized))).toString('base64'),
    encoding: 'gzip-base64-json',
  }
}


function filteredHeaders(input: Record<string, unknown> | undefined): Headers {
  const headers = new Headers()
  for (const [rawName, rawValue] of Object.entries(input || {})) {
    const name = rawName.toLowerCase()
    if (!ALLOWED_WEBVIEW_HEADERS.has(name) || rawValue == null) continue
    headers.set(name, String(rawValue))
  }
  return headers
}


async function requestBody(
  body: ApiBody | undefined,
  headers: Headers,
  casePath: string | undefined,
  pathname: string,
): Promise<BodyInit | undefined> {
  if (!body || body.kind === 'none') return undefined
  if (body.kind === 'form-data') {
    const form = new FormData()
    let hasCasePath = false
    for (const entry of body.entries || []) {
      if (entry.name === 'case_path') {
        hasCasePath = true
        if (casePath) assertSelectedCasePath(entry.value, casePath)
      }
      if (entry.name === 'case_name' && casePath) assertSelectedCaseName(entry.value, casePath)
      if (entry.kind === 'file') {
        const bytes = Buffer.from(entry.data || '', 'base64')
        form.append(
          entry.name,
          new Blob([bytes], { type: entry.contentType || 'application/octet-stream' }),
          entry.filename || 'upload.bin',
        )
      } else {
        form.append(entry.name, entry.value || '')
      }
    }
    if (casePath && pathname.startsWith('/openscad/') && !hasCasePath) {
      form.append('case_path', casePath)
    }
    headers.delete('content-type')
    return form
  }
  if (body.kind === 'base64') return Buffer.from(body.data || '', 'base64')

  let value = body.kind === 'json' ? body.value : body.value
  const contentType = headers.get('content-type') || ''
  if (body.kind === 'text' && contentType.includes('application/json')) {
    try {
      value = JSON.parse(String(body.value || '{}'))
    } catch {
      return String(body.value || '')
    }
  }
  if (casePath && value && typeof value === 'object' && !Array.isArray(value)) {
    const record = value as Record<string, unknown>
    assertSelectedCasePath(record.case_path, casePath)
    assertSelectedCaseName(record.case_name, casePath)
  }
  if (casePath && pathname.startsWith('/openscad/')) value = withCasePath(value, casePath)
  if (typeof value === 'string') return value
  if (!headers.has('content-type')) headers.set('content-type', 'application/json')
  return JSON.stringify(value)
}


function appendParams(url: URL, params: Record<string, unknown> | null | undefined): void {
  for (const [name, value] of Object.entries(params || {})) {
    if (value == null) continue
    if (Array.isArray(value)) {
      for (const item of value) url.searchParams.append(name, String(item))
    } else if (typeof value === 'object') {
      url.searchParams.set(name, JSON.stringify(value))
    } else {
      url.searchParams.set(name, String(value))
    }
  }
}


function errorMessage(error: unknown): string {
  if (error instanceof Error) return error.message
  return String(error)
}


async function responseError(response: Response): Promise<string> {
  try {
    const payload = await response.json() as { detail?: unknown }
    return typeof payload.detail === 'string'
      ? payload.detail
      : `FastAPI request failed with HTTP ${response.status}`
  } catch {
    return `FastAPI request failed with HTTP ${response.status}`
  }
}

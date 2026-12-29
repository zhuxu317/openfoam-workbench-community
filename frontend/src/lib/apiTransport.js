import axios from 'axios'


let vscodeApi = null
try {
  if (typeof acquireVsCodeApi === 'function') vscodeApi = acquireVsCodeApi()
} catch {}

export const isVsCodeMode = Boolean(vscodeApi)

const pending = new Map()
const hostListeners = new Set()
let requestCounter = 0
let activeCaseScope = { generation: 0, caseKey: '' }


export function setApiRequestScope(scope = {}) {
  activeCaseScope = {
    generation: Number(scope.generation) || 0,
    caseKey: String(scope.caseKey || ''),
  }
  for (const entry of [...pending.values()]) {
    if (
      entry.scope.generation !== activeCaseScope.generation
      || entry.scope.caseKey !== activeCaseScope.caseKey
    ) entry.cancel('Case changed while the request was running')
  }
}


function nextRequestId() {
  requestCounter += 1
  return `webview-${Date.now()}-${requestCounter}`
}


function headersObject(headers) {
  if (!headers) return {}
  if (typeof headers.toJSON === 'function') return headers.toJSON()
  if (headers instanceof Headers) return Object.fromEntries(headers.entries())
  return { ...headers }
}


function bytesToBase64(buffer) {
  const bytes = new Uint8Array(buffer)
  const chunk = 0x8000
  let binary = ''
  for (let offset = 0; offset < bytes.length; offset += chunk) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + chunk))
  }
  return btoa(binary)
}


function base64ToArrayBuffer(encoded) {
  const binary = atob(encoded || '')
  const bytes = new Uint8Array(binary.length)
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index)
  return bytes.buffer
}


async function serializeBody(body) {
  if (body == null) return { kind: 'none' }
  if (body instanceof FormData) {
    const entries = []
    for (const [name, value] of body.entries()) {
      if (value instanceof Blob) {
        entries.push({
          name,
          kind: 'file',
          filename: value.name || 'upload.bin',
          contentType: value.type || 'application/octet-stream',
          data: bytesToBase64(await value.arrayBuffer()),
        })
      } else {
        entries.push({ name, kind: 'text', value: String(value) })
      }
    }
    return { kind: 'form-data', entries }
  }
  if (body instanceof ArrayBuffer || ArrayBuffer.isView(body)) {
    const buffer = body instanceof ArrayBuffer
      ? body
      : body.buffer.slice(body.byteOffset, body.byteOffset + body.byteLength)
    return { kind: 'base64', data: bytesToBase64(buffer) }
  }
  if (typeof body === 'string') return { kind: 'text', value: body }
  return { kind: 'json', value: body }
}


async function gunzipJson(encoded) {
  if (typeof DecompressionStream !== 'function') {
    throw new Error('This VS Code Webview cannot decode compressed prepFOAM geometry data. Update VS Code and reload the window.')
  }
  const compressed = base64ToArrayBuffer(encoded)
  const stream = new Blob([compressed]).stream().pipeThrough(new DecompressionStream('gzip'))
  return JSON.parse(await new Response(stream).text())
}


async function decodeResponse(payload, responseType = '') {
  if (payload.encoding === 'gzip-base64-json') return gunzipJson(payload.data)
  if (payload.encoding !== 'base64') return payload.data
  const buffer = base64ToArrayBuffer(payload.data)
  if (responseType === 'blob') {
    return new Blob([buffer], {
      type: payload.headers?.['content-type'] || 'application/octet-stream',
    })
  }
  if (responseType === 'text') return new TextDecoder().decode(buffer)
  return buffer
}


function hostRequest(request, signal) {
  if (!vscodeApi) throw new Error('VS Code API transport is unavailable')
  return new Promise((resolve, reject) => {
    const requestScope = { ...activeCaseScope }
    const abort = (message = 'Request cancelled') => {
      pending.delete(request.id)
      vscodeApi.postMessage({ type: 'prepfoam:api-cancel', id: request.id })
      reject(new axios.CanceledError(message))
    }
    if (signal?.aborted) {
      abort()
      return
    }
    signal?.addEventListener('abort', abort, { once: true })
    pending.set(request.id, {
      scope: requestScope,
      cancel: abort,
      resolve: (value) => {
        signal?.removeEventListener('abort', abort)
        resolve(value)
      },
      reject: (error) => {
        signal?.removeEventListener('abort', abort)
        reject(error)
      },
    })
    vscodeApi.postMessage({ ...request, caseScope: requestScope })
  })
}


async function vscodeAxiosAdapter(config) {
  const id = nextRequestId()
  const payload = await hostRequest({
    type: 'prepfoam:api-request',
    id,
    method: String(config.method || 'get').toUpperCase(),
    url: config.url || '/',
    params: config.params || null,
    headers: headersObject(config.headers),
    body: await serializeBody(config.data),
    responseType: config.responseType || '',
    timeout: Number(config.timeout || 0),
  }, config.signal)

  const response = {
    data: await decodeResponse(payload, config.responseType),
    status: payload.status,
    statusText: payload.statusText || '',
    headers: payload.headers || {},
    config,
    request: null,
  }
  const validate = config.validateStatus || ((status) => status >= 200 && status < 300)
  if (!validate(response.status)) {
    throw new axios.AxiosError(
      payload.message || `Request failed with status code ${response.status}`,
      axios.AxiosError.ERR_BAD_RESPONSE,
      config,
      null,
      response,
    )
  }
  return response
}


export function configureApiTransport() {
  if (isVsCodeMode) axios.defaults.adapter = vscodeAxiosAdapter
}


export async function apiFetch(input, init = {}) {
  if (!isVsCodeMode) return fetch(input, init)
  const payload = await hostRequest({
    type: 'prepfoam:api-request',
    id: nextRequestId(),
    method: String(init.method || 'GET').toUpperCase(),
    url: typeof input === 'string' ? input : input.url,
    params: null,
    headers: headersObject(init.headers),
    body: await serializeBody(init.body),
    responseType: 'arraybuffer',
    timeout: Number(init.timeout || 0),
  }, init.signal)
  return new Response(base64ToArrayBuffer(payload.data), {
    status: payload.status,
    statusText: payload.statusText,
    headers: payload.headers,
  })
}


export function onHostMessage(listener) {
  hostListeners.add(listener)
  return () => hostListeners.delete(listener)
}


export function notifyHostReady() {
  vscodeApi?.postMessage({ type: 'prepfoam:ready' })
}


export function postHostMessage(message) {
  vscodeApi?.postMessage(message)
}


window.addEventListener('message', (event) => {
  const message = event.data || {}
  if (message.type === 'prepfoam:api-response') {
    const entry = pending.get(message.id)
    if (!entry) return
    pending.delete(message.id)
    if (
      entry.scope.generation !== activeCaseScope.generation
      || entry.scope.caseKey !== activeCaseScope.caseKey
    ) entry.reject(new axios.CanceledError('Ignored a response for an inactive case'))
    else if (message.error) entry.reject(new Error(message.error))
    else entry.resolve(message)
    return
  }
  if (message.type === 'prepfoam:api-progress') {
    window.dispatchEvent(new CustomEvent('prepfoam:api-progress', { detail: message }))
  }
  for (const listener of hostListeners) listener(message)
})

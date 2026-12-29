import axios from 'axios'
import { canonicalCasePath } from '../utils/caseScope.js'

const meshDataCache = new Map()
const vtkInventoryCache = new Map()
const meshPreviewCache = new Map()
const polyDataCache = new Map()
const caseEpochs = new Map()
const retiredPolyData = new Map()

function key(parts) {
  return parts.map((p) => String(p ?? '')).join('::')
}

function caseKey(casePath) { return canonicalCasePath(casePath) }
function caseEpoch(casePath) { return caseEpochs.get(caseKey(casePath)) || 0 }
export function getCaseAssetEpoch(casePath) { return caseEpoch(casePath) }
function scopedKey(kind, casePath, ...parts) { return key([kind, caseKey(casePath), ...parts]) }

export function activeResultIdentity(casePath) { return `active:${caseKey(casePath)}` }

// Replacing a VTK tree preserves the URLs of its snapshots. The inventory is
// keyed by raw Case path and region, while VTP readers use the result identity.
export function invalidateResultAssets(identity) {
  if (identity.startsWith('active:')) {
    const path = identity.slice('active:'.length)
    for (const entry of vtkInventoryCache.keys()) {
      if (entry.split('::')[1] === path) vtkInventoryCache.delete(entry)
    }
  }
  invalidateCaseAssets(identity)
}

export async function getGeometryMeshData(casePath, mode = 'smooth', signal) {
  const cacheKey = scopedKey('mesh-data', casePath, mode)
  const epoch = caseEpoch(casePath)
  if (meshDataCache.has(cacheKey)) return meshDataCache.get(cacheKey)
  const promise = axios.post('/api/geometry/mesh-data', {
    case_path: casePath,
    mode,
  }, { timeout: 60_000, signal }).then((res) => res.data)
  if (!signal) meshDataCache.set(cacheKey, promise)
  try {
    const data = await promise
    if (epoch === caseEpoch(casePath)) meshDataCache.set(cacheKey, data)
    return data
  } catch (err) {
    if (meshDataCache.get(cacheKey) === promise) meshDataCache.delete(cacheKey)
    throw err
  }
}

export async function getVtkInventory(casePath, force = false, region = null) {
  const cacheKey = scopedKey('vtk-inventory', casePath, region || 'auto')
  const epoch = caseEpoch(casePath)
  if (!force && vtkInventoryCache.has(cacheKey)) return vtkInventoryCache.get(cacheKey)
  const promise = axios.post('/api/results/vtk', {
    case_path: casePath,
    force,
    ...(region ? { region } : {}),
  }, { timeout: 240_000 }).then((res) => res.data)
  vtkInventoryCache.set(cacheKey, promise)
  try {
    const data = await promise
    if (epoch === caseEpoch(casePath) && vtkInventoryCache.get(cacheKey) === promise) {
      if (force) invalidateResultAssets(activeResultIdentity(casePath))
      vtkInventoryCache.set(cacheKey, data)
    }
    return data
  } catch (err) {
    if (vtkInventoryCache.get(cacheKey) === promise) vtkInventoryCache.delete(cacheKey)
    throw err
  }
}

export async function getMeshPreview(casePath, maxPointsPerPatch = 500_000, signal) {
  const cacheKey = scopedKey('mesh-preview-v8', casePath, maxPointsPerPatch)
  const epoch = caseEpoch(casePath)
  if (meshPreviewCache.has(cacheKey)) return meshPreviewCache.get(cacheKey)
  const promise = axios.post('/api/results/mesh_preview_cache', {
    case_path: casePath,
    max_points_per_patch: maxPointsPerPatch,
  }, { timeout: 900_000, signal }).then((res) => res.data)
  if (!signal) meshPreviewCache.set(cacheKey, promise)
  try {
    const data = await promise
    if (epoch === caseEpoch(casePath)) meshPreviewCache.set(cacheKey, data)
    return data
  } catch (err) {
    if (meshPreviewCache.get(cacheKey) === promise) meshPreviewCache.delete(cacheKey)
    throw err
  }
}

// Keep room for the case inventory and connection heartbeat on a single
// origin. A slot includes the bounded reconnect wait and the parser.
const MAX_VTP_READS = 4
let readingVtp = 0
const waitingVtp = []
const pendingBySignal = new WeakMap()

function scheduleVtp(start, signal) {
  if (signal?.aborted) return Promise.reject(new axios.CanceledError())
  return new Promise((resolve, reject) => {
    const run = () => {
      signal?.removeEventListener('abort', cancel)
      readingVtp++
      start().then(resolve, reject).finally(() => {
        readingVtp--
        waitingVtp.shift()?.()
      })
    }
    const cancel = () => {
      const index = waitingVtp.indexOf(run)
      if (index >= 0) waitingVtp.splice(index, 1)
      reject(new axios.CanceledError())
    }
    if (readingVtp < MAX_VTP_READS) run()
    else {
      waitingVtp.push(run)
      signal?.addEventListener('abort', cancel, { once:true })
    }
  })
}

export async function getCachedPolyData(url, casePath = '', signal) {
  if (signal?.aborted) throw new axios.CanceledError()
  const cacheKey = scopedKey('polydata', casePath, url)
  const epoch = caseEpoch(casePath)
  if (polyDataCache.has(cacheKey)) return polyDataCache.get(cacheKey)
  // A viewer and its prefetch share cancellation. Other viewers own their
  // own requests, so hiding one never cancels a different reader's load.
  if (signal && !pendingBySignal.has(signal)) pendingBySignal.set(signal, new Map())
  const pending = signal ? pendingBySignal.get(signal) : polyDataCache
  const id = signal ? key([cacheKey, epoch]) : cacheKey
  if (pending.has(id)) return pending.get(id)
  const current = () => epoch === caseEpoch(casePath)
  const guarded = scheduleVtp(async () => {
    if (!current()) return { stale: true }
    const data = await loadPolyData(url, signal, current)
    if (!current() || signal?.aborted) {
      disposePolyDataAsset(data)
      return { stale: true }
    }
    polyDataCache.set(cacheKey, data)
    return data
  }, signal).finally(() => {
    if (pending.get(id) === guarded) pending.delete(id)
  })
  pending.set(id, guarded)
  return guarded
}

function disposePolyDataAsset(asset) {
  try { asset?.reader?.delete?.() } catch {}
  try { asset?.polydata?.delete?.() } catch {}
}

// Only replay read-only, same-origin VTP assets. In particular a stalled
// transport must never repeat the POST that produced a VTK export.
function vtpRetryDelay(url, error) {
  if (typeof url !== 'string' || axios.isCancel(error) || error?.code === 'ERR_CANCELED' || error?.name === 'AbortError') return null
  const config = error?.config
  if (config?.method && config.method.toLowerCase() !== 'get') return null
  const origin = globalThis.location?.origin
  if (!origin && !url.startsWith('/api/results/')) return null
  try {
    const base = new URL(origin || 'http://localhost')
    const target = new URL(url, base)
    if (target.origin !== base.origin || target.username || target.password ||
        !/^\/api\/results\/(?:static|cache-static|workspace-static)\/.+\.vtp$/i.test(target.pathname)) return null
    for (const endpoint of [config?.baseURL, error?.request?.responseURL]) {
      if (endpoint && new URL(endpoint, base).origin !== base.origin) return null
    }
  } catch { return null }

  const status = error?.response?.status ?? error?.status
  if (status === 503) {
    const headers = error.response?.headers
    const delay = headers?.['retry-after'] ?? headers?.['Retry-After'] ?? headers?.get?.('retry-after') ?? 3
    return /^[0-3]$/.test(String(delay).trim()) ? Number(delay) * 1000 : null
  }
  return !status && ['ERR_NETWORK', 'ECONNRESET', 'EPIPE'].includes(error?.code) ? 3000 : null
}

function waitForReconnect(ms, signal) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', cancel)
      resolve()
    }, ms)
    function cancel() {
      clearTimeout(timer)
      reject(new axios.CanceledError())
    }
    signal?.addEventListener('abort', cancel, { once: true })
  })
}

// SSH can still be starting when Retry-After elapses. Probe the local gateway
// without consuming the one VTP retry or asking a remote server to do work.
async function gatewayReady(until, signal, current) {
  for (let i = 0; i < 13 && current() && !signal?.aborted; i++) {
    const timeout = Math.min(1000, until - Date.now())
    if (timeout <= 0) break
    try {
      const { data } = await axios.get('/_ofw/status', { timeout, signal })
      if (data?.state === 'connected') return true
      if (!['reconnecting', 'offline'].includes(data?.state)) break
    } catch (error) {
      if (signal?.aborted || axios.isCancel(error)) throw error
      break
    }
    if (!current() || signal?.aborted || Date.now() + 1000 >= until) break
    await waitForReconnect(1000, signal)
  }
  return false
}

async function readVtp(url, signal, current) {
  const deadline = Date.now() + 240_000
  const get = timeout => axios.get(url, { responseType: 'arraybuffer', timeout, signal })
  try {
    return await get(240_000)
  } catch (first) {
    const delay = vtpRetryDelay(url, first)
    if (delay === null || !current() || signal?.aborted || Date.now() + delay >= deadline) throw first
    const until = Math.min(deadline, Date.now() + 15_000)
    await waitForReconnect(delay, signal)
    if (first.response?.status === 503 && first.response.headers?.['x-ofw-reconnecting'] === '1' &&
        !await gatewayReady(until, signal, current)) throw first
    const remaining = Math.min(240_000, deadline - Date.now())
    if (!current() || signal?.aborted || remaining <= 0) throw first
    try { return await get(remaining) }
    catch (second) {
      if (signal?.aborted || axios.isCancel(second) || second?.name === 'AbortError') throw second
      throw first
    }
  }
}

async function loadPolyData(url, signal, current) {
  const { default: vtkXMLPolyDataReader } = await import('@kitware/vtk.js/IO/XML/XMLPolyDataReader.js')
  if (signal?.aborted || !current()) throw new axios.CanceledError()
  const { data } = await readVtp(url, signal, current)
  if (signal?.aborted || !current()) return null
  const reader = vtkXMLPolyDataReader.newInstance()
  reader.parseAsArrayBuffer(data)
  reader.update()
  const polydata = reader.getOutputData(0)
  return { polydata, reader }
}

export function invalidateCaseAssets(casePath) {
  const normalized = caseKey(casePath)
  if (!normalized) return
  caseEpochs.set(normalized, caseEpoch(normalized) + 1)
  for (const cache of [meshDataCache, vtkInventoryCache, meshPreviewCache]) {
    for (const cacheKey of [...cache.keys()]) {
      if (cacheKey.split('::')[1] === normalized) cache.delete(cacheKey)
    }
  }
  for (const cacheKey of [...polyDataCache.keys()]) {
    if (cacheKey.split('::')[1] === normalized) {
      const entry = polyDataCache.get(cacheKey)
      if (entry && typeof entry.then !== 'function') {
        if (!retiredPolyData.has(normalized)) retiredPolyData.set(normalized, new Set())
        retiredPolyData.get(normalized).add(entry)
      }
      polyDataCache.delete(cacheKey)
    }
  }
  if (retiredPolyData.has(normalized)) {
    const timer = setTimeout(() => releaseRetiredCaseAssets(normalized), 60_000)
    timer.unref?.()
  }
}

export function releaseRetiredCaseAssets(casePath) {
  const normalized = caseKey(casePath)
  const entries = retiredPolyData.get(normalized)
  if (!entries) return
  retiredPolyData.delete(normalized)
  for (const entry of entries) disposePolyDataAsset(entry)
}

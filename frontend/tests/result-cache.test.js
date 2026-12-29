import assert from 'node:assert/strict'
import { test } from 'node:test'
import axios from 'axios'
import { useResultsController } from '../src/lib/resultsController.js'
import {
  activeResultIdentity, getCachedPolyData, getVtkInventory,
  invalidateResultAssets, releaseRetiredCaseAssets,
} from '../src/stores/caseAssets.js'

function plane(temperature) {
  return new TextEncoder().encode(`<?xml version="1.0"?>
    <VTKFile type="PolyData" version="0.1" byte_order="LittleEndian">
      <PolyData><Piece NumberOfPoints="3" NumberOfPolys="1">
        <PointData><DataArray type="Float32" Name="T" format="ascii">${temperature} 350 400</DataArray></PointData>
        <Points><DataArray type="Float32" NumberOfComponents="3" format="ascii">0 0 0 1 0 0 0 1 0</DataArray></Points>
        <Polys><DataArray type="Int32" Name="connectivity" format="ascii">0 1 2</DataArray>
        <DataArray type="Int32" Name="offsets" format="ascii">3</DataArray></Polys>
      </Piece></PolyData>
    </VTKFile>`).buffer
}

const url = '/api/results/static/cavity/postProcessing/resultPreview/cavity_1/internal_surface_v2.vtp'
const firstValue = asset => asset.polydata.getPointData().getArrayByName('T').getData()[0]

test('a successful force export refreshes same-URL results, preserving other sources and mesh data', async t => {
  const path = '/cases/cavity'
  const identity = activeResultIdentity(path)
  const run = 'run:benchmark:cavity:coarse'
  const read = (scope = identity) => getCachedPolyData(url, scope)
  let value = 300
  t.mock.method(axios, 'get', async () => ({ data: plane(value) }))
  t.mock.method(axios, 'post', async () => ({ data: { value } }))
  const old = await read()
  const other = await read(run)
  const mesh = await read(path)
  assert.equal(firstValue(old), 300)
  assert.equal((await getVtkInventory(path)).value, 300)
  value = 325
  assert.equal((await getVtkInventory(path, true, 'region0')).value, 325)
  assert.equal((await getVtkInventory(path)).value, 325)
  assert.equal(firstValue(await read()), 325)
  assert.equal(firstValue(old), 300)
  assert.equal(await read(run), other)
  assert.equal(await read(path), mesh)

  value = 340
  const controller = useResultsController({ workflow: { geometry: { case_path: path } }, axios, pickError: String })
  await controller.convertVtk(true)
  assert.equal(firstValue(await read()), 340)
  invalidateResultAssets(run)
  assert.equal(firstValue(await read(run)), 340)
  releaseRetiredCaseAssets(identity)
  releaseRetiredCaseAssets(run)
})

test('a refused conversion keeps the displayed result available', async t => {
  const path = '/cases/refused'
  const identity = activeResultIdentity(path)
  const get = t.mock.method(axios, 'get', async () => ({ data: plane(295) }))
  t.mock.method(axios, 'post', async () => { throw new Error('Busy') })
  const before = await getCachedPolyData(url, identity)
  await assert.rejects(getVtkInventory(path, true), /Busy/)
  assert.equal(await getCachedPolyData(url, identity), before)
  assert.equal(get.mock.callCount(), 1)
})

test('an older in-flight VTP cannot repopulate the cache after a refresh', async t => {
  const identity = activeResultIdentity('/cases/delayed')
  let finish, started
  const inFlight = new Promise(resolve => { started = resolve })
  t.mock.method(axios, 'get', async () => {
    if (finish) return { data: plane(315) }
    return new Promise(resolve => {
      finish = () => resolve({ data: plane(275) })
      started()
    })
  })
  const old = getCachedPolyData(url, identity)
  await inFlight
  invalidateResultAssets(identity)
  const fresh = await getCachedPolyData(url, identity)
  finish()
  assert.equal((await old).stale, true)
  assert.equal(firstValue(fresh), 315)
  assert.equal(await getCachedPolyData(url, identity), fresh)
})

const flush = () => new Promise(resolve => setImmediate(resolve))
function disconnected() {
  return new axios.AxiosError('Disconnected', 'ERR_NETWORK')
}
function unavailable(delay = '3') {
  return Object.assign(new Error('Reconnecting'), { response: { status: 503, headers: { 'retry-after': delay } } })
}

test('a transient same-origin VTP failure waits once and shares one refreshed asset', async t => {
  t.mock.timers.enable({ apis: ['setTimeout', 'Date'], now: 10000 })
  const scope = activeResultIdentity('/cases/reconnecting')
  const get = t.mock.method(axios, 'get', async () => ({ data: plane(319) }))
  get.mock.mockImplementationOnce(async () => { throw unavailable() })
  const pending = getCachedPolyData(url, scope)
  const also = getCachedPolyData(url, scope)
  await flush()
  t.mock.timers.tick(2999)
  await flush()
  assert.equal(get.mock.callCount(), 1)
  t.mock.timers.tick(1)
  const asset = await pending
  assert.equal(firstValue(asset), 319)
  assert.equal(await also, asset)
  assert.equal(await getCachedPolyData(url, scope), asset)
  assert.deepEqual(get.mock.calls.map(c => c.arguments[0]), [url, url])
  assert.deepEqual(get.mock.calls.map(c => c.arguments[1].timeout), [240000, 237000])
})

test('VTP network recovery is bounded and preserves the first error without poisoning the cache', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const scope = activeResultIdentity('/cases/reset')
  const first = disconnected()
  const get = t.mock.method(axios, 'get', async () => ({ data: plane(325) }))
  get.mock.mockImplementationOnce(async () => { throw first })
  get.mock.mockImplementationOnce(async () => { throw unavailable() }, 1)
  const failed = assert.rejects(getCachedPolyData(url, scope), e => e === first)
  await flush()
  t.mock.timers.tick(3000)
  await failed
  t.mock.timers.tick(30000)
  assert.equal(get.mock.callCount(), 2)
  assert.equal(firstValue(await getCachedPolyData(url, scope)), 325)
})

function gatewayInterruption() {
  const error = unavailable()
  error.response.headers['x-ofw-reconnecting'] = '1'
  return error
}

test('a slow SSH reconnect leaves the single VTP replay for the ready gateway', async t => {
  t.mock.timers.enable({ apis: ['setTimeout', 'Date'], now: 10000 })
  const scope = activeResultIdentity('/cases/slow-ssh')
  const states = ['reconnecting', 'offline', 'connected']
  const get = t.mock.method(axios, 'get', async path => {
    if (path === '/_ofw/status') return { data: { state: states.shift() } }
    assert.equal(states.length, 0)
    return { data: plane(305) }
  })
  get.mock.mockImplementationOnce(async () => { throw gatewayInterruption() })
  const pending = getCachedPolyData(url, scope)
  await flush()
  for (const ms of [3000, 1000, 1000]) {
    t.mock.timers.tick(ms)
    await flush()
  }
  assert.equal(firstValue(await pending), 305)
  assert.deepEqual(get.mock.calls.map(c => c.arguments[0]), [url, ...Array(3).fill('/_ofw/status'), url])
  assert.equal(get.mock.calls.at(-1).arguments[1].timeout, 235000)
})

test('an offline, unpaired or retired gateway never receives a stale VTP replay', async t => {
  t.mock.timers.enable({ apis: ['setTimeout', 'Date'], now: 10000 })
  const failure = gatewayInterruption()
  for (const state of ['offline', 'authorization_required', 'retired']) {
    const scope = activeResultIdentity('/cases/' + state)
    const get = t.mock.method(axios, 'get', async path => {
      if (path === url) throw failure
      assert.equal(path, '/_ofw/status')
      if (state === 'retired') invalidateResultAssets(scope)
      return { data: { state: state === 'retired' ? 'connected' : state } }
    })
    const failed = assert.rejects(getCachedPolyData(url, scope), e => e === failure)
    await flush()
    for (let i = 0; i < 15; i++) {
      t.mock.timers.tick(1000)
      await flush()
    }
    await failed
    assert.equal(get.mock.calls.filter(c => c.arguments[0] === url).length, 1)
    assert.equal(get.mock.callCount(), state === 'offline' ? 13 : 2)
    get.mock.restore()
  }
})

test('invalidate or abort during the wait prevents a second GET and protects the new epoch', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const scope = activeResultIdentity('/cases/invalidated')
  const failure = unavailable('1')
  const get = t.mock.method(axios, 'get', async () => { throw failure })
  const controller = new AbortController()
  const cancelled = assert.rejects(getCachedPolyData(url, scope, controller.signal), axios.isCancel)
  const retired = assert.rejects(getCachedPolyData(url, scope), e => e === failure)
  await flush()
  controller.abort()
  await cancelled
  invalidateResultAssets(scope)
  get.mock.mockImplementation(async () => ({ data: plane(314) }))
  const fresh = await getCachedPolyData(url, scope)
  t.mock.timers.tick(1000)
  await retired
  assert.equal(get.mock.callCount(), 3)
  assert.equal(await getCachedPolyData(url, scope), fresh)
})

test('cancellation, 4xx, unsafe locations, long waits, parser errors and writes are never retried', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const scope = activeResultIdentity('/cases/no-replay')
  const get = t.mock.method(axios, 'get')
  const cases = [
    [url, new axios.CanceledError()],
    [url, { code: 'ERR_CANCELED', response: { status: 503 } }],
    [url, { name: 'AbortError', code: 'ERR_NETWORK' }],
    [url, { response: { status: 404 }, code: 'ERR_NETWORK' }],
    [url, unavailable('4')],
    [url, unavailable('not a delay')],
    [url, { response: { status: 500 } }],
    [url, { code: 'ECONNABORTED' }],
    ['https://outside.invalid' + url, unavailable()],
    ['//outside.invalid' + url, disconnected()],
    [url, { code: 'ECONNRESET', config: { baseURL: 'https://outside.invalid' } }],
    [url, { code: 'ERR_NETWORK', request: { responseURL: 'https://outside.invalid' + url } }],
    ['/api/files/x.vtp', unavailable()],
    [url + '.txt', unavailable()],
  ]
  for (const [path, error] of cases) {
    get.mock.mockImplementation(async () => { throw error })
    await assert.rejects(getCachedPolyData(path, scope), e => e === error)
  }
  const broken = disconnected()
  const { default: vtkXMLPolyDataReader } = await import('@kitware/vtk.js/IO/XML/XMLPolyDataReader.js')
  t.mock.method(vtkXMLPolyDataReader, 'newInstance', () => ({ parseAsArrayBuffer() { throw broken } }))
  get.mock.mockImplementation(async () => ({ data: plane(333) }))
  await assert.rejects(getCachedPolyData(url, scope), e => e === broken)
  const post = t.mock.method(axios, 'post', async () => { throw unavailable() })
  await assert.rejects(getVtkInventory('/cases/no-replay', true), /Reconnecting/)
  t.mock.timers.tick(30000)
  assert.equal(post.mock.callCount(), 1)
  assert.equal(get.mock.callCount(), cases.length + 1)
})

test('queued VTPs honour cancellation, epochs and deduplication within a viewer', async t => {
  const scope=activeResultIdentity('/cases/backlog')
  let release
  const hold=new Promise(resolve=>{release=resolve})
  const starts=[]
  t.mock.method(axios,'get',async endpoint=>{starts.push(endpoint); await hold; return {data:plane(320)}})
  const viewer=new AbortController(), other=new AbortController()
  const requests=Array.from({length:7},(_,i)=>getCachedPolyData(url+'?i='+i,scope,viewer.signal))
  const duplicate=getCachedPolyData(url+'?i=0',scope,viewer.signal)
  const skipped=assert.rejects(getCachedPolyData(url+'?skip',scope,other.signal),axios.isCancel)
  await flush()
  assert.equal(starts.length,4)
  other.abort()
  await skipped
  invalidateResultAssets(scope)
  release()
  const assets=await Promise.all([...requests,duplicate])
  assert.ok(assets.every(a=>a.stale))
  assert.equal(starts.length,4)
  const [a,b]=await Promise.all([0,1].map(()=>getCachedPolyData(url,scope,viewer.signal)))
  assert.equal(a,b)
  assert.equal(starts.length,5)
})

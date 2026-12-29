import assert from 'node:assert/strict'
import test from 'node:test'

import {
  createDemoAuthMiddleware,
  demoAuthPlugin,
  parseBasicAuthorization,
} from '../viteDemoAuth.js'

function invokeMiddleware(middleware, header) {
  const headers = {}
  const response = {
    statusCode: 200,
    setHeader(name, value) { headers[name] = value },
    end(body) { this.body = body },
  }
  let nextCalled = false
  middleware(
    { headers: { authorization: header } },
    response,
    () => { nextCalled = true },
  )
  return { response, headers, nextCalled }
}

function invoke(header) {
  return invokeMiddleware(
    createDemoAuthMiddleware({ username: 'prepfoam', password: 'test-only-secret' }),
    header,
  )
}

test('basic authorization parser preserves colons in passwords', () => {
  const header = `Basic ${Buffer.from('prepfoam:a:b').toString('base64')}`
  assert.deepEqual(parseBasicAuthorization(header), { username: 'prepfoam', password: 'a:b' })
})

test('demo auth rejects missing and invalid credentials', () => {
  for (const header of [undefined, 'Bearer token', `Basic ${Buffer.from('prepfoam:wrong').toString('base64')}`]) {
    const result = invoke(header)
    assert.equal(result.nextCalled, false)
    assert.equal(result.response.statusCode, 401)
    assert.match(result.headers['WWW-Authenticate'], /prepFOAM Demo/)
    assert.equal(result.headers['Cache-Control'], 'no-store')
  }
})

test('demo auth accepts the configured credentials without exposing them in the response', () => {
  const header = `Basic ${Buffer.from('prepfoam:test-only-secret').toString('base64')}`
  const result = invoke(header)
  assert.equal(result.nextCalled, true)
  assert.equal(result.response.statusCode, 200)
  assert.equal(result.headers['Cache-Control'], 'no-store')
  assert.equal(result.response.body, undefined)
})

test('demo auth is opt-in and defaults the username', () => {
  assert.equal(demoAuthPlugin({}), null)
  const plugin = demoAuthPlugin({ PREPFOAM_DEMO_PASSWORD: 'secret' })
  assert.equal(plugin.name, 'prepfoam-demo-auth')
  let middleware
  plugin.configureServer({ middlewares: { use(value) { middleware = value } } })
  const header = `Basic ${Buffer.from('OFW:secret').toString('base64')}`
  assert.equal(invokeMiddleware(middleware, header).nextCalled, true)
})

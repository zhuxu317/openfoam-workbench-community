import { timingSafeEqual } from 'node:crypto'

function secureEqual(left, right) {
  const leftBuffer = Buffer.from(left)
  const rightBuffer = Buffer.from(right)
  return leftBuffer.length === rightBuffer.length && timingSafeEqual(leftBuffer, rightBuffer)
}

export function parseBasicAuthorization(value) {
  if (!value?.startsWith('Basic ')) return null
  try {
    const decoded = Buffer.from(value.slice(6), 'base64').toString('utf8')
    const separator = decoded.indexOf(':')
    if (separator < 0) return null
    return { username: decoded.slice(0, separator), password: decoded.slice(separator + 1) }
  } catch {
    return null
  }
}

export function createDemoAuthMiddleware({ username, password }) {
  return (request, response, next) => {
    const credentials = parseBasicAuthorization(request.headers.authorization)
    const authorized = credentials
      && secureEqual(credentials.username, username)
      && secureEqual(credentials.password, password)
    if (authorized) {
      response.setHeader('Cache-Control', 'no-store')
      next()
      return
    }
    response.statusCode = 401
    response.setHeader('WWW-Authenticate', 'Basic realm="prepFOAM Demo", charset="UTF-8"')
    response.setHeader('Cache-Control', 'no-store')
    response.setHeader('Content-Type', 'text/plain; charset=utf-8')
    response.end('Authentication required.\n')
  }
}

export function demoAuthPlugin(environment = process.env) {
  const password = environment.PREPFOAM_DEMO_PASSWORD
  if (!password) return null
  const username = environment.PREPFOAM_DEMO_USERNAME || 'OFW'
  return {
    name: 'prepfoam-demo-auth',
    configureServer(server) {
      server.middlewares.use(createDemoAuthMiddleware({ username, password }))
    },
  }
}

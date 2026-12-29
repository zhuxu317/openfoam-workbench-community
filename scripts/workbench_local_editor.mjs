import http from 'node:http'
import net from 'node:net'
import { spawn } from 'node:child_process'
import { lstatSync } from 'node:fs'
import { dirname, isAbsolute } from 'node:path'

const [portArgument, socketPath, codeServer, ...editorArguments] = process.argv.slice(2)
const port = Number(portArgument)
if (!Number.isInteger(port) || port < 1024 || port > 65535 || !socketPath || !isAbsolute(socketPath) || !codeServer) {
  throw new Error('Usage: node workbench_local_editor.mjs PORT PRIVATE_SOCKET CODE_SERVER [editor arguments]')
}
const socketDirectory = lstatSync(dirname(socketPath))
if (!socketDirectory.isDirectory() || socketDirectory.uid !== process.getuid() || (socketDirectory.mode & 0o077) !== 0) {
  throw new Error('The editor socket must use a private directory owned by the current user.')
}

const host = `127.0.0.1:${port}`
const origin = `http://${host}`

function allowed(request) {
  return request.headers.host === host &&
    (!request.headers.origin || request.headers.origin === origin) &&
    request.headers['sec-fetch-site'] !== 'cross-site' &&
    request.url.startsWith('/') && !request.url.startsWith('//')
}

function upstreamHeaders(request) {
  return Object.fromEntries(Object.entries(request.headers).filter(([name]) =>
    name !== 'forwarded' && !name.startsWith('x-forwarded-')))
}

const server = http.createServer((request, response) => {
  if (!allowed(request)) {
    response.writeHead(403).end()
    return
  }
  const upstream = http.request({
    socketPath, method: request.method, path: request.url, headers: upstreamHeaders(request),
  }, reply => {
    response.writeHead(reply.statusCode, reply.headers)
    reply.pipe(response)
    reply.on('error', () => response.destroy())
  })
  response.on('close', () => upstream.destroy())
  upstream.on('error', () => {
    if (response.headersSent) response.destroy()
    else response.writeHead(503).end('The local editor is starting.')
  })
  request.pipe(upstream)
})

server.on('upgrade', (request, client, head) => {
  if (!allowed(request) || request.headers.upgrade?.toLowerCase() !== 'websocket') {
    client.end('HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n')
    return
  }
  const upstream = net.connect(socketPath, () => {
    const headers = Object.entries(upstreamHeaders(request)).flatMap(([name, value]) =>
      [value].flat().map(entry => `${name}: ${entry}`))
    upstream.write(`${request.method} ${request.url} HTTP/1.1\r\n${headers.join('\r\n')}\r\n\r\n`)
    if (head.length) upstream.write(head)
    client.pipe(upstream).pipe(client)
  })
  upstream.on('error', () => client.destroy())
  client.on('error', () => upstream.destroy())
  upstream.on('close', () => client.destroy())
  client.on('close', () => upstream.destroy())
})

server.listen(port, '127.0.0.1', () => {
  const editor = spawn(codeServer, [
    ...editorArguments, '--socket', socketPath, '--socket-mode', '0600', '--auth', 'none', '--disable-proxy',
  ], { stdio: 'inherit' })
  editor.on('error', error => { console.error(error.message); process.exit(1) })
  editor.on('exit', code => process.exit(code ?? 1))
  for (const signal of ['SIGTERM', 'SIGINT']) {
    process.once(signal, () => { server.close(); editor.kill(signal) })
  }
})

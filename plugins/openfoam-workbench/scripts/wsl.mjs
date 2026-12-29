import http from 'node:http'
import { Duplex } from 'node:stream'
import { execFile, spawn } from 'node:child_process'
import { promisify } from 'node:util'

// All commands are fixed programs. Neither a shell nor user-supplied forwarding
// destinations are accepted. Pin the distribution even when the default changes.
export const wslPython = (host, source, ...args) =>
  ['--distribution', host, '--exec', '/usr/bin/python3', '-I', '-c', source, ...args.map(String)]

// O opens a route by index, D carries bytes, A releases one packet of credit,
// F is a TCP half close, X aborts just one stream. H pins the WSL identity.
// Every payload, including the first handshake, has a fixed 9-byte header.
const packet = 32 * 1024, windowSize = 4, limit = 32, probeSlots = 3
const header = 9
const identity = `
import http.client,json,sys
ports=list(map(int,sys.argv[1:]))
if not 1<=len(ports)<=3 or any(not 1<=p<=65535 for p in ports): raise ValueError()
conn=http.client.HTTPConnection('127.0.0.1',ports[0],timeout=2)
conn.request('GET','/codex-bridge/info')
res=conn.getresponse()
if res.status!=200: raise ValueError()
info=json.loads(res.read(65536))
workspace=info['workspace_id']
if info['protocol']!=2 or not isinstance(workspace,str) or not workspace.strip(): raise ValueError()
conn.close()
`

// A single WSL process owns the streams. stdin is the only blocking reader.
// The loop serializes writes to stdout. Peers acknowledge packets only after
// the destination accepts them, so a stalled socket cannot pin the whole pipe.
const tunnel = identity + `
import asyncio,struct
FRAME=struct.Struct('!cII')
SIZE,WINDOW,LIMIT=${packet},${windowSize},${limit + probeSlots}
channels={}

def send(op,key,data=b''):
    sys.stdout.buffer.write(FRAME.pack(op,key,len(data))+data)
    sys.stdout.buffer.flush()

def receive():
    head=sys.stdin.buffer.read(FRAME.size)
    if not head: return None
    op,key,length=FRAME.unpack(head)
    if length>SIZE or key==0: raise ValueError()
    data=sys.stdin.buffer.read(length)
    if len(data)!=length: raise EOFError()
    return op,key,data

async def upload(writer,key,inbox):
    while True:
        data=await inbox.get()
        if not data:
            writer.write_eof()
            return
        writer.write(data)
        await writer.drain()
        send(b'A',key)

async def download(reader,key,credit):
    while True:
        await credit.acquire()
        data=await reader.read(SIZE)
        if not data:
            send(b'F',key)
            return
        send(b'D',key,data)

async def relay(key,port,inbox,credit):
    writer=None
    tasks=[]
    try:
        reader,writer=await asyncio.wait_for(asyncio.open_connection('127.0.0.1',port,limit=SIZE),4)
        tasks=[asyncio.create_task(upload(writer,key,inbox)),asyncio.create_task(download(reader,key,credit))]
        await asyncio.gather(*tasks)
    except (OSError,asyncio.TimeoutError):
        send(b'X',key)
    finally:
        for task in tasks: task.cancel()
        if writer: writer.close()

async def main():
    loop=asyncio.get_running_loop()
    send(b'H',0,json.dumps(dict(ports=ports,workspace=workspace)).encode())
    while True:
        frame=await loop.run_in_executor(None,receive)
        if frame is None: return
        op,key,data=frame
        if op==b'O':
            if len(data)!=1 or data[0]>=len(ports) or key in channels: raise ValueError()
            if len(channels)>=LIMIT:
                send(b'X',key)
                continue
            inbox=asyncio.Queue(WINDOW+1)
            credit=asyncio.BoundedSemaphore(WINDOW)
            task=asyncio.create_task(relay(key,ports[data[0]],inbox,credit))
            channels[key]=(task,inbox,credit)
            task.add_done_callback(lambda _,k=key: channels.pop(k,None))
        elif key in channels:
            task,inbox,credit=channels[key]
            if op==b'X': task.cancel()
            elif op==b'A': credit.release()
            elif op==b'F' or (op==b'D' and data): inbox.put_nowait(data)
            else: raise ValueError()

asyncio.run(main())
`

function startTunnel(config, ports, spawnImpl) {
  const targets = [config.backend_port, config.frontend_port]
  if (config.editor_remote_port) targets.push(config.editor_remote_port)
  const child = spawnImpl('wsl.exe', wslPython(config.host, tunnel, ...targets),
    { windowsHide: true, stdio: ['pipe', 'pipe', 'ignore'] })
  const peers = new Map()
  let serial = 0, ready = false, blocked = false
  let resolve, reject
  const started = new Promise((ok, fail) => { resolve = ok; reject = fail })
  const deadline = setTimeout(() => close(), 5000)

  function close(reason = 'wsl_unavailable') {
    if (ports.closed) return
    ports.closed = true
    clearTimeout(deadline)
    reject(Error(reason))
    for (const { socket } of peers.values()) socket.destroy()
    peers.clear()
    child.stdin?.destroy()
    child.stdout?.destroy()
    if (child.exitCode == null && !child.killed) child.kill()
  }
  ports.close = () => close()
  const fail = () => close()
  for (const event of ['error', 'exit', 'close']) child.on(event, fail)
  if (!child.stdin || !child.stdout) { close(); return started }
  child.stdout.on('error', fail).on('end', fail)
  child.stdin.on('error', fail).on('drain', () => {
    blocked = false
    for (const peer of peers.values()) pump(peer)
  })

  function send(op, key, data) {
    if (ports.closed) return
    // Allow small control frames while paused. Reject a wedged subprocess.
    if (child.stdin.writableLength > 4 * packet) { close(); return }
    const size = data?.length || 0
    const frame = Buffer.allocUnsafe(header + size)
    frame.write(op)
    frame.writeUInt32BE(key, 1)
    frame.writeUInt32BE(size, 5)
    data?.copy(frame, header)
    if (!child.stdin.write(frame)) blocked = true
  }
  function pump(peer) {
    const write = peer.pending
    if (!write) return
    while (!blocked && !ports.closed && peer.tx && write.offset < write.data.length) {
      const chunk = write.data.subarray(write.offset, write.offset + packet)
      write.offset += chunk.length
      peer.tx--
      send('D', peer.key, chunk)
    }
    if (peer.pending && write.offset === write.data.length) {
      peer.pending = null
      write.done()
    }
  }

  // No second TCP hop on Windows. A channel speaks the stream interface
  // used by http.request({createConnection}) and by the raw upgrade proxy.
  function open(role, probe = false) {
    const route = ['api', 'web', 'editor'].indexOf(role)
    if (ports.closed || route < 0 || route >= targets.length || peers.size >= limit + (probe ? probeSlots : 0)) throw Error('wsl_unavailable')
    if (serial === 0xffffffff) { close(); throw Error('wsl_unavailable') }
    const key = ++serial
    const peer = { key, tx: windowSize, rx: windowSize, held: 0, pending: null, fin: false }
    const socket = new Duplex({
      allowHalfOpen: true,
      highWaterMark: packet,
      read() {
        while (peer.held && !this.destroyed) {
          peer.held--
          peer.rx++
          send('A', key)
        }
      },
      write(data, _encoding, done) {
        peer.timer?.refresh()
        peer.pending = { data, offset: 0, done }
        pump(peer)
      },
      final(done) {
        send('F', key)
        halfClosed(peer)
        done()
      },
      destroy(error, done) {
        clearTimeout(peer.timer)
        if (peers.delete(key) && !(peer.fin && this.writableFinished)) send('X', key)
        const pending = peer.pending
        peer.pending = null
        pending?.done(error || Error('wsl_closed'))
        done(error)
      },
    })
    peer.socket = socket
    peers.set(key, peer)
    send('O', key, Buffer.from([route]))
    return socket
  }

  function halfClosed(peer) {
    if (!peer.timer && !peer.socket.destroyed) {
      peer.timer = setTimeout(() => peer.socket.destroy(), 60_000)
      peer.timer.unref()
    }
  }

  function dispatch(op, key, data) {
    if (!ready) {
      if (op !== 'H' || key !== 0) return close()
      const hello = JSON.parse(data)
      if (!hello || !Array.isArray(hello.ports) || hello.ports.length !== targets.length ||
          targets.some((port, i) => port !== hello.ports[i]) ||
          typeof hello.workspace !== 'string' || !hello.workspace.trim() ||
          (ports.workspace && ports.workspace !== hello.workspace)) return close('wsl_workspace_mismatch')
      ports.workspace = hello.workspace
      ready = true
      clearTimeout(deadline)
      resolve(open)
      return
    }
    if (!key || !['D', 'A', 'F', 'X'].includes(op) || (op === 'D') !== Boolean(data.length)) return close()
    const peer = peers.get(key)
    if (!peer || peer.socket.destroyed) return // an in-flight reply to an aborted socket
    const { socket } = peer
    if (op === 'X') return socket.destroy()
    if (op === 'A') {
      if (++peer.tx > windowSize) return close()
      pump(peer)
    }
    if (op === 'F') {
      peer.fin = true
      socket.push(null)
      halfClosed(peer)
    }
    if (op === 'D') {
      if (peer.fin || !peer.rx) return close()
      peer.rx--
      peer.timer?.refresh()
      if (socket.push(data) && !socket.destroyed) {
        peer.rx++
        send('A', key)
      } else peer.held++
    }
  }

  // The pipe can split/coalesce frames arbitrarily. Never buffer a full response.
  let buffer = Buffer.alloc(header), offset = 0, op, key
  child.stdout.on('data', chunk => {
    try {
      let i = 0
      while (i < chunk.length && !ports.closed) {
        const n = chunk.copy(buffer, offset, i)
        offset += n
        i += n
        if (offset < buffer.length) continue
        if (!op) {
          op = String.fromCharCode(buffer[0])
          key = buffer.readUInt32BE(1)
          const size = buffer.readUInt32BE(5)
          if (size > packet) return close()
          buffer = Buffer.allocUnsafe(size)
          offset = 0
          if (size) continue
        }
        dispatch(op, key, buffer)
        op = null
        buffer = Buffer.alloc(header)
        offset = 0
      }
    } catch { close() }
  })
  return started
}

// fetch does not accept createConnection. Stay on the very same WSL pipe
// for both initial verification and every subsequent health check.
function streamProbe(ports, role, path, signal) {
  return new Promise((resolve, reject) => {
    const req = http.request({
      host: '127.0.0.1', port: ports[role], path, signal,
      method: path === '/' ? 'HEAD' : 'GET',
      createConnection: () => ports.open(role, true),
    }, res => {
      const chunks = []
      let length = 0
      res.on('error', reject)
      res.on('data', chunk => {
        length += chunk.length
        if (length > 65536) res.destroy(Error('wsl_wrong_service'))
        else chunks.push(chunk)
      })
      res.on('end', () => resolve({
        ok: res.statusCode >= 200 && res.statusCode < 300,
        json: () => JSON.parse(Buffer.concat(chunks).toString()),
      }))
    })
    req.on('error', reject)
    req.end()
  })
}

export async function checkRoute(ports, probe, timeout = 2500) {
  if (ports.closed) throw Error('wsl_unavailable')
  const request = (role, path) => {
    const signal = AbortSignal.timeout(timeout)
    if (ports.transport === 'wsl') return streamProbe(ports, role, path, signal)
    return probe('http://127.0.0.1:' + ports[role] + path, {
      redirect: 'error', method: path === '/' ? 'HEAD' : 'GET', signal,
    })
  }
  const read = async (role, path) => {
    const r = await request(role, path)
    if (!r.ok) throw Error('wsl_unavailable')
    const data = await r.json()
    if (data.protocol !== 2 || !data.workspace_id) throw Error('wsl_wrong_service')
    return data.workspace_id
  }
  const [api, web, page] = await Promise.all([
    read('api', '/codex-bridge/info'), read('web', '/api/codex-bridge/info'), request('web', '/'),
  ])
  if (!page.ok || api !== ports.workspace || web !== api) throw Error('wsl_workspace_mismatch')
}

export async function openWsl(config, probe, spawnImpl = spawn, run = promisify(execFile), forceRelay = false) {
  const ports = { api: config.backend_port, web: config.frontend_port, transport: 'localhost',
    closed: false, close: () => { ports.closed = true } }
  try {
    let direct = false
    if (!forceRelay) {
      const { stdout } = await run('wsl.exe', wslPython(config.host, identity + 'print(workspace)', config.backend_port),
        { windowsHide: true, timeout: 5000, maxBuffer: 16384 })
      ports.workspace = stdout.trim()
      if (!ports.workspace) throw Error('wsl_workspace_missing')
      try { await checkRoute(ports, probe, 900); direct = true } catch { /* test the in-distro route below */ }
    }
    if (!direct || config.editor_remote_port) {
      ports.open = await startTunnel(config, ports, spawnImpl)
      if (config.editor_remote_port) ports.editor = config.editor_remote_port
      if (!direct) {
        ports.transport = 'wsl'
        await checkRoute(ports, probe)
      }
    }
    if (ports.closed) throw Error('wsl_unavailable')
    return ports
  } catch (error) {
    ports.close()
    throw Error(error.message?.startsWith('wsl_') ? error.message : 'wsl_unavailable')
  }
}

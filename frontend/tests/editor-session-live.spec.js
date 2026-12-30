import { test, expect, chromium } from '@playwright/test'
import { randomBytes } from 'node:crypto'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { chmodSync, statSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:net'
import { createServer as httpServer } from 'node:http'
import { localEditorPlugin } from '../viteLocalEditor.js'
import { fileURLToPath } from 'node:url'
import { editorWorkspaceUrl } from '../src/lib/editorWorkspace.js'

const binary = process.env.OFW_TEST_CODE_SERVER
test.skip(!binary || process.platform === 'win32', 'Set OFW_TEST_CODE_SERVER to a local code-server binary on macOS or Linux.')

for (const managed of [true, false]) {
  test(managed ? 'new local install signs in on explicit Workbench launch only'
    : 'local editor remembers only opted-in sign-ins, keeps deep links and respects logout', () => editorSession(managed))
}

async function editorSession(managed) {
  const probe = createServer().listen(0, '127.0.0.1')
  await once(probe, 'listening')
  const port = probe.address().port
  await new Promise(resolve => probe.close(resolve))

  const origin = 'http://127.0.0.1:' + port
  const root = mkdtempSync('/tmp/ofw-editor-')
  const folder = root + '/case'
  mkdirSync(folder + '/0/aluminium', { recursive: true })
  const url = name => editorWorkspaceUrl(origin, folder, '0/aluminium/' + name)
  for (const name of ['p', 'T']) writeFileSync(folder + '/0/aluminium/' + name, 'field ' + name)
  const password = randomBytes(24).toString('hex')
  const config = root + '/config.yaml'
  if (!managed) writeFileSync(config, 'auth: password\npassword: ' + password + '\ncert: false\n', {mode:0o600})
  const gateway = fileURLToPath(new URL('../../scripts/workbench_local_editor.mjs', import.meta.url))
  const service = spawn(process.execPath, [gateway, String(port), root + '/ide.sock', binary,
    ...(managed ? ['--local'] : ['--remember-login', '--config', config]), '--disable-telemetry', '--disable-update-check',
    '--user-data-dir', root + '/data', '--extensions-dir', root + '/extensions'], {
    env: { HOME: root, TMPDIR: root, PATH: process.env.PATH }, cwd: root, stdio:'ignore', detached:true,
  })
  const stopped = once(service, 'exit')
  let context, web
  const restart = async () => {
    await context?.close()
    context = await chromium.launchPersistentContext(root + '/browser', {
      executablePath: process.env.CHROME_PATH, headless: true,
    })
    return context.pages()[0]
  }
  async function checkFile(page, name) {
    await expect(page.locator('.monaco-workbench')).toBeVisible({ timeout: 30000 })
    const restrict = page.getByRole('button', { name: /No, I don.t trust|Restricted Mode/ }).first()
    if (await restrict.isVisible()) await restrict.click()
    await expect(page.locator('.monaco-editor .view-lines').first()).toContainText('field ' + name, {timeout:20000})
  }
  const session = async () => (await context.cookies()).find(c => c.name === 'code-server-session-ofw-' + port)
  try {
    await expect.poll(async () => fetch(origin + '/healthz').then(r => r.status, () => 0),
      {timeout:15000}).toBe(200)
    const crossSite = await fetch(origin + '/', {headers:{origin:'https://example.invalid'}})
    expect(crossSite.status).toBe(403)
    let page = await restart()
    await page.goto(url('p'))
    const remember = page.locator('#ofw-remember-login')
    await expect(remember).toBeVisible()
    await expect(remember).not.toBeChecked()
    if (managed) {
      expect(statSync(config).mode & 0o777).toBe(0o600)
      const plugin = localEditorPlugin({
        PREPFOAM_LOCAL_EDITOR_DIR: root, PREPFOAM_CODE_SERVER_PORT: port,
        PREPFOAM_CODE_SERVER_BROWSER_ORIGIN: origin,
      })
      web = httpServer()
      plugin.configurePreviewServer({ httpServer: web, middlewares: {
        use: handler => web.on('request', (req, res) => handler(req, res, () => res.end('Workbench'))),
      } })
      web.listen(0, '127.0.0.1')
      await once(web, 'listening')
      const workbench = 'http://127.0.0.1:' + web.address().port
      const endpoint = '/editor-' + port + '/ofw-login'
      await page.goto(workbench)
      const launch = () => page.evaluate(async path => {
        const response = await fetch(path, {method:'POST', headers:{'X-Workbench-UI':'1'}})
        return [response.status, (await response.text()).length, response.headers.has('set-cookie')]
      }, endpoint)
      expect(await session() === undefined).toBe(true)
      expect((await fetch(workbench + endpoint)).status).toBe(403)
      expect((await fetch(workbench + endpoint, {method:'POST', headers:{
        origin:'http://127.0.0.1:5555', 'X-Workbench-UI':'1', 'sec-fetch-site':'same-origin',
      }})).status).toBe(403)
      chmodSync(config, 0o644)
      expect(await launch()).toEqual([503, 0, false])
      chmodSync(config, 0o600)
      expect(await launch()).toEqual([204, 0, false])
      const cookie = await session()
      expect(cookie.secure && cookie.httpOnly && cookie.expires === -1).toBe(true)
      expect(cookie.path).toBe('/editor-' + port + '/')
      await page.goto(url('p'))
      await checkFile(page, 'p')
      await page.goto(origin + cookie.path + 'logout')
      await page.goto(url('T'))
      await expect(page.locator('input[type=password]')).toBeVisible()
      await page.goto(workbench)
      expect(await launch()).toEqual([204, 0, false])
      await page.goto(url('T'))
      await checkFile(page, 'T')
      return
    }
    await remember.check()
    await page.locator('input[type=password]').fill(password)
    await page.locator('input[type=submit]').click()
    await checkFile(page, 'p')
    const cookie = await session()
    expect(cookie.httpOnly && cookie.secure).toBe(true)
    expect(cookie.path).toBe('/editor-' + port + '/')
    const lifetime = cookie.expires - Date.now() / 1000
    expect(lifetime).toBeGreaterThan(604700)
    expect(lifetime).toBeLessThanOrEqual(604801)
    const tab = await context.newPage()
    await tab.goto(url('T'))
    await checkFile(tab, 'T')
    page = await restart()
    await page.goto(url('p'))
    await checkFile(page, 'p')
    await page.goto(origin + cookie.path + 'logout')
    await page.goto(url('T'))
    await expect(page.locator('#ofw-remember-login')).not.toBeChecked()
    await page.locator('input[type=password]').fill(password)
    await page.locator('input[type=submit]').click()
    await checkFile(page, 'T')
    expect((await session()).expires).toBe(-1)
    page = await restart()
    await page.goto(url('T'))
    await expect(page.locator('input[type=password]')).toBeVisible()
  } finally {
    await context?.close()
    web?.close()
    if (service.exitCode === null && service.signalCode === null) process.kill(-service.pid, 'SIGTERM')
    await stopped
    rmSync(root, { recursive:true, force:true })
  }
}

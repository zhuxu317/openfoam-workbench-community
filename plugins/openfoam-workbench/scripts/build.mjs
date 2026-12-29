import { build } from 'esbuild'
import { readFile, readdir, writeFile, copyFile } from 'node:fs/promises'
import path from 'node:path'
const result = await build({ entryPoints: { server: 'scripts/entry.mjs', configure: 'scripts/configure-entry.mjs', gateway: 'scripts/gateway.mjs' },
  outdir: 'dist', outExtension: { '.js': '.cjs' }, bundle: true, platform: 'node',
  format: 'cjs', target: 'node20', legalComments: 'eof', metafile: true })
const roots = [...new Set(Object.keys(result.metafile.inputs).map(name => name.match(/^(.*node_modules\/(?:@[^/]+\/)?[^/]+)/)?.[1]).filter(Boolean))].sort()
const notices = ['# Third-party notices', '', 'These licenses apply only to the named dependencies bundled in dist/.', 'They do not license OpenFOAM Workbench itself.', '']
for (const root of roots) {
  const pkg = JSON.parse(await readFile(path.join(root, 'package.json'), 'utf8'))
  const files = (await readdir(root)).filter(name => /^(license|licence|copying|copyright)(\.|$)/i.test(name)).sort()
  if (!files.length) throw new Error(`No license text found for bundled dependency ${pkg.name}; review before distributing.`)
  notices.push(`## ${pkg.name} ${pkg.version}`, `Declared license: ${pkg.license}`, '')
  for (const name of files) notices.push(await readFile(path.join(root, name), 'utf8'), '')
}
await writeFile('dist/THIRD_PARTY_NOTICES.txt', notices.join('\n'))
await copyFile('scripts/setup-host.py', 'dist/setup-host.py')

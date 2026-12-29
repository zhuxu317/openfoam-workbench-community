import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { baseCompile } from '@intlify/message-compiler'
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
export function checkResources(base = path.join(root, 'src/i18n/messages')) {
  const read = locale => Object.fromEntries(fs.readdirSync(path.join(base, locale)).sort().map(file => [file, JSON.parse(fs.readFileSync(path.join(base, locale, file), 'utf8'))]))
  const english = read('en'), errors = []
  for (const locale of fs.readdirSync(base).filter(l => l !== 'en')) {
    const translated = read(locale)
    if (JSON.stringify(Object.keys(english)) !== JSON.stringify(Object.keys(translated))) errors.push(`${locale}: module mismatch`)
    for (const [module, entries] of Object.entries(english)) {
      const target = translated[module] || {}
      if (JSON.stringify(Object.keys(entries).sort()) !== JSON.stringify(Object.keys(target).sort())) errors.push(`${locale}/${module}: key mismatch`)
      for (const [key, text] of Object.entries(entries)) {
        const value = target[key]
        if (typeof value !== 'string' || !value.trim()) { errors.push(`${locale}/${module}/${key}: empty translation`); continue }
        const parameters = v => [...v.matchAll(/\{(\w+)\}/g)].map(m => m[1]).sort().join(',')
        if (parameters(text) !== parameters(value)) errors.push(`${locale}/${module}/${key}: parameter mismatch`)
        for (const message of [text, value]) {
          if (/<\/?[A-Za-z][^>]*>/.test(message)) errors.push(`${locale}/${module}/${key}: HTML is forbidden`)
          baseCompile(message, { onError: e => errors.push(`${locale}/${module}/${key}: ${e.message}`) })
        }
      }
    }
  }
  return { errors, modules: Object.keys(english).length, keys: Object.values(english).reduce((n, m) => n + Object.keys(m).length, 0) }
}
if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const result = checkResources()
  const keys = new Set(fs.readdirSync(path.join(root, 'src/i18n/messages/en')).flatMap(file =>
    Object.keys(JSON.parse(fs.readFileSync(path.join(root, 'src/i18n/messages/en', file), 'utf8'))).map(key => file.replace('.json', '') + '.' + key)))
  function scan(directory) {
    for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
      const file = path.join(directory, entry.name)
      if (entry.isDirectory()) scan(file)
      else if (/\.(vue|js)$/.test(file)) {
        const source = fs.readFileSync(file, 'utf8')
        for (const match of source.matchAll(/uiText\('([\w.-]+)'\s*[,)]/g))
          if (!keys.has(match[1])) result.errors.push(`${path.relative(root, file)}: unknown key ${match[1]}`)
        if (/from\s*['"][^'"]*locales\/en\.js['"]/.test(source)) result.errors.push(`${file}: direct English-only import`)
      }
    }
  }
  scan(path.join(root, 'src'))
  console.log(JSON.stringify(result, null, 2)); process.exitCode = result.errors.length ? 1 : 0
}

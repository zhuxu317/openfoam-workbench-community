import { cp, mkdir, rm } from 'node:fs/promises'
import { resolve } from 'node:path'

const extensionRoot = resolve(import.meta.dirname, '..')
const source = resolve(extensionRoot, '..', 'frontend', 'dist')
const destination = resolve(extensionRoot, 'media', 'workbench')

await rm(destination, { recursive: true, force: true })
await mkdir(destination, { recursive: true })
await cp(source, destination, { recursive: true })

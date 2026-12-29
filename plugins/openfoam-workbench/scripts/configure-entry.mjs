import { main } from './configure.mjs'
main().catch(() => { console.error('Connection setup failed. Use a valid Workbench connection JSON and a writable home directory.'); process.exitCode = 1 })

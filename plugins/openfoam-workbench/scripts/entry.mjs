import { main } from './server.mjs'
main().catch(() => { console.error('Workbench MCP server failed to start. Check the plugin installation.'); process.exitCode = 1 })

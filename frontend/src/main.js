import { createApp, defineAsyncComponent } from 'vue'
import './style.css'
import { ensureEntryStyle } from './lib/entryStyle.js'
import { i18n } from './i18n/index.js'
import { configureApiTransport } from './lib/apiTransport'

configureApiTransport()

// Surface any setup/render error to the page so a blank canvas at least tells
// you WHAT broke. Otherwise Vite quietly logs to console and the UI looks dead.
function showError(msg) {
  console.error(msg)
  if (document.getElementById('workbench-startup-error')) return
  // Preserve Vue's DOM and the first error instead of causing secondary patch errors.
  const message = document.createElement('pre')
  message.id = 'workbench-startup-error'
  message.style.cssText = 'padding:16px;margin:16px;background:#fff1f0;border:1px solid #f87171;border-radius:8px;color:#7f1d1d;font:13px/1.5 ui-monospace,Menlo,Consolas,monospace;white-space:pre-wrap;overflow:auto;max-height:90vh'
  message.textContent = 'prepFoam startup error\n\n' + msg
  document.body.appendChild(message)
}

window.addEventListener('error', (e) => {
  showError(`${e.message}\n\n  at ${e.filename}:${e.lineno}:${e.colno}\n\n${e.error?.stack ?? ''}`)
})
window.addEventListener('unhandledrejection', (e) => {
  const r = e.reason
  showError(`Unhandled promise rejection:\n\n${r?.stack ?? r?.message ?? String(r)}`)
})

async function mountWorkbench() {
  if (import.meta.env.PROD) await ensureEntryStyle(document)
  const root = new URLSearchParams(location.search).get('flow_plan')
    ? defineAsyncComponent(() => import('./components/FlowDocument.vue'))
    : defineAsyncComponent(() => import('./App.vue'))
  const app = createApp(root)
  app.use(i18n)
  app.config.errorHandler = (err, instance, info) => {
    showError(`Vue error [${info}]:\n\n${err?.stack ?? err?.message ?? String(err)}`)
  }
  app.mount('#app')
}
mountWorkbench().catch((err) => {
  showError(`createApp failed:\n\n${err?.stack ?? err?.message ?? String(err)}`)
})

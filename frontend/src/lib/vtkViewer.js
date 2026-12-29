import { defineAsyncComponent, h, onScopeDispose, shallowRef } from 'vue'
import { uiText } from '../i18n/index.js'
import { setupText as tr } from '../utils/guidedSetup.js'

const moduleFailure = /^(?:Failed to fetch dynamically imported module|error loading dynamically imported module|Importing a module script failed)(?:: (\S+))?\.?$/i
let serial = 0

// Chromium can cache a failed module in the document. Only reuse the hash
// of our own adjacent Vite chunk. Never import the URL from an exception.
export function viewerChunk(name, moduleUrl, failedUrl) {
  if (!failedUrl || !/^https?:\/\//.test(moduleUrl) || !['VtkMeshViewer', 'VtkResultViewer'].includes(name)) return null
  const base = new URL('./', moduleUrl)
  if (!failedUrl.startsWith(base.href)) return null
  const file = failedUrl.slice(base.href.length)
  const match = /^(VtkMeshViewer|VtkResultViewer)-([\w-]{8})\.js(?:\?ofwRetry=\d+)?$/.exec(file)
  if (match?.[1] === name) return base.href + name + '-' + match[2] + '.js'
  if (new URL(moduleUrl).pathname.endsWith('/Viewport.vue') &&
      (file === name + '.vue' || file.startsWith(name + '.vue?'))) return base.href + name + '.vue'
  return null
}

const loading = {
  inheritAttrs: false,
  setup: () => () => h('div', { role: 'status', class: 'h-full grid place-items-center text-slate-500 text-sm' },
    uiText('common.loading')),
}

export function useVtkViewer(name, load, moduleUrl, onRetry, importChunk = url => import(/* @vite-ignore */ url)) {
  const component = () => defineAsyncComponent({ loader, loadingComponent: loading })
  const viewer = shallowRef(component())
  let chunk, disposed = false, resume
  onScopeDispose(() => { disposed = true; resume?.() })

  function retry() {
    if (disposed) return
    viewer.value = component()
    onRetry()
  }
  const unavailable = {
    inheritAttrs: false,
    setup(_, { expose }) {
      expose({ loadFailed: true })
      return () => h('div', { class: 'h-full flex items-center justify-center gap-3 bg-slate-50 p-4 text-sm' }, [
        h('span', { role: 'status' }, tr('Could not load the viewer.', '视图加载失败。')),
        h('button', { type: 'button', class: 'px-2 py-1 rounded border text-blue-700', onClick: retry }, uiText('common.retry')),
      ])
    },
  }

  async function loader() {
    for (const delay of [0, 350, 900]) {
      if (delay) await new Promise(resolve => {
        const timer = setTimeout(resolve, delay)
        resume = () => { clearTimeout(timer); resolve() }
      })
      resume = null
      if (disposed) return unavailable
      try {
        return await (chunk ? importChunk(chunk + '?ofwRetry=' + ++serial) : load())
      } catch (error) {
        const failure = error instanceof TypeError && moduleFailure.exec(error.message)
        if (!failure) throw error
        if (disposed) return unavailable
        chunk ||= viewerChunk(name, moduleUrl, failure[1])
      }
    }
    // Vue forwards rejected loaders to the global error handler even with
    // errorComponent. Resolve a local fallback only for failed downloads.
    return unavailable
  }
  return viewer
}

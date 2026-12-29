import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { nodePolyfills } from 'vite-plugin-node-polyfills'
import { demoAuthPlugin } from './viteDemoAuth.js'

const apiTarget = process.env.PREPFOAM_BACKEND_URL ||
  'http://127.0.0.1:' + (process.env.PREPFOAM_BACKEND_PORT || '8000')
const demoAuth = demoAuthPlugin()

export default defineConfig({
  base: './',
  plugins: [
    ...(demoAuth ? [demoAuth] : []),
    vue(),
    // vtk.js pulls in xmlbuilder2 → `events`, `url`. Vite externalises these
    // for browser by default, which makes vtk.js silently break at runtime.
    // This plugin shims the Node built-ins so the imports actually resolve.
    nodePolyfills({
      include: ['events', 'url', 'util', 'stream', 'buffer', 'process'],
      globals: { Buffer: true, global: true, process: true },
    }),
  ],
  optimizeDeps: {
    // vtk.js is huge and CJS-flavoured — pre-bundle so HMR doesn't choke.
    include: [
      // The polyfill plugin injects these after scanning. Discovering them late reloads a cold workspace.
      'vite-plugin-node-polyfills/shims/buffer',
      'vite-plugin-node-polyfills/shims/global',
      'vite-plugin-node-polyfills/shims/process',
      'konva',
      '@kitware/vtk.js/Rendering/Profiles/Geometry',
      '@kitware/vtk.js/Rendering/Misc/GenericRenderWindow',
      '@kitware/vtk.js/IO/XML/XMLPolyDataReader',
      '@kitware/vtk.js/Rendering/Core/Actor',
      '@kitware/vtk.js/Rendering/Core/Mapper',
      '@kitware/vtk.js/Rendering/Core/ColorTransferFunction',
      '@kitware/vtk.js/Rendering/Core/ScalarBarActor',
      '@kitware/vtk.js/Filters/Sources/SphereSource',
      '@kitware/vtk.js/Filters/Sources/CubeSource',
    ],
  },
  build: {
    manifest: true,
    // VTK's XML reader imports cyclic CommonJS modules in @oozcitak/dom.
    // Hoisting their require() calls can access exports before initialization.
    commonjsOptions: { strictRequires: true },
  },
  server: {
    port: 5173,
    host: demoAuth ? '127.0.0.1' : true,
    allowedHosts: demoAuth ? ['.trycloudflare.com'] : [],
    proxy: {
      '/api': {
        target: apiTarget,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
  preview: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': {
        target: apiTarget,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})

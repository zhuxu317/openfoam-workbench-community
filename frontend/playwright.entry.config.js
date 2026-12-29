import { defineConfig } from '@playwright/test'
import core from './playwright.core.config.js'
import path from 'node:path'
import { tmpdir } from 'node:os'

// Isolated App fixtures for the Project entry and retained catalog/import UI.
// Every API call is mocked; these checks never create a server Case or job.
export default defineConfig({
  ...core,
  outputDir: path.join(tmpdir(), 'prepfoam-entry-ui', 'playwright'),
  testMatch: ['home-actions-ui.spec.js', 'tutorial-initialize-ui.spec.js',
    'cad-server-load-ui.spec.js', 'dialog-icons-ui.spec.js', 'viewer-unmount-lifecycle.spec.js',
    'konva-annotation-ui.spec.js', 'geometry-studio-session-ui.spec.js'],
  grep: /.*/,
})

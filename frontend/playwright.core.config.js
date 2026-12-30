import { defineConfig } from '@playwright/test'
import path from 'node:path'
import { tmpdir } from 'node:os'
import { coreCaseTests } from './tests/coreCases.js'
const escape = value => value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
export default defineConfig({
  outputDir: path.join(process.env.PREPFOAM_CASE_SAVE_EVIDENCE || path.join(tmpdir(), 'prepfoam-core-ui'), 'playwright'),
  testDir: './tests', testMatch: ['plan-geometry-ui.spec.js', 'project-tutorial-sketch.spec.js', 'project-results-ui.spec.js', 'project-trial-ui.spec.js', 'home-actions-ui.spec.js', 'cad-server-load-ui.spec.js', 'save-feedback-ui.spec.js', 'section-help-ui.spec.js', 'parameter-studies-ui.spec.js', 'source-editor-requests-ui.spec.js', 'boundary-regions-ui.spec.js', 'case-save-ui.spec.js', 'boundary-explanation-ui.spec.js', 'geometry-studio-session-ui.spec.js', 'tree-hierarchy.spec.js', 'post-processing-objects-ui.spec.js', 'project-environment-ui.spec.js', 'turbomachinery-ui.spec.js', 'runtime-solver-palette-ui.spec.js', 'mesh-labels.spec.js'],
  grep: new RegExp(`(?:${coreCaseTests.map(escape).join('|')})$`),
  timeout: 90_000, workers: 1, retries: 0, maxFailures: process.env.CI ? 0 : 1,
  use: { browserName: 'chromium', headless: true, viewport: { width: 1600, height: 1000 },
    screenshot: process.env.CI ? 'only-on-failure' : 'off',
    trace: process.env.CI
      ? { mode: 'retain-on-failure', screenshots: false, snapshots: false, sources: false }
      : 'off',
    launchOptions: { ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
      args: ['--no-sandbox', '--disable-dev-shm-usage'] } },
})

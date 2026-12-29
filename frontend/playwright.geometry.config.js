import { defineConfig } from '@playwright/test'
import core from './playwright.core.config.js'

export default defineConfig({ ...core, testMatch: ['yacv-bridge-ui.spec.js', 'geometry-studio-session-ui.spec.js', 'konva-annotation-ui.spec.js', 'geometry-mesh-ui.spec.js'], grep: /.*/ })

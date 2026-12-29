import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  timeout: 90_000,
  workers: 1,
  retries: 0,
  use: {
    baseURL: process.env.PREPFOAM_UI_URL || 'http://127.0.0.1:5173',
    viewport: { width: 1600, height: 1000 },
    headless: true,
    extraHTTPHeaders: process.env.PREPFOAM_DEMO_USERNAME && process.env.PREPFOAM_DEMO_PASSWORD
      ? {
          Authorization: `Basic ${Buffer.from(`${process.env.PREPFOAM_DEMO_USERNAME}:${process.env.PREPFOAM_DEMO_PASSWORD}`).toString('base64')}`,
        }
      : {},
    launchOptions: {
      ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
      args: ['--no-sandbox', '--disable-dev-shm-usage'],
    },
  },
})

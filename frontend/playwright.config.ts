import { defineConfig } from '@playwright/test'

const baseURL = 'http://127.0.0.1:4173'

export default defineConfig({
  testDir: './tests',
  testMatch: '**/*.spec.ts',
  expect: { timeout: 8_000 },
  use: {
    baseURL,
    viewport: { width: 1440, height: 900 },
    launchOptions: {
      executablePath: process.env.CHROMIUM_PATH,
    },
    trace: 'retain-on-failure',
  },
  webServer: {
    command: 'npx --no-install vite --host 127.0.0.1 --port 4173 --strictPort',
    url: baseURL,
    env: { VITE_API_URL: '/api' },
  },
})

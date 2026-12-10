import { defineConfig } from '@playwright/test'

const ci = Boolean(process.env.CI)

export default defineConfig({
  testDir: './tests',
  fullyParallel: false,
  workers: 1,
  forbidOnly: ci,
  retries: 0,
  timeout: 90_000,
  expect: { timeout: 15_000 },
  globalSetup: './global-setup.js',
  globalTeardown: './global-teardown.js',
  reporter: ci ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: process.env.E2E_BASE_URL || 'http://127.0.0.1:18080',
    trace: 'retain-on-failure',
    video: 'retain-on-failure',
    viewport: { width: 1280, height: 800 },
    hasTouch: true,
    ...(ci ? {} : { channel: 'chrome' }),
  },
  projects: [
    { name: 'walkthrough', testMatch: /walkthrough\.spec/, use: { video: 'on' } },
    { name: 'pilot', testIgnore: /walkthrough\.spec|suspend\.spec/, use: { video: 'off' } },
    { name: 'suspend-walkthrough', testMatch: /suspend\.spec/, use: { video: 'on' } },
  ],
})

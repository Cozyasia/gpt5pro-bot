import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: './tests',
  use: {
    baseURL: 'http://127.0.0.1:33877',
    ...devices['Desktop Chrome'],
    launchOptions: { executablePath: '/usr/bin/chromium' },
  },
  webServer: { command: 'npm run dev -- --host 127.0.0.1', port: 33877, reuseExistingServer: true },
});

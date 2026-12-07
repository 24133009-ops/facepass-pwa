import { defineConfig } from '@playwright/test';

const output = `.portfolio-build/e2e-${Date.now()}`;

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  timeout: 30000,
  use: { baseURL: 'http://127.0.0.1:4173', browserName: 'chromium', viewport: { width: 390, height: 844 },
    launchOptions: { executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH || undefined } },
  webServer: {
    command: `npm run build -- --mode development --outDir ${output} && npm run preview -- --host 127.0.0.1 --port 4173 --outDir ${output}`,
    url: 'http://127.0.0.1:4173', reuseExistingServer: false, timeout: 90000
  }
});

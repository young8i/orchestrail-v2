import fs from 'node:fs';
import { defineConfig } from '@playwright/test';

const SYSTEM_CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const useSystemChrome = fs.existsSync(SYSTEM_CHROME);

export default defineConfig({
  testDir: './e2e',
  timeout: 45_000,
  expect: { timeout: 12_000 },
  fullyParallel: false,
  workers: 1,
  reporter: 'list',
  use: {
    headless: true,
    launchOptions: useSystemChrome ? { executablePath: SYSTEM_CHROME } : undefined,
    trace: 'off',
  },
});

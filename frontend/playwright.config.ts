import fs from 'node:fs'
import path from 'node:path'
import { chromium, defineConfig, devices } from '@playwright/test'

function loadEnvFile(filePath: string): void {
  if (!fs.existsSync(filePath)) {
    return
  }
  const content = fs.readFileSync(filePath, 'utf-8')
  for (const rawLine of content.split(/\r?\n/)) {
    const line = rawLine.trim()
    if (!line || line.startsWith('#')) {
      continue
    }
    const eqIndex = line.indexOf('=')
    if (eqIndex <= 0) {
      continue
    }
    const key = line.slice(0, eqIndex).trim()
    const value = line.slice(eqIndex + 1).trim()
    if (key && !(key in process.env)) {
      process.env[key] = value
    }
  }
}

loadEnvFile(path.resolve(import.meta.dirname, '.env'))
loadEnvFile(path.resolve(import.meta.dirname, '.env.e2e'))

const hasBundledChromium = fs.existsSync(chromium.executablePath())
const browserChannel = hasBundledChromium ? undefined : 'chrome'

const backendPython = path.resolve(
  import.meta.dirname,
  '..',
  'backend',
  '.venv',
  'Scripts',
  'python.exe',
)

export default defineConfig({
  testDir: './e2e',
  globalTimeout: 540_000,
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  retries: 0,
  workers: 1,
  reporter: [['list']],
  use: {
    baseURL: 'http://127.0.0.1:5173',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [
    {
      name: 'chromium-mocked',
      testMatch: /mocked\/.*\.spec\.ts/,
      use: { ...devices['Desktop Chrome'], channel: browserChannel },
    },
    {
      name: 'chromium-live',
      testMatch: /live\/.*\.spec\.ts/,
      use: { ...devices['Desktop Chrome'], channel: browserChannel },
    },
  ],
  webServer: [
    {
      command: `"${backendPython}" -m uvicorn app.main:app --host 127.0.0.1 --port 8000`,
      cwd: path.resolve(import.meta.dirname, '..', 'backend'),
      url: 'http://127.0.0.1:8000/api/v1/health',
      reuseExistingServer: true,
      timeout: 60_000,
    },
    {
      command: 'npm run dev -- --host 127.0.0.1 --port 5173 --strictPort --bypass-lock',
      cwd: import.meta.dirname,
      url: 'http://127.0.0.1:5173',
      reuseExistingServer: true,
      timeout: 60_000,
    },
  ],
})

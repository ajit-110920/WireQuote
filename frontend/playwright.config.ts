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

const e2eBackendPort = process.env.WIREQUOTE_E2E_BACKEND_PORT?.trim() || '8005'
const e2eFrontendPort = process.env.WIREQUOTE_E2E_FRONTEND_PORT?.trim() || '5175'
const e2eBackendUrl = `http://127.0.0.1:${e2eBackendPort}`
const e2eFrontendUrl = `http://127.0.0.1:${e2eFrontendPort}`
const usePreviewServer = process.env.WIREQUOTE_E2E_USE_PREVIEW === '1'
const frontendServerCommand = usePreviewServer
  ? `npm run preview -- --host 127.0.0.1 --port ${e2eFrontendPort} --strictPort`
  : `npm run dev -- --host 127.0.0.1 --port ${e2eFrontendPort} --strictPort --bypass-lock`

export default defineConfig({
  testDir: './e2e',
  timeout: 120_000,
  expect: { timeout: 10_000 },
  globalTimeout: 900_000,
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  retries: 0,
  workers: 1,
  reporter: [['list']],
  use: {
    baseURL: e2eFrontendUrl,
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
      command: `"${backendPython}" -m uvicorn app.main:app --host 127.0.0.1 --port ${e2eBackendPort}`,
      cwd: path.resolve(import.meta.dirname, '..', 'backend'),
      url: `${e2eBackendUrl}/api/v1/health`,
      env: {
        ...process.env,
        CORS_ORIGINS: `http://127.0.0.1:${e2eFrontendPort},http://localhost:${e2eFrontendPort},http://127.0.0.1:5173,http://localhost:5173`,
      },
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: frontendServerCommand,
      cwd: import.meta.dirname,
      url: e2eFrontendUrl,
      env: {
        ...process.env,
        VITE_API_BASE_URL: e2eBackendUrl,
      },
      reuseExistingServer: false,
      timeout: 120_000,
    },
  ],
})

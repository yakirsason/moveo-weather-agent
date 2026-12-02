// Browser E2E suite (D28): a small, focused set of journeys (J1-J8) against the real app in scripted-model
// mode. Playwright starts a deterministic backend (backend/tests/e2e_server.py: scripted model, fresh temp
// database, TODAY_OVERRIDE=2026-12-02, recorded source fixtures, no network) and a Vite dev server whose
// /api proxy points at it. It drives the installed Google Chrome (`channel: 'chrome'`); no browser download.
//
//   npm run e2e            headless
//   npm run e2e:headed     visible browser
//
// Ports: E2E_BACKEND_PORT (default 8040) and E2E_WEB_PORT (default 5210).
import { defineConfig } from '@playwright/test'
import { fileURLToPath } from 'node:url'

const backendPort = Number(process.env.E2E_BACKEND_PORT ?? 8040)
const webPort = Number(process.env.E2E_WEB_PORT ?? 5210)
const backendDir = fileURLToPath(new URL('../backend/', import.meta.url))
const python = fileURLToPath(
  new URL(
    process.platform === 'win32'
      ? '../backend/.venv/Scripts/python.exe'
      : '../backend/.venv/bin/python',
    import.meta.url,
  ),
)

export default defineConfig({
  testDir: './e2e',
  // The journeys share one backend (one database), so they run one at a time in file order.
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: !!process.env.CI,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  reporter: [['list']],
  outputDir: './test-results',
  use: {
    baseURL: `http://127.0.0.1:${webPort}`,
    channel: 'chrome',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  webServer: [
    {
      command: `"${python}" -m tests.e2e_server --port ${backendPort}`,
      cwd: backendDir,
      url: `http://127.0.0.1:${backendPort}/api/health`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: `npx vite --host 127.0.0.1 --port ${webPort} --strictPort`,
      env: { API_PROXY_TARGET: `http://127.0.0.1:${backendPort}` },
      url: `http://127.0.0.1:${webPort}`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
})

import { defineConfig } from '@playwright/test'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('..', import.meta.url))
const state = process.env.SENTRIQ_E2E_STATE || join(root, '.sentriq', 'playwright')
const database = 'sqlite:///' + join(state, 'sentriq.db').replaceAll('\\', '/')
const demo = 'http://127.0.0.1:8021'
const baseURL = 'http://127.0.0.1:8020'

export default defineConfig({
  testDir: './e2e',
  workers: 1,
  timeout: 45_000,
  use: {
    baseURL,
    channel: process.env.SENTRIQ_BROWSER_CHANNEL || undefined,
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
  },
  webServer: [
    { cwd: root, command: 'python -m uvicorn demo:app --app-dir demo-api --host 127.0.0.1 --port 8021',
      url: demo+'/health', timeout: 30_000 },
    { cwd: root, command: 'python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8020',
      url: baseURL+'/api/v1/health', timeout: 120_000,
      env: { APP_ENV:'development', DATABASE_URL:database, REDIS_URL:'', LLM_MODEL:'', SMTP_HOST:'', SENTRIQ_STATE_DIR:state, FRONTEND_URL:baseURL, SENTRIQ_DEMO_ORIGIN:demo } },
  ],
})

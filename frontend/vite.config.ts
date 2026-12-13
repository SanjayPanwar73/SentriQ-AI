import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

const localBackend = {target: 'http://127.0.0.1:8000', changeOrigin: false}

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { proxy: { '/api': localBackend, '/docs': localBackend, '/openapi.json': localBackend } },
  test: { environment: 'jsdom', include: ['tests/**/*.test.tsx'] },
})

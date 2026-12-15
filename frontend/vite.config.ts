import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { localApiOrigin, sentriqDevBackend } from './dev-backend'

const localBackend = {target: localApiOrigin, changeOrigin: false}

export default defineConfig({
  plugins: [sentriqDevBackend(), react(), tailwindcss()],
  server: { proxy: { '/api': localBackend, '/docs': localBackend, '/openapi.json': localBackend } },
  test: { environment: 'jsdom', include: ['tests/**/*.test.tsx'] },
})

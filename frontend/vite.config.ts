import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// Dev: the API runs on :8000 (uvicorn app.main:app). Production: the same container serves both (STATIC_DIR).
export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': process.env.API_URL ?? 'http://localhost:8000' } },
  test: { environment: 'jsdom', setupFiles: ['./src/test/setup.ts'], globals: true, css: false },
})

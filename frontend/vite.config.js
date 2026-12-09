import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// In development the Vite server proxies API calls to Django so the browser
// sees one origin, exactly as it does behind nginx in Docker Compose.
const backend = process.env.VITE_BACKEND_URL ?? 'http://127.0.0.1:8000'
const proxied = { target: backend, changeOrigin: false }

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: { '/api': proxied, '/django-admin': proxied, '/static': proxied },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.js'],
    restoreMocks: true,
  },
})

import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const proxy = {
  '/api': {
    target: 'http://127.0.0.1:8000',
    // Preserve the browser host for Django's same-origin and CSRF checks.
    changeOrigin: false,
  },
}

export default defineConfig(({ command }) => ({
  // Django serves the production bundle under WhiteNoise's static prefix.
  base: command === 'build' ? '/static/app/' : '/',
  plugins: [react()],
  server: { host: 'localhost', port: 5173, strictPort: true, proxy },
  preview: { host: 'localhost', port: 4173, strictPort: true, proxy },
}))

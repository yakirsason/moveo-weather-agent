import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The frontend always calls a relative `/api` (C12). In development Vite proxies it to FastAPI on 8000.
// `API_PROXY_TARGET` overrides the target; only the browser E2E suite sets it (playwright.config.ts).
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    proxy: {
      '/api': process.env.API_PROXY_TARGET || 'http://127.0.0.1:8000',
    },
  },
})

import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The browser only ever talks to /api; the dev server forwards it to the backend.
const API = process.env.TRADEGUARD_API ?? 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: { '/api': { target: API, changeOrigin: true, rewrite: (p) => p.replace(/^\/api/, '/web') } },
  },
  preview: {
    port: 4173,
    proxy: { '/api': { target: API, changeOrigin: true, rewrite: (p) => p.replace(/^\/api/, '/web') } },
  },
  build: {
    sourcemap: false,
    chunkSizeWarningLimit: 1600,
  },
})

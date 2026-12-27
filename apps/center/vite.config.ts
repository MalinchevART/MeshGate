import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// N&M Control Center (ADR-012): сервира се на /center/ зад Traefik (услуга center-ui)
export default defineConfig({
  base: '/center/',
  plugins: [react()],
  build: { outDir: 'dist' },
  server: {
    proxy: {
      '/api': { target: 'http://localhost:8000', rewrite: (p) => p.replace(/^\/api/, '') },
    },
  },
})

import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { readFileSync } from 'node:fs'

const BUILD = process.env.MG_BUILD || new Date().toISOString().slice(0, 16).replace('T', ' ')
const VERSION = JSON.parse(readFileSync(new URL('./package.json', import.meta.url), 'utf8')).version as string
const COMMIT = process.env.MG_COMMIT || 'dev'

export default defineConfig({
  // Версия на сглобката — вижда се в интерфейса, за да личи кой билд върви.
  define: { __MG_VERSION__: JSON.stringify(VERSION), __MG_BUILD__: JSON.stringify(BUILD), __MG_COMMIT__: JSON.stringify(COMMIT) },
  plugins: [react()],
  build: { outDir: 'dist' },
  server: {
    proxy: {
      // локална разработка: /api/* към api контейнера/процеса
      '/api': { target: 'http://localhost:8000', ws: true, rewrite: p => p.replace(/^\/api/, '') },
    },
  },
})

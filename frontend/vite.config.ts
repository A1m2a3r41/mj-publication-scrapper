import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The production build goes straight into the FastAPI package, which serves it (python -m mj_web).
// `npm run dev` proxies the API and the WebSockets to a running `python -m mj_web --no-browser`.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: { outDir: '../backend/mj_web/static', emptyOutDir: true },
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:8765',
      '/ws': { target: 'ws://127.0.0.1:8765', ws: true },
    },
  },
})

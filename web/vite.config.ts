import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Code Quality Radar dashboard. The API (`radar serve`, port 8080) serves /api; in dev, Vite proxies it.
// On CPUs without SSE4.1 (no WebAssembly SIMD) Vite's bundler cannot run: use `npm run build:compat` (esbuild).
export default defineConfig({
  plugins: [react()],
  base: './',
  server: {
    proxy: { '/api': 'http://127.0.0.1:8080' },
  },
})

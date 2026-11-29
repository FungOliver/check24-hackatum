import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Code Quality Radar dashboard. The API (`radar serve`, port 8080) serves /api; in dev, Vite proxies it.
// On CPUs without SSE4.1 (no WebAssembly SIMD) Vite's bundler cannot run: use `npm run build:compat` (esbuild).
export default defineConfig({
  plugins: [react()],
  base: './',
  // two pages: index.html (radar dashboard) and domains.html (domain violations, data in public/domains-data/)
  build: { rollupOptions: { input: { index: 'index.html', domains: 'domains.html' } } },
  server: {
    // the domains server (`domains serve`, port 8090) first, then the radar API
    proxy: { '/api/domains': 'http://127.0.0.1:8090', '/api': 'http://127.0.0.1:8080' },
  },
})

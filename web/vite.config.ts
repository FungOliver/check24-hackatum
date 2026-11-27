import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The analyzer writes out/<repo>/*.json; serve that folder as static data.
export default defineConfig({
  plugins: [react()],
  base: './',
  publicDir: '../out',
})

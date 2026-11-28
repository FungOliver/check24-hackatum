// Production build without Vite/rolldown (they need WebAssembly SIMD, i.e. a CPU with SSE4.1).
// Output: dist/index.html, dist/radar.js, dist/radar.css. The radar server serves dist/ on port 8080.
import { build } from 'esbuild'
import { cpSync, existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'

mkdirSync('dist', { recursive: true })
await build({
  entryPoints: { radar: 'src/radar/main.tsx', domains: 'src/domains/main.tsx' },
  bundle: true,
  format: 'esm',
  jsx: 'automatic',
  minify: true,
  sourcemap: false,
  target: 'es2022',
  outdir: 'dist',
  define: { 'process.env.NODE_ENV': '"production"' },
  logLevel: 'info',
})
const html = readFileSync('index.html', 'utf8').replace(
  /<script type="module" src="[^"]+"><\/script>/,
  '<link rel="stylesheet" href="radar.css" /><script type="module" src="radar.js"></script>',
)
writeFileSync('dist/index.html', html)
const domainsHtml = readFileSync('domains.html', 'utf8').replace(
  /<script type="module" src="[^"]+"><\/script>/,
  '<link rel="stylesheet" href="domains.css" /><script type="module" src="domains.js"></script>',
)
writeFileSync('dist/domains.html', domainsHtml)
if (existsSync('public')) cpSync('public', 'dist', { recursive: true })

# Code Quality Radar: dashboard

React + TypeScript + Cytoscape single page (`src/radar/`), served by the radar server (`scripts/radar-server.sh start`,
port 8080) from `web/dist/`.

- `npm run build:compat`: type-check (`tsc -b`) and bundle with esbuild. Works on any x86-64 CPU.
- `npm run build`: the same with Vite. Needs a CPU with SSE4.1 (WebAssembly SIMD).
- `npm run dev`: Vite dev server with `/api` proxied to `http://127.0.0.1:8080` (same CPU requirement).

Colours come from the validated reference palette (categorical slots for highlighted units, a sequential blue ramp
for scores, red only for cycles), with light and dark themes.

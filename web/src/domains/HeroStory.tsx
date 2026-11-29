import { useEffect, useRef, useState } from 'react'

/** The animated story at the top of "How it works": files in folders → imports connect them → the files move into
 * their domains → the two misplaced files are marked. One clock drives every element, so lines follow the files. */

const REDUCED = typeof matchMedia !== 'undefined' && matchMedia('(prefers-reduced-motion: reduce)').matches
const LOOP = 12000
const T = { appear: [0, 1100], draw: [1100, 3000], move: [3200, 5000], mark: [5200, 6200], fade: [11000, 11800] }
const STAGES = [
  { label: 'Files sit in folders', from: 0, to: 1100 },
  { label: 'Commits and imports connect them', from: 1100, to: 3200 },
  { label: 'Connected files form domains', from: 3200, to: 5200 },
  { label: 'Two files are in the wrong folder', from: 5200, to: 11800 },
]

const COLORS = ['#0071e3', '#8a4dff', '#ff9f0a']
const GREY = '#c7c7cc'
const FOLDER_X = [30, 160, 290]
const FILES = Array.from({ length: 18 }, (_, k) => {
  const folder = Math.floor(k / 6)
  const i = k % 6
  return { k, folder, i, domain: folder === 0 && i >= 4 ? 1 : folder }
})
const MIS = new Set([4, 5])
const EDGES: [number, number][] = [
  [0, 1], [0, 2], [1, 3], [2, 3],
  [4, 6], [4, 8], [5, 7], [5, 9], [4, 5],
  [6, 7], [7, 9], [8, 9], [8, 10], [10, 11], [9, 11], [6, 8],
  [12, 13], [13, 15], [14, 15], [14, 16], [16, 17], [15, 17], [12, 14],
]
const CENTER = [[85, 125], [215, 125], [345, 125]]
const members = [0, 1, 2].map((c) => FILES.filter((f) => f.domain === c))

const folderPos = (f: (typeof FILES)[number]) => [FOLDER_X[f.folder] + 30 + (f.i % 2) * 40, 72 + Math.floor(f.i / 2) * 44]
const domainPos = (f: (typeof FILES)[number]) => {
  const m = members[f.domain]
  const j = m.indexOf(f)
  const r = m.length > 6 ? 40 : 30
  const a = (2 * Math.PI * j) / m.length - Math.PI / 2 + (f.domain === 1 ? 0.35 : 0)
  return [CENTER[f.domain][0] + r * Math.cos(a), CENTER[f.domain][1] + r * Math.sin(a)]
}

const clamp = (v: number) => Math.max(0, Math.min(1, v))
const prog = (t: number, [a, b]: number[]) => clamp((t - a) / (b - a))
const ease = (x: number) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2)
const back = (x: number) => 1 + 2.2 * Math.pow(x - 1, 3) + 1.2 * Math.pow(x - 1, 2) // overshoot for pops
const hex = (c: string) => [1, 3, 5].map((k) => parseInt(c.slice(k, k + 2), 16))
const mix = (a: string, b: string, k: number) => {
  const [x, y] = [hex(a), hex(b)]
  return `rgb(${x.map((v, i) => Math.round(v + (y[i] - v) * k)).join(',')})`
}

export function HeroStory() {
  const ref = useRef<HTMLDivElement>(null)
  const [t, setT] = useState(REDUCED ? 8000 : 0)

  useEffect(() => {
    if (REDUCED) return
    let raf = 0
    let visible = true
    let last = performance.now()
    let clock = 0
    const io = new IntersectionObserver(([e]) => (visible = e.isIntersecting))
    if (ref.current) io.observe(ref.current)
    const tick = (now: number) => {
      const dt = Math.min(64, now - last)
      last = now
      if (visible && !document.hidden) {
        clock = (clock + dt) % LOOP
        setT(clock)
      }
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => {
      cancelAnimationFrame(raf)
      io.disconnect()
    }
  }, [])

  const appear = prog(t, T.appear)
  const draw = prog(t, T.draw)
  const move = ease(prog(t, T.move))
  const mark = prog(t, T.mark)
  const fade = 1 - ease(prog(t, T.fade))
  const pulse = mark > 0 ? (Math.sin((t - T.mark[0]) / 260) + 1) / 2 : 0

  const pos = FILES.map((f) => {
    const [a, b] = [folderPos(f), domainPos(f)]
    return [a[0] + (b[0] - a[0]) * move, a[1] + (b[1] - a[1]) * move]
  })
  const stage = STAGES.findIndex((s) => t >= s.from && t < s.to)

  return (
    <div className="story" ref={ref}>
      <svg viewBox="0 0 430 240" role="img" aria-label="Files in folders are connected by imports and move into domains" style={{ opacity: fade }}>
        <defs>
          <filter id="soft" x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation="10" />
          </filter>
        </defs>

        {/* domain halos */}
        {CENTER.map(([x, y], k) => (
          <circle key={'h' + k} cx={x} cy={y} r={(members[k].length > 6 ? 62 : 50) * (0.6 + 0.4 * move)} fill={COLORS[k]} opacity={0.12 * move} />
        ))}
        {CENTER.map(([x, y], k) => (
          <circle key={'g' + k} cx={x} cy={y} r={34} fill={COLORS[k]} opacity={0.18 * move} filter="url(#soft)" />
        ))}

        {/* folders */}
        {FOLDER_X.map((x, k) => {
          const a = back(clamp(appear * 1.6 - k * 0.25))
          return (
            <g key={'f' + k} opacity={clamp(appear * 2 - k * 0.3) * (1 - move)} transform={`translate(${x + 55} 125) scale(${0.85 + 0.15 * a}) translate(${-(x + 55)} -125)`}>
              <rect x={x} y={44} width={110} height={160} rx={18} fill="#f5f5f7" stroke="#d2d2d7" strokeWidth={1.5} />
              <text x={x + 55} y={32} textAnchor="middle" fontSize={12} fill="#6e6e73">
                folder {String.fromCharCode(65 + k)}
              </text>
            </g>
          )
        })}

        {/* where the misplaced files started */}
        {[...MIS].map((k) => {
          const [x, y] = folderPos(FILES[k])
          return <circle key={'o' + k} cx={x} cy={y} r={9} fill="none" stroke="#d70015" strokeWidth={1.5} strokeDasharray="3 3" opacity={mark * 0.8} />
        })}

        {/* imports */}
        {EDGES.map(([a, b], k) => {
          const p = clamp(draw * 1.6 - (k / EDGES.length) * 0.6)
          const cross = MIS.has(a) || MIS.has(b)
          const hot = cross && FILES[a].folder !== FILES[b].folder
          return (
            <line
              key={'e' + k}
              x1={pos[a][0]}
              y1={pos[a][1]}
              x2={pos[b][0]}
              y2={pos[b][1]}
              pathLength={1}
              strokeDasharray={1}
              strokeDashoffset={1 - p}
              stroke={hot ? mix('#8e8e93', '#d70015', mark) : '#8e8e93'}
              strokeWidth={hot ? 1.5 + mark : 1.5}
              strokeLinecap="round"
              opacity={0.55 + 0.45 * (hot ? mark : 0) - 0.25 * move * (hot ? 0 : 1)}
            />
          )
        })}

        {/* files */}
        {FILES.map((f) => {
          const a = back(clamp(appear * 2.2 - f.k * 0.06))
          const [x, y] = pos[f.k]
          const isMis = MIS.has(f.k)
          return (
            <g key={f.k} transform={`translate(${x} ${y})`}>
              {isMis && mark > 0 && <circle r={10 + 8 * pulse} fill="none" stroke="#d70015" strokeWidth={2} opacity={mark * (1 - pulse) * 0.9} />}
              <circle
                r={9 * a}
                fill={mix(GREY, COLORS[f.domain], move)}
                stroke={isMis ? mix('#ffffff', '#d70015', mark) : '#fff'}
                strokeWidth={isMis ? 2 + 1.5 * mark : 2.5}
              />
            </g>
          )
        })}

        {/* callout */}
        <g opacity={mark} transform={`translate(0 ${8 * (1 - mark)})`}>
          <rect x={88} y={6} width={254} height={28} rx={14} fill="#fff" stroke="#ffd0d5" />
          <text x={215} y={24.5} textAnchor="middle" fontSize={12} fill="#c1001a" fontWeight={600}>
            Stored in folder A, works with B
          </text>
        </g>
      </svg>

      <div className="story-steps" role="list">
        {STAGES.map((s, k) => {
          const fill = REDUCED ? 1 : clamp((t - s.from) / (s.to - s.from))
          return (
            <div key={k} role="listitem" className={`story-step ${k === stage ? 'on' : ''} ${t >= s.to ? 'past' : ''}`}>
              <span className="bar">
                <i style={{ transform: `scaleX(${fill})` }} />
              </span>
              <span className="lbl">{s.label}</span>
            </div>
          )
        })}
      </div>
    </div>
  )
}

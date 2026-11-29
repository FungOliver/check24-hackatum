import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import './how.css'
import type { IndexEntry } from './Landing'
import { HeroStory } from './HeroStory'
import { Footer } from './Footer'
import { Nav } from './Nav'
import type { Report } from './types'

const REDUCED = typeof matchMedia !== 'undefined' && matchMedia('(prefers-reduced-motion: reduce)').matches

/** true once the element has scrolled into view (and stays true). */
function useInView<T extends Element>(threshold = 0.3): [React.RefObject<T | null>, boolean] {
  const ref = useRef<T>(null)
  const [seen, setSeen] = useState(REDUCED)
  useEffect(() => {
    if (seen || !ref.current) return
    const io = new IntersectionObserver(([e]) => e.isIntersecting && setSeen(true), { threshold })
    io.observe(ref.current)
    return () => io.disconnect()
  }, [seen, threshold])
  return [ref, seen]
}

/** A block that fades and rises in when it scrolls into view; children animate on `.in`. */
function Reveal(props: { className?: string; children: ReactNode; threshold?: number }) {
  const [ref, seen] = useInView<HTMLDivElement>(props.threshold)
  return (
    <div ref={ref} className={`reveal ${seen ? 'in' : ''} ${props.className ?? ''}`}>
      {props.children}
    </div>
  )
}

/** Counts from 0 to `to` once visible. */
function Count(props: { to: number }) {
  const [ref, seen] = useInView<HTMLSpanElement>(0.6)
  const [v, setV] = useState(REDUCED ? props.to : 0)
  useEffect(() => {
    if (!seen || REDUCED) return
    let raf = 0
    const t0 = performance.now()
    const tick = (t: number) => {
      const k = Math.min(1, (t - t0) / 1400)
      setV(Math.round(props.to * (1 - Math.pow(1 - k, 3))))
      if (k < 1) raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [seen, props.to])
  return <span ref={ref}>{v.toLocaleString()}</span>
}

// the gradient of the second title line, one segment per word (blue → purple → pink)
const STOPS = ['#0071e3', '#3f63ee', '#8a4dff', '#b33fc0', '#d63a8a', '#e3366f']

const d = (ms: number) => ({ animationDelay: `${ms}ms`, transitionDelay: `${ms}ms` }) as CSSProperties

// ------------------------------------------------------------------------------------------- folders → domains

const COLORS = ['#0071e3', '#8a4dff', '#ff9f0a']
const FOLDER_X = [20, 140, 260]
/** 18 files: 6 per folder. Two files of folder 0 belong to domain 1: they are the "misplaced" ones. */
const FILES = Array.from({ length: 18 }, (_, k) => {
  const folder = Math.floor(k / 6)
  const i = k % 6
  const domain = folder === 0 && i >= 4 ? 1 : folder
  return { k, folder, i, domain, misplaced: folder !== domain }
})
const CENTER = [
  [80, 115],
  [180, 115],
  [285, 115],
]
const members = [0, 1, 2].map((c) => FILES.filter((f) => f.domain === c))

function FoldersToDomains(props: { loop?: boolean }) {
  const [ref, seen] = useInView<HTMLDivElement>(0.4)
  const [domains, setDomains] = useState(false)
  useEffect(() => {
    if (!seen) return
    if (REDUCED) return setDomains(true)
    const first = window.setTimeout(() => setDomains(true), 900)
    const loop = props.loop ? window.setInterval(() => setDomains((x) => !x), 3600) : undefined
    return () => {
      window.clearTimeout(first)
      window.clearInterval(loop)
    }
  }, [seen, props.loop])

  const pos = (f: (typeof FILES)[number]) => {
    if (!domains) return [FOLDER_X[f.folder] + 25 + (f.i % 2) * 30, 70 + Math.floor(f.i / 2) * 38]
    const m = members[f.domain]
    const j = m.indexOf(f)
    const r = m.length > 6 ? 34 : 26
    const a = (2 * Math.PI * j) / m.length - Math.PI / 2
    return [CENTER[f.domain][0] + r * Math.cos(a), CENTER[f.domain][1] + r * Math.sin(a)]
  }
  return (
    <div ref={ref} className={`ftd ${domains ? 'domains' : 'folders'}`}>
      <svg viewBox="0 0 360 220" role="img" aria-label="Files move from their folders into domains">
        {FOLDER_X.map((x, k) => (
          <g key={k} className="folder">
            <rect x={x} y={40} width={80} height={145} rx={14} />
            <text x={x + 40} y={30}>
              folder {String.fromCharCode(65 + k)}
            </text>
          </g>
        ))}
        {CENTER.map(([x, y], k) => (
          <circle key={k} className="halo" cx={x} cy={y} r={members[k].length > 6 ? 54 : 44} style={{ fill: COLORS[k], ...d(k * 120) }} />
        ))}
        {FILES.map((f) => {
          const [x, y] = pos(f)
          return (
            <circle
              key={f.k}
              className={`file ${f.misplaced ? 'mis' : ''}`}
              r={8}
              style={{ transform: `translate(${x}px, ${y}px)`, fill: domains ? COLORS[f.domain] : '#c7c7cc', ...d(f.k * 35) }}
            />
          )
        })}
      </svg>
      <p className="ftd-cap">
        <span className="a">Folders: how the code is stored</span>
        <span className="b">Domains: how the code works together</span>
      </p>
    </div>
  )
}

// ------------------------------------------------------------------------------------------- small visuals

const CODE = [
  ['<?php', ''],
  ['namespace Shop\\Billing;', ''],
  ['', ''],
  ['use Shop\\Orders\\Order;', 'imp'],
  ['use Shop\\Orders\\OrderLine;', 'imp'],
  ['use Shop\\Framework\\Event;', 'imp'],
  ['', ''],
  ['class Invoice', ''],
  ['{', ''],
  ['    public function pay(Order $order) {}', ''],
  ['}', ''],
]

function CodeCard(props: { scan?: boolean; marks?: number[] }) {
  let imp = 0
  return (
    <div className={`code ${props.scan ? 'scan' : ''}`}>
      <div className="code-bar">
        <i />
        <i />
        <i />
        <span>src/Billing/Invoice.php</span>
      </div>
      <pre>
        {CODE.map(([t, kind], k) => (
          <div
            key={k}
            className={`ln ${kind} ${props.marks?.includes(k + 1) ? 'mark' : ''}`}
            style={kind === 'imp' ? d(500 + imp++ * 450) : props.marks?.includes(k + 1) ? d(2200 + k * 200) : undefined}
          >
            <span className="no">{k + 1}</span>
            {t || ' '}
          </div>
        ))}
      </pre>
    </div>
  )
}

function Commits() {
  const h = [5, 9, 4, 12, 7, 15, 6, 10, 13, 8, 11, 16, 9, 14, 7, 12]
  return (
    <div className="commits">
      {h.map((v, k) => (
        <i key={k} style={{ height: v * 5, ...d(300 + k * 60) }} />
      ))}
      <span>2 years of commits</span>
    </div>
  )
}

const NODES: [number, number][] = [
  [60, 50], [170, 35], [290, 60], [40, 150], [150, 120], [260, 160], [110, 190], [330, 130],
]
const IMPORTS = [[0, 1], [1, 2], [0, 4], [4, 5], [3, 4], [3, 6], [4, 6], [2, 7], [5, 7], [1, 4]]
const CHANGES = [[0, 3], [2, 5], [6, 5], [1, 7]]

function Graph() {
  const line = ([a, b]: number[]) => ({ x1: NODES[a][0], y1: NODES[a][1], x2: NODES[b][0], y2: NODES[b][1] })
  return (
    <svg className="graph-anim" viewBox="0 0 370 220" role="img" aria-label="Files connected by imports and by changes">
      {CHANGES.map((e, k) => (
        <line key={'c' + k} className="change" {...line(e)} style={d(1600 + k * 180)} />
      ))}
      {IMPORTS.map((e, k) => (
        <line key={'i' + k} className="imp" pathLength={1} {...line(e)} style={d(300 + k * 110)} />
      ))}
      {NODES.map(([x, y], k) => (
        <circle key={k} className="node" cx={x} cy={y} r={11} style={d(k * 70)} />
      ))}
    </svg>
  )
}

function Kinds() {
  return (
    <div className="kinds">
      <div className="kind-card">
        <svg viewBox="0 0 200 120">
          <rect className="box" x={10} y={20} width={70} height={80} rx={12} />
          <rect className="box" x={120} y={20} width={70} height={80} rx={12} />
          {[0, 1, 2].map((k) => (
            <line key={k} className="kline" pathLength={1} x1={55} y1={60} x2={140} y2={38 + k * 22} style={d(400 + k * 150)} />
          ))}
          <circle className="kfile bad" cx={45} cy={60} r={10} />
          {[0, 1, 2].map((k) => (
            <circle key={k} className="kfile" cx={150} cy={38 + k * 22} r={8} />
          ))}
        </svg>
        <h4>Misplaced</h4>
        <p>A file sits in one folder, but it works almost only with another folder.</p>
      </div>
      <div className="kind-card">
        <svg viewBox="0 0 200 120">
          {[8, 72, 136].map((x) => (
            <rect key={x} className="box" x={x} y={20} width={56} height={80} rx={12} />
          ))}
          <line className="kline" pathLength={1} x1={36} y1={50} x2={100} y2={70} style={d(400)} />
          <line className="kline" pathLength={1} x1={100} y1={70} x2={164} y2={45} style={d(550)} />
          <line className="kline" pathLength={1} x1={36} y1={50} x2={164} y2={80} style={d(700)} />
          {[
            [36, 50],
            [100, 70],
            [164, 45],
            [164, 80],
          ].map(([x, y], k) => (
            <circle key={k} className="kfile bad" cx={x} cy={y} r={8} style={d(k * 120)} />
          ))}
        </svg>
        <h4>Scattered</h4>
        <p>One tightly connected group of files is spread over many folders.</p>
      </div>
      <div className="kind-card">
        <svg viewBox="0 0 200 120">
          <defs>
            <marker id="ah" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto">
              <path d="M0 0L10 5L0 10z" fill="#8e8e93" />
            </marker>
            <marker id="ahr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto">
              <path d="M0 0L10 5L0 10z" fill="#d70015" />
            </marker>
          </defs>
          <rect className="box" x={10} y={20} width={60} height={80} rx={12} />
          <rect className="box" x={130} y={20} width={60} height={80} rx={12} />
          <text x={40} y={64}>App</text>
          <text x={160} y={64}>Core</text>
          <path className="main" d="M72 45 C100 30 100 30 126 45" markerEnd="url(#ah)" />
          <path className="backflow" d="M128 78 C100 95 100 95 74 78" markerEnd="url(#ahr)" />
        </svg>
        <h4>Against the direction</h4>
        <p>Two folders import each other. The small direction goes against the layers.</p>
      </div>
    </div>
  )
}

const CANDIDATES = [
  { t: 'Billing imports the internals of Orders', v: 'likely_violation', keep: true },
  { t: 'Catalog and Search import each other', v: 'unclear', keep: false },
  { t: 'Framework events list Checkout classes', v: 'likely_violation', keep: true },
  { t: 'System imports Product entities', v: 'likely_violation', keep: false },
]
const VERDICT: Record<string, string> = { likely_violation: 'Likely violation', unclear: 'Unclear' }

function Candidates(props: { review?: boolean }) {
  return (
    <ul className={`cands ${props.review ? 'review' : ''}`}>
      {CANDIDATES.map((c, k) => (
        <li key={k} className={c.keep ? 'keep' : 'drop'} style={d(k * 160)}>
          <span className="ct">{c.t}</span>
          <span className={`cb ${c.v}`} style={d(500 + k * 220)}>
            {VERDICT[c.v]}
          </span>
          {props.review && (
            <span className={`cr ${c.keep ? 'ok' : 'no'}`} style={d(1800 + k * 350)}>
              {c.keep ? '✓ Checked in code' : 'Discarded'}
            </span>
          )}
        </li>
      ))}
    </ul>
  )
}

function Plan() {
  const steps = [
    'Move OrderLine to a shared module.',
    'Replace the Order import with an interface.',
    'Remove the last Orders import from Billing.',
  ]
  return (
    <div className="plan-anim">
      <div className="start">
        Start with <code>src/Billing/Invoice.php</code>
      </div>
      <ol>
        {steps.map((s, k) => (
          <li key={k} style={d(400 + k * 380)}>
            <svg viewBox="0 0 24 24" className="tick">
              <circle cx="12" cy="12" r="11" />
              <path d="M7 12.5l3.2 3.2L17 9" pathLength={1} style={d(700 + k * 380)} />
            </svg>
            {s}
          </li>
        ))}
      </ol>
      <div className="done" style={d(1800)}>
        The work is complete when Billing has no import from Orders.
      </div>
    </div>
  )
}

/** Illustration of the drift history: Billing → Orders imports at the end of each month (made-up numbers). */
function History() {
  const v = [2, 2, 2, 3, 3, 3, 5, 5, 6, 8, 8, 9]
  const W = 360
  const H = 150
  const x = (i: number) => 14 + (i * (W - 50)) / (v.length - 1)
  const y = (n: number) => H - 22 - (n / 10) * (H - 40)
  const line = v.map((n, i) => `${i ? 'L' : 'M'}${x(i)},${y(n)}`).join('')
  return (
    <div className="hist-anim">
      <div className="hist-head">
        <span>Billing → Orders, imports per month</span>
        <span className="hist-chip" style={d(1500)}>
          ↑ Growing
        </span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} aria-hidden="true">
        <line x1={14} x2={W - 36} y1={y(0)} y2={y(0)} className="base" />
        <path d={`${line}L${x(v.length - 1)},${y(0)}L${x(0)},${y(0)}Z`} className="area" style={d(900)} />
        <path d={line} pathLength={1} className="hline" style={d(200)} />
        <circle cx={x(v.length - 1)} cy={y(v[v.length - 1])} r={5} className="hdot" style={d(1300)} />
        <text x={x(v.length - 1) + 10} y={y(v[v.length - 1]) + 4} className="hval" style={d(1300)}>
          9
        </text>
      </svg>
      <div className="hist-blame" style={d(1700)}>
        <b>5 of 9</b> import lines come from one commit: <code>Add invoice reminders (#412)</code>
      </div>
    </div>
  )
}

// ------------------------------------------------------------------------------------------- page

function Step(props: { n: number; title: string; children: ReactNode; visual: ReactNode; flip?: boolean }) {
  return (
    <section className={`step ${props.flip ? 'flip' : ''}`}>
      <Reveal className="step-text">
        <span className="step-no">{String(props.n).padStart(2, '0')}</span>
        <h2>{props.title}</h2>
        {props.children}
      </Reveal>
      <Reveal className="step-visual" threshold={0.35}>
        {props.visual}
      </Reveal>
    </section>
  )
}

export function HowItWorks(props: { repos: IndexEntry[] }) {
  const [example, setExample] = useState<Report | null>(null)
  const bar = useRef<HTMLDivElement>(null)

  useEffect(() => {
    // the example run: the analysed repository whose problems the reviewer checked most
    const names = props.repos.filter((r) => r.issues > 0).map((r) => r.name)
    if (!names.length) return
    Promise.all(names.map((n) => fetch(`./domains-data/${encodeURIComponent(n)}.json`).then((r) => r.json() as Promise<Report>).catch(() => null)))
      .then((all) => {
        const ok = all.filter((r): r is Report => !!r)
        ok.sort((a, b) => (b.stats.reviewed ?? 0) - (a.stats.reviewed ?? 0))
        setExample(ok[0] ?? null)
      })
  }, [props.repos])

  useEffect(() => {
    const on = () => {
      const h = document.documentElement
      const k = h.scrollTop / Math.max(1, h.scrollHeight - h.clientHeight)
      if (bar.current) bar.current.style.transform = `scaleX(${k})`
    }
    window.addEventListener('scroll', on, { passive: true })
    on()
    return () => window.removeEventListener('scroll', on)
  }, [])

  const s = example?.stats as (Report['stats'] & { candidates?: number }) | undefined

  return (
    <div className="how">
      <Nav page="how">
        <a className="navcta" href="?">
          Analyse a repository
        </a>
      </Nav>
      <div className="scrollbar" ref={bar} />

      <header className="how-hero">
        <p className="eyebrow hero-in" style={d(0)}>
          How it works
        </p>
        <h1 className="hero-title">
          <span className="line">
            {['Folders', 'store', 'the', 'code.'].map((w, k) => (
              <span key={k} className="w" style={d(120 + k * 90)}>
                {w}{' '}
              </span>
            ))}
          </span>
          <span className="line">
            {['Domains', 'show', 'how', 'it', 'works.'].map((w, k) => (
              <span key={k} className="w gw" style={{ ...d(520 + k * 90), backgroundImage: `linear-gradient(90deg, ${STOPS[k]}, ${STOPS[k + 1]})` }}>
                {w}{' '}
              </span>
            ))}
          </span>
        </h1>
        <p className="lede hero-in" style={d(1000)}>
          Domains finds the places where these two do not agree. Then it reads the code to make sure that each problem is real.
        </p>
        <div className="hero-in" style={d(1200)}>
          <HeroStory />
        </div>
        <a className="scroll-hint hero-in" style={d(1600)} href="#s1" aria-label="Scroll to the first step">
          <span />
        </a>
      </header>

      <div id="s1" />
      <Step n={1} title="Read the code and the history." visual={<div className="stack"><CodeCard /><Commits /></div>}>
        <p>
          Language plugins read every import line in Java, PHP, TypeScript and Python. Framework plugins mark configuration and
          wiring, because that code connects everything by design.
        </p>
        <p>The analysis also reads two years of commits: files that change together often belong together.</p>
      </Step>

      <Step n={2} flip title="Connect the files." visual={<Graph />}>
        <p>
          Each import becomes a <b className="c-imp">line between two files</b>. Files that often change in the same commit get a{' '}
          <b className="c-chg">second kind of line</b>.
        </p>
        <p>The result is one map of how strongly each file depends on each other file.</p>
      </Step>

      <Step n={3} title="Find the domains." visual={<FoldersToDomains />}>
        <p>
          A community detection algorithm (Louvain) groups the files that are strongly connected. Each group is a domain: the
          real structure of the code. The algorithm runs ten times with different starting points, so a result does not
          depend on chance.
        </p>
        <p>Most files stay with their folder. Some do not, and they are the interesting ones.</p>
      </Step>

      <Step n={4} flip title="Find where domains and folders disagree." visual={<Kinds />}>
        <p>Three exact rules find the candidates. Every number is a count of real import lines, not an estimate.</p>
        <p>
          A candidate stays only if most of the ten runs find it. The candidates are ranked by impact: how many files the
          wrong imports connect, and how often those files changed.
        </p>
      </Step>

      <Step n={5} title="Judge each candidate from the facts." visual={<Candidates />}>
        <p>
          A language model reads only the counted facts for each candidate. It gives a first verdict, a title and a short
          fix.
        </p>
        <p>This step sees no code, so it can be wrong. It removes nothing: the next step tests every candidate.</p>
      </Step>

      <Step n={6} flip title="Check each problem in the code." visual={<div className="stack"><CodeCard scan marks={[4, 10]} /><Candidates review /></div>}>
        <p>
          A stronger model gets tools to read files and search the repository. It treats the first verdict as a claim to test, and
          it must quote the lines of code that prove its decision.
        </p>
        <p>
          It confirms, corrects or discards each problem. The analysis compares each quote with the real line, and removes quotes
          that do not match.
        </p>
      </Step>

      <Step n={7} title="Get a plan for each problem." visual={<Plan />}>
        <p>You get the five problems with the highest impact. Each one has the file to change first, the steps, and a check that tells you when the work is complete.</p>
        <p>You can step through each file with a problem line. The page highlights the line and shows a short comment from the model under it.</p>
      </Step>

      <Step n={8} flip title="See how each problem changed." visual={<History />}>
        <p>
          The analysis counts the imports again at the end of each month of the last two years. It keeps the folders and
          domains of today, so the numbers compare. A renamed folder is not a change.
        </p>
        <p>
          Each problem shows if it is new, growing, stable or shrinking. Git blame names the commits that wrote its import lines.
        </p>
      </Step>

      {s && example && (
        <section className="funnel">
          <Reveal>
            <h2>One real run: {example.name}</h2>
            <div className="fun-row">
              <div>
                <b>
                  <Count to={s.files} />
                </b>
                <span>source files read</span>
              </div>
              <i className="arr">›</i>
              <div>
                <b>
                  <Count to={s.candidates ?? 0} />
                </b>
                <span>candidates found</span>
              </div>
              <i className="arr">›</i>
              <div>
                <b>
                  <Count to={s.reviewed ?? 0} />
                </b>
                <span>checked in the code</span>
              </div>
              <i className="arr">›</i>
              <div className="last">
                <b>
                  <Count to={example.issues.length} />
                </b>
                <span>problems shown</span>
              </div>
            </div>
            <a className="more" href={`?repo=${encodeURIComponent(example.name)}`}>
              See the result ›
            </a>
          </Reveal>
        </section>
      )}

      <section className="how-cta">
        <Reveal>
          <h2>Try it with your repository.</h2>
          <a className="cta" href="?">
            Analyse a repository
          </a>
        </Reveal>
      </section>
      <Footer />
    </div>
  )
}

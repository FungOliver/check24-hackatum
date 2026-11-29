import { useEffect, useRef, useState } from 'react'
import './landing.css'
import { Footer } from './Footer'
import { ANALYSIS_API, ANALYSIS_STAGE, DEFAULT_ANALYSIS_MODEL, MODELS, modelLabel, type AnalysisJob } from './models'
import { Nav } from './Nav'

export interface IndexEntry { name: string; sha: string; url?: string; date?: number; issues: number }

const open = (name: string, model?: string) => {
  const q = new URLSearchParams({ repo: name })
  if (model) q.set('model', model)
  location.href = `?${q}`
}

/** Start page: paste a GitHub link, follow the analysis, open the result. Lists the repositories already analysed. */
export function Landing(props: { repos: IndexEntry[] }) {
  const [url, setUrl] = useState('')
  const [model, setModel] = useState(DEFAULT_ANALYSIS_MODEL)
  const [job, setJob] = useState<AnalysisJob | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [now, setNow] = useState(() => Date.now())
  const timer = useRef<number | undefined>(undefined)

  useEffect(() => () => window.clearInterval(timer.current), [])

  const poll = (name: string, chosenModel: string) => {
    window.clearInterval(timer.current)
    const qs = `?model=${encodeURIComponent(chosenModel)}`
    timer.current = window.setInterval(async () => {
      setNow(Date.now())
      try {
        const r = await fetch(ANALYSIS_API + 'jobs/' + encodeURIComponent(name) + qs)
        if (!r.ok) return
        const j: AnalysisJob = await r.json()
        setJob(j)
        if (j.state === 'done') {
          window.clearInterval(timer.current)
          open(j.name, j.model ?? chosenModel)
        } else if (j.state === 'error') window.clearInterval(timer.current)
      } catch {
        /* the next poll tries again */
      }
    }, 1500)
  }

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setErr(null)
    if (!url.trim()) return
    try {
      const r = await fetch(ANALYSIS_API + 'analyze', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url, model }),
      })
      const body = await r.json().catch(() => ({}))
      if (!r.ok) {
        setErr(body.detail ?? 'The server did not accept the link.')
        return
      }
      if (body.state === 'done') return open(body.name, body.model ?? model)
      setJob(body)
      poll(body.name, body.model ?? model)
    } catch {
      setErr('The analysis server is not available. Start it with "uv run domains serve" in analyzer/.')
    }
  }

  const busy = job && (job.state === 'queued' || job.state === 'running')
  const at = job ? job.stages.indexOf(job.stage) : -1
  const secs = job?.started ? Math.max(0, Math.round(now / 1000 - job.started)) : 0
  const selectedModel = MODELS.find((m) => m.id === model)

  return (
    <div className="landing">
      <Nav page="home" />

      <section className="hero">
        <p className="eyebrow">Architecture review for any GitHub repository</p>
        <h1>
          Find where your code
          <br />
          <span className="grad">crosses its domains.</span>
        </h1>
        <p className="lede">
          Paste a link to a public repository. The analysis reads the imports and the history, finds the problems, and checks
          each problem in the code.
        </p>

        <form className="pill" onSubmit={submit}>
          <input
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://github.com/owner/repository"
            aria-label="GitHub repository link"
            disabled={!!busy}
            autoFocus
          />
          <button type="submit" disabled={!!busy || !url.trim()}>
            {busy ? 'Analysing…' : 'Analyse'}
          </button>
        </form>
        <div className="model-row">
          <span className="model-label">Model</span>
          <div className="seg" role="group" aria-label="Analysis model">
            {MODELS.map((m) => (
              <button
                key={m.id}
                type="button"
                className={model === m.id ? 'on' : ''}
                disabled={!!busy}
                title={m.hint}
                onClick={() => setModel(m.id)}
              >
                {m.label}
              </button>
            ))}
          </div>
          {selectedModel && <span className="model-hint">{selectedModel.hint}</span>}
        </div>
        {err && <p className="lerr">{err}</p>}

        {job && (
          <div className="progress">
            <div className="progress-head">
              <strong>
                {job.name}
                {job.model ? <span className="progress-model"> · {modelLabel(job.model)}</span> : null}
              </strong>
              <span>{job.state === 'queued' ? 'In the queue' : job.state === 'error' ? 'Stopped' : `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, '0')}`}</span>
            </div>
            <ol>
              {job.stages.map((s, k) => {
                const cls = job.state === 'error' && k === at ? 'fail' : k < at || job.state === 'done' ? 'done' : k === at ? 'now' : ''
                return (
                  <li key={s} className={cls}>
                    <span className="dot" />
                    {ANALYSIS_STAGE[s] ?? s}
                  </li>
                )
              })}
            </ol>
            {job.state === 'error' && <p className="lerr">{job.error}</p>}
            {busy && <p className="hint">A large repository can take some minutes. You can keep this page open.</p>}
          </div>
        )}
      </section>

      <section className="ltiles" id="how">
        <div className="ltile">
          <span className="num">1</span>
          <h3>Imports and history</h3>
          <p>The analysis reads every import and two years of commits. Files that change together form domains.</p>
        </div>
        <div className="ltile">
          <span className="num">2</span>
          <h3>Checked in the code</h3>
          <p>A reviewer reads the real code for each problem. It removes the false alarms and quotes the lines that prove the rest.</p>
        </div>
        <div className="ltile">
          <span className="num">3</span>
          <h3>A plan for each problem</h3>
          <p>You get the five most important problems. Each problem has the first file to change and the steps to fix it.</p>
        </div>
      </section>
      <p className="howlink">
        <a href="?page=how">See how it works in detail ›</a>
      </p>

      {props.repos.length > 0 && (
        <section className="recent" id="repos">
          <h2>Analysed repositories</h2>
          <div className="cards">
            {props.repos.map((r) => (
              <a key={r.name} className="rcard" href={`?repo=${encodeURIComponent(r.name)}`}>
                <strong>{r.name}</strong>
                <span>{r.url ? r.url.replace('https://github.com/', '') : `commit ${r.sha.slice(0, 8)}`}</span>
                <span className="count">
                  {r.issues} problem{r.issues === 1 ? '' : 's'} →
                </span>
              </a>
            ))}
          </div>
        </section>
      )}

      <Footer />
    </div>
  )
}

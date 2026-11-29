import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Footer } from '../Footer'
import { DEFAULT_CODEDRIFT_MODEL, MODELS, isKnownModel, modelLabel } from '../models'
import { Nav } from '../Nav'
import { RepoTabs } from '../RepoTabs'
import { CodeSheet } from './CodeSheet'
import './codedrift.css'
import { API, DEFAULT_CUTOFF, cutoffLabel, day, loadDrift, monthsBackDate, num, type Job } from './data'
import { DriftMap, type EdgeScope, type MapMode } from './DriftMap'
import { Hotspots } from './Hotspots'
import { Overview, type Open, type Tab } from './Overview'
import { StoryPanel } from './StoryPanel'
import { Timeline } from './Timeline'
import type { CodeRef, DriftData, Polarity } from './types'

const TABS: [Tab, string][] = [
  ['overview', 'Overview'],
  ['map', 'Architecture map'],
  ['hotspots', 'Hotspots'],
  ['timeline', 'Month by month'],
]
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/

const stageText = (stage: string, cutoff: string) => {
  const label = cutoffLabel(cutoff)
  const map: Record<string, string> = {
    history: `Get the commit history before ${label}`,
    before: `Read the code before ${label}`,
    after: 'Read the code as it is now',
    compare: 'Compare dependencies, hotspots and commits',
    judge: 'Write the verdict',
    write: 'Save the result',
  }
  return map[stage] ?? stage
}

type State =
  | { kind: 'loading' }
  | { kind: 'ready'; data: DriftData }
  | { kind: 'job'; job: Job }
  | { kind: 'offline' }
  | { kind: 'error'; message: string }

/** The "Code drift" page of one repository: before vs. after a chosen cutoff (default March 2025). The comparison runs
 *  on the analysis server when requested; later visits load the cached result. */
export function CodeDrift(props: { repo: string; repos: string[] }) {
  const { repo } = props
  const params = useMemo(() => new URLSearchParams(location.search), [])
  const initCutoff = params.get('cutoff')
  const initModel = params.get('model')
  const [cutoff, setCutoff] = useState<string>(() => (initCutoff && ISO_DATE.test(initCutoff) ? initCutoff : DEFAULT_CUTOFF))
  const [dateInput, setDateInput] = useState<string>(() => (initCutoff && ISO_DATE.test(initCutoff) ? initCutoff : DEFAULT_CUTOFF))
  const [refDate, setRefDate] = useState<string | undefined>(undefined)
  const [model, setModel] = useState<string>(() => (isKnownModel(initModel) ? initModel : DEFAULT_CODEDRIFT_MODEL))
  const [state, setState] = useState<State>({ kind: 'loading' })
  const [tab, setTab] = useState<Tab>(() => (TABS.some(([t]) => t === params.get('tab')) ? (params.get('tab') as Tab) : 'overview'))
  const [storyId, setStoryId] = useState<string | null>(() => params.get('story'))
  const [polarity, setPolarity] = useState<Polarity | 'all'>('all')
  const [query, setQuery] = useState('')
  const [side, setSide] = useState('')
  const [mode, setMode] = useState<MapMode>('diff')
  const [scope, setScope] = useState<EdgeScope>('top')
  const [code, setCode] = useState<CodeRef | null>(null)
  const [now, setNow] = useState(() => Date.now())
  const timer = useRef<number | undefined>(undefined)
  const reqId = useRef(0)

  const presets = useMemo(() => {
    const raw: { label: string; date: string; title: string }[] = [
      { label: '3m', date: monthsBackDate(3, refDate), title: '3 months back' },
      { label: '6m', date: monthsBackDate(6, refDate), title: '6 months back' },
      { label: '1y', date: monthsBackDate(12, refDate), title: '1 year back' },
      { label: 'Mar 2025', date: DEFAULT_CUTOFF, title: 'March 2025 (default)' },
      { label: '2y', date: monthsBackDate(24, refDate), title: '2 years back' },
      { label: '3y', date: monthsBackDate(36, refDate), title: '3 years back' },
    ]
    const seen = new Set<string>()
    return raw.filter((p) => {
      if (p.date === DEFAULT_CUTOFF && p.label !== 'Mar 2025') return false
      if (seen.has(p.date)) return false
      seen.add(p.date)
      return true
    })
  }, [refDate])

  const applyReady = useCallback((d: DriftData) => {
    setRefDate((prev) => prev ?? d.meta.after.commit_date)
    setState({ kind: 'ready', data: d })
  }, [])

  const show = useCallback(
    async (c: string, m: string, fresh = false, id?: number) => {
      const d = await loadDrift(repo, c, m, fresh)
      if (id !== undefined && reqId.current !== id) return null
      if (d) applyReady(d)
      return d
    },
    [repo, applyReady],
  )

  const poll = useCallback(
    (c: string, m: string, id: number) => {
      window.clearInterval(timer.current)
      const q = new URLSearchParams()
      if (c !== DEFAULT_CUTOFF) q.set('cutoff', c)
      if (m !== DEFAULT_CODEDRIFT_MODEL) q.set('model', m)
      const qs = q.toString() ? `?${q}` : ''
      timer.current = window.setInterval(async () => {
        if (reqId.current !== id) {
          window.clearInterval(timer.current)
          return
        }
        setNow(Date.now())
        try {
          const r = await fetch(API + encodeURIComponent(repo) + qs)
          if (!r.ok || reqId.current !== id) return
          const j: Job = await r.json()
          if (reqId.current !== id) return
          if (j.state === 'done') {
            window.clearInterval(timer.current)
            if (!(await show(c, m, true, id)) && reqId.current === id)
              setState({ kind: 'error', message: 'The comparison finished, but its result could not be loaded.' })
          } else {
            setState({ kind: 'job', job: j })
            if (j.state === 'error') window.clearInterval(timer.current)
          }
        } catch {
          /* the next poll tries again */
        }
      }, 1500)
    },
    [repo, show],
  )

  /** Ask the server to compare the repository (it answers at once if the result exists or a run is under way). */
  const start = useCallback(
    async (c: string, m: string, id?: number) => {
      const myId = id ?? ++reqId.current
      window.clearInterval(timer.current)
      try {
        const r = await fetch(API + encodeURIComponent(repo), {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ cutoff: c, model: m }),
        })
        if (reqId.current !== myId) return
        const body = await r.json().catch(() => null)
        if (reqId.current !== myId) return
        if (!body) return setState({ kind: 'offline' })
        if (!r.ok) return setState({ kind: 'error', message: body.detail ?? 'The server did not start the comparison.' })
        if ((c !== DEFAULT_CUTOFF && body.cutoff !== c) || (m !== DEFAULT_CODEDRIFT_MODEL && body.model !== m)) {
          return setState({
            kind: 'error',
            message: 'The running analysis server needs a restart to support this option. Restart "uv run domains serve" in analyzer/ and try again.',
          })
        }
        if (body.state === 'done') {
          if (!(await show(c, m, true, myId)) && reqId.current === myId) {
            setState({ kind: 'error', message: 'The comparison finished, but its result could not be loaded.' })
          }
          return
        }
        if (reqId.current !== myId) return
        setNow(Date.now())
        setState({ kind: 'job', job: body })
        poll(c, m, myId)
      } catch {
        if (reqId.current === myId) setState({ kind: 'offline' })
      }
    },
    [repo, show, poll],
  )

  // Load the stored result for (repo, cutoff, model), and only if there is none, start the comparison on the server.
  useEffect(() => {
    const id = ++reqId.current
    window.clearInterval(timer.current)
    loadDrift(repo, cutoff, model)
      .then((d) => {
        if (reqId.current !== id) return
        if (d) applyReady(d)
        else start(cutoff, model, id)
      })
      .catch(() => {
        if (reqId.current === id) start(cutoff, model, id)
      })
    return () => {
      window.clearInterval(timer.current)
    }
  }, [repo, cutoff, model, applyReady, start])

  const selectCutoff = (next: string) => {
    if (!ISO_DATE.test(next) || next === cutoff) return
    setStoryId(null)
    setCode(null)
    setDateInput(next)
    setState({ kind: 'loading' })
    setCutoff(next)
  }

  const selectModel = (nextModel: string) => {
    if (nextModel === model) return
    setStoryId(null)
    setCode(null)
    setState({ kind: 'loading' })
    setModel(nextModel)
  }

  const data = state.kind === 'ready' ? state.data : null
  const sides = useMemo(() => (data ? [...new Set(data.graph_diff.modules.map((m) => m.side))].filter((s) => s !== 'other').sort().reverse() : []), [data])
  const story = useMemo(() => data?.drift_stories.find((s) => s.id === storyId) ?? null, [data, storyId])

  // the side shown: the selected story's, else the one picked, else the side with the most stories
  const mainSide = useMemo(() => {
    const n = (s: string) => data?.drift_stories.filter((x) => x.side === s).length ?? 0
    return [...sides].sort((a, b) => n(b) - n(a))[0] ?? ''
  }, [data, sides])
  const shownSide = story && sides.includes(story.side) ? story.side : sides.includes(side) ? side : mainSide

  useEffect(() => {
    const q = new URLSearchParams({ repo, page: 'codedrift' })
    if (cutoff !== DEFAULT_CUTOFF) q.set('cutoff', cutoff)
    if (model !== DEFAULT_CODEDRIFT_MODEL) q.set('model', model)
    if (tab !== 'overview') q.set('tab', tab)
    if (tab === 'map' && storyId) q.set('story', storyId)
    history.replaceState(null, '', `?${q}`)
  }, [repo, cutoff, model, tab, storyId])

  const open: Open = (t, opts) => {
    setTab(t)
    setStoryId(opts?.story ?? null)
    if (opts?.polarity) setPolarity(opts.polarity)
    if (opts?.story) setPolarity('all')
    window.scrollTo({ top: 0 })
  }

  const meta = data?.meta
  const commit = (sha: string) => (meta?.url ? `${meta.url}/commit/${sha}` : undefined)
  const job = state.kind === 'job' ? state.job : null
  const busy = !!(job && (job.state === 'queued' || job.state === 'running'))
  const at = job ? job.stages.indexOf(job.stage) : -1
  const secs = job?.started ? Math.max(0, Math.round(now / 1000 - job.started)) : 0
  const maxDate = refDate ?? new Date(now).toISOString().slice(0, 10)
  const activeLabel = cutoffLabel(cutoff)

  return (
    <>
      <Nav page="report">
        <select value={repo} aria-label="Repository" onChange={(e) => (location.href = `?repo=${encodeURIComponent(e.target.value)}&page=codedrift`)}>
          {(props.repos.includes(repo) ? props.repos : [repo, ...props.repos]).map((r) => (
            <option key={r}>{r}</option>
          ))}
        </select>
        <a className="navcta" href="?">
          New analysis
        </a>
      </Nav>
      <main className={`cd ${tab === 'map' && data ? 'cd-wide cd-compact' : ''}`}>
        <header className="phead">
          <RepoTabs repo={repo} active="codedrift" />
          <p className="eyebrow">{repo}</p>
          <h1>Code drift</h1>
          <p className="sub">
            {cutoff === DEFAULT_CUTOFF
              ? 'Did the architecture get better or worse once AI coding tools arrived? The last commit before March 2025, compared with today.'
              : `How did the architecture change since ${activeLabel}? The last commit before ${activeLabel}, compared with today.`}
          </p>
          <div className="cd-controls">
            <div className="cd-ctrl-group">
              <span className="ctrl-label">Compare since</span>
              <div className="seg cd-presets" role="group" aria-label="Comparison time back">
                {presets.map((p) => (
                  <button
                    key={p.label}
                    type="button"
                    className={cutoff === p.date ? 'on' : ''}
                    disabled={busy}
                    title={`${p.title} (${p.date})`}
                    onClick={() => selectCutoff(p.date)}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
              <form
                className="cd-date-form"
                onSubmit={(e) => {
                  e.preventDefault()
                  selectCutoff(dateInput)
                }}
              >
                <input
                  type="date"
                  className="cd-date"
                  aria-label="Custom cutoff date"
                  value={dateInput}
                  max={maxDate}
                  disabled={busy}
                  onChange={(e) => setDateInput(e.target.value)}
                />
                {dateInput !== cutoff && ISO_DATE.test(dateInput) && (
                  <button type="submit" className="cd-apply" disabled={busy}>
                    Compare
                  </button>
                )}
              </form>
            </div>
            <div className="cd-ctrl-group">
              <label className="ctrl-label" htmlFor="cd-model">
                Model
              </label>
              <select
                id="cd-model"
                aria-label="Code drift model"
                value={model}
                disabled={busy}
                onChange={(e) => selectModel(e.target.value)}
              >
                {MODELS.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.label}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </header>

        {meta && (
          <p className="meta">
            <a href={commit(meta.before.sha)} target="_blank" rel="noreferrer">
              {meta.before.sha.slice(0, 8)}
            </a>{' '}
            of {day(meta.before.commit_date)} ({num(meta.before.files)} files) →{' '}
            <a href={commit(meta.after.sha)} target="_blank" rel="noreferrer">
              {meta.after.sha.slice(0, 8)}
            </a>{' '}
            of {day(meta.after.commit_date)} ({num(meta.after.files)} files)
            {meta.scope?.config === 'auto' && meta.scope.languages.length > 0 && <span> · {new Intl.ListFormat('en', { type: 'conjunction' }).format(meta.scope.languages)} code only, grouped by folder</span>}
          </p>
        )}

        {state.kind === 'loading' && <p className="empty">Loading…</p>}
        {state.kind === 'offline' && (
          <p className="empty">
            The comparison for {activeLabel} has not run for {repo} yet. It runs on the analysis server: start it with <code>uv run domains serve</code> in analyzer/ (or run{' '}
            <code>
              uv run domains codedrift {repo}
              {cutoff !== DEFAULT_CUTOFF ? ` --cutoff ${cutoff}` : ''}
            </code>
            ) and open this page again.
          </p>
        )}
        {state.kind === 'error' && (
          <div className="empty">
            <p className="lerr">{state.message}</p>
            <button className="cd-retry" onClick={() => start(cutoff, model)}>
              Try again
            </button>
          </div>
        )}
        {job && (
          <div className="progress">
            <div className="progress-head">
              <strong>
                Comparing {repo}
                <span className="progress-model">
                  {' '}
                  · {activeLabel}
                  {job.model ? ` · ${modelLabel(job.model)}` : ''}
                </span>
              </strong>
              <span>{job.state === 'queued' ? 'In the queue' : job.state === 'error' ? 'Stopped' : `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, '0')}`}</span>
            </div>
            <ol>
              {job.stages.map((s, k) => {
                const cls = job.state === 'error' && k === at ? 'fail' : k < at || job.state === 'done' ? 'done' : k === at ? 'now' : ''
                return (
                  <li key={s} className={cls}>
                    <span className="dot" />
                    {stageText(s, cutoff)}
                  </li>
                )
              })}
            </ol>
            {job.state === 'error' && (
              <>
                <p className="lerr">{job.error}</p>
                <button className="cd-retry" onClick={() => start(cutoff, model)}>
                  Try again
                </button>
              </>
            )}
            {busy && <p className="hint">Each cutoff date is cached once computed. A large repository takes a few minutes; you can keep the page open.</p>}
          </div>
        )}

        {data && (
          <>
            <div className="cd-tabs">
              <div className="seg" role="tablist" aria-label="Views">
                {TABS.map(([t, label]) => (
                  <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? 'on' : ''} onClick={() => open(t)}>
                    {label}
                  </button>
                ))}
              </div>
            </div>

            {tab === 'overview' && <Overview data={data} open={open} code={setCode} />}
            {tab === 'map' && (
              <div className="cd-explorer">
                <DriftMap
                  modules={data.graph_diff.modules}
                  edges={data.graph_diff.module_edges}
                  stories={data.drift_stories}
                  side={shownSide}
                  sides={sides}
                  beforeDate={data.meta.before.commit_date}
                  afterDate={data.meta.after.commit_date}
                  mode={mode}
                  scope={scope}
                  polarity={polarity}
                  story={story}
                  onSide={(s) => {
                    setSide(s)
                    setStoryId(null)
                  }}
                  onMode={setMode}
                  onScope={setScope}
                  onModule={(id) => {
                    setStoryId(null)
                    setQuery(id)
                  }}
                />
                <StoryPanel
                  stories={data.drift_stories.filter((s) => s.side === shownSide || s.side === 'other')}
                  meta={data.meta}
                  story={story}
                  polarity={polarity}
                  query={query}
                  onQuery={setQuery}
                  onStory={(id) => {
                    if (story) setSide(shownSide) // stay on this side after closing the story
                    setStoryId(id)
                  }}
                  onPolarity={setPolarity}
                  code={setCode}
                />
              </div>
            )}
            {tab === 'hotspots' && <Hotspots data={data} code={setCode} />}
            {tab === 'timeline' && <Timeline data={data} />}
          </>
        )}
      </main>
      <Footer />
      {code && data && <CodeSheet key={`${code.snapshot}:${code.file}:${code.start}`} repo={repo} meta={data.meta} code={code} onClose={() => setCode(null)} />}
    </>
  )
}

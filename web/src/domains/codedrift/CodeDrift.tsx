import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Footer } from '../Footer'
import { Nav } from '../Nav'
import { RepoTabs } from '../RepoTabs'
import { CodeSheet } from './CodeSheet'
import './codedrift.css'
import { API, day, loadDrift, num, type Job } from './data'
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
const STAGE: Record<string, string> = {
  history: 'Get the history back to early 2024',
  before: 'Read the code as of February 2025',
  after: 'Read the code as it is now',
  compare: 'Compare dependencies, hotspots and commits',
  judge: 'Write the verdict',
  write: 'Save the result',
}

type State =
  | { kind: 'loading' }
  | { kind: 'ready'; data: DriftData }
  | { kind: 'job'; job: Job }
  | { kind: 'offline' }
  | { kind: 'error'; message: string }

/** The "Code drift" page of one repository: before vs. after March 2025. The comparison runs on the analysis server the
 *  first time someone opens this page for the repository (never as part of the domain analysis); later visits load it. */
export function CodeDrift(props: { repo: string; repos: string[] }) {
  const { repo } = props
  const params = useMemo(() => new URLSearchParams(location.search), [])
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

  const show = useCallback(async () => {
    const d = await loadDrift(repo)
    if (d) setState({ kind: 'ready', data: d })
    return d
  }, [repo])

  const poll = useCallback(() => {
    window.clearInterval(timer.current)
    timer.current = window.setInterval(async () => {
      setNow(Date.now())
      try {
        const r = await fetch(API + encodeURIComponent(repo))
        if (!r.ok) return
        const j: Job = await r.json()
        if (j.state === 'done') {
          window.clearInterval(timer.current)
          if (!(await show())) setState({ kind: 'error', message: 'The comparison finished, but its result could not be loaded.' })
        } else {
          setState({ kind: 'job', job: j })
          if (j.state === 'error') window.clearInterval(timer.current)
        }
      } catch {
        /* the next poll tries again */
      }
    }, 1500)
  }, [repo, show])

  /** Ask the server to compare the repository (it answers at once if the result exists or a run is under way). */
  const start = useCallback(async () => {
    try {
      const r = await fetch(API + encodeURIComponent(repo), { method: 'POST' })
      const body = await r.json().catch(() => null)
      if (!body) return setState({ kind: 'offline' })
      if (!r.ok) return setState({ kind: 'error', message: body.detail ?? 'The server did not start the comparison.' })
      if (body.state === 'done' && (await show())) return
      setState({ kind: 'job', job: body })
      poll()
    } catch {
      setState({ kind: 'offline' })
    }
  }, [repo, show, poll])

  // Opening the page is the request: load the stored result, and only if there is none, start the comparison.
  useEffect(() => {
    let live = true
    loadDrift(repo)
      .then((d) => {
        if (!live) return
        if (d) setState({ kind: 'ready', data: d })
        else start()
      })
      .catch(() => {
        if (live) start()
      })
    return () => {
      live = false
      window.clearInterval(timer.current)
    }
  }, [repo, start])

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
    if (tab !== 'overview') q.set('tab', tab)
    if (tab === 'map' && storyId) q.set('story', storyId)
    history.replaceState(null, '', `?${q}`)
  }, [repo, tab, storyId])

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
  const busy = job && (job.state === 'queued' || job.state === 'running')
  const at = job ? job.stages.indexOf(job.stage) : -1
  const secs = job?.started ? Math.max(0, Math.round(now / 1000 - job.started)) : 0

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
          <p className="sub">Did the architecture get better or worse once AI coding tools arrived? The last commit before March 2025, compared with today.</p>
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
            {meta.scope?.config === 'auto' && meta.scope.languages.length > 0 && <span> · {meta.scope.languages.join(' and ')} code only, grouped by folder</span>}
          </p>
        )}

        {state.kind === 'loading' && <p className="empty">Loading…</p>}
        {state.kind === 'offline' && (
          <p className="empty">
            The comparison has not run for {repo} yet. It runs on the analysis server: start it with <code>uv run domains serve</code> in analyzer/ (or run{' '}
            <code>uv run domains codedrift {repo}</code>) and open this page again.
          </p>
        )}
        {state.kind === 'error' && (
          <div className="empty">
            <p className="lerr">{state.message}</p>
            <button className="cd-retry" onClick={start}>
              Try again
            </button>
          </div>
        )}
        {job && (
          <div className="progress">
            <div className="progress-head">
              <strong>Comparing {repo}</strong>
              <span>{job.state === 'queued' ? 'In the queue' : job.state === 'error' ? 'Stopped' : `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, '0')}`}</span>
            </div>
            <ol>
              {job.stages.map((s, k) => {
                const cls = job.state === 'error' && k === at ? 'fail' : k < at || job.state === 'done' ? 'done' : k === at ? 'now' : ''
                return (
                  <li key={s} className={cls}>
                    <span className="dot" />
                    {STAGE[s] ?? s}
                  </li>
                )
              })}
            </ol>
            {job.state === 'error' && (
              <>
                <p className="lerr">{job.error}</p>
                <button className="cd-retry" onClick={start}>
                  Try again
                </button>
              </>
            )}
            {busy && <p className="hint">This runs once per repository, the first time this page is opened. A large repository takes a few minutes; you can keep the page open.</p>}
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

import { useEffect, useMemo, useState } from 'react'
import { AiRiskView } from './components/AiRiskView'
import { CodeDrawer } from './components/CodeDrawer'
import { DriftMap, type EdgeScope, type MapMode } from './components/DriftMap'
import { DriftPanel } from './components/DriftPanel'
import { HotspotsView } from './components/HotspotsView'
import { OverviewView } from './components/OverviewView'
import { TimelineChart } from './components/TimelineChart'
import { loadDrift, loadIndex } from './data'
import type { CodeRef, DriftData, Polarity, RepoIndexEntry } from './types'

type PageTab = 'overview' | 'drift' | 'hotspots' | 'ai-risk' | 'timeline'

interface Route {
  dir?: string
  tab: PageTab
  storyId?: string
}

function parseHash(): Route {
  const parts = location.hash.replace(/^#\/?/, '').split('/')
  const dir = parts[0] || undefined
  const tabRaw = parts[1] as PageTab | undefined
  const tab: PageTab =
    tabRaw === 'drift' || tabRaw === 'hotspots' || tabRaw === 'ai-risk' || tabRaw === 'timeline'
      ? tabRaw
      : 'overview'
  const storyId = parts[2] || undefined
  return { dir, tab, storyId }
}

function go(r: Route) {
  let h = `#/${r.dir ?? ''}/${r.tab}`
  if (r.storyId && r.tab === 'drift') h += `/${r.storyId}`
  if (location.hash !== h) location.hash = h
}

export default function App() {
  const [route, setRoute] = useState<Route>(parseHash())
  const [index, setIndex] = useState<RepoIndexEntry[]>([])
  const [data, setData] = useState<DriftData | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [side, setSide] = useState('server')
  const [mapMode, setMapMode] = useState<MapMode>('diff')
  const [edgeScope, setEdgeScope] = useState<EdgeScope>('top')
  const [polarityFilter, setPolarityFilter] = useState<Polarity | 'all'>('all')
  const [code, setCode] = useState<CodeRef | null>(null)

  useEffect(() => {
    const onHash = () => setRoute(parseHash())
    addEventListener('hashchange', onHash)
    return () => removeEventListener('hashchange', onHash)
  }, [])

  useEffect(() => {
    loadIndex()
      .then((idx) => {
        setIndex(idx)
        const cur = parseHash()
        if (!cur.dir && idx.length) go({ dir: idx[0].dir, tab: cur.tab })
      })
      .catch((e) => setError(String(e)))
  }, [])

  useEffect(() => {
    if (!route.dir) return
    setData(null)
    setCode(null)
    loadDrift(route.dir)
      .then((d) => {
        setData(d)
        const sides = [...new Set(d.graph_diff.modules.map((m) => m.side))].filter((s) => s !== 'other').sort()
        setSide((s) => (sides.includes(s) ? s : sides[sides.length - 1] ?? 'server'))
      })
      .catch((e) => setError(String(e)))
  }, [route.dir])

  const sides = useMemo(
    () => (data ? [...new Set(data.graph_diff.modules.map((m) => m.side))].filter((s) => s !== 'other').sort().reverse() : []),
    [data],
  )

  const selectedStory = useMemo(
    () => data?.drift_stories.find((s) => s.id === route.storyId) ?? null,
    [data, route.storyId],
  )

  useEffect(() => {
    if (selectedStory && selectedStory.side && selectedStory.side !== 'other') {
      setSide(selectedStory.side)
    }
  }, [selectedStory])

  if (error) {
    return (
      <div className="page-container">
        <div className="card">
          Could not load analysis data: {error}. Run <code>uv run codedrift analyze &lt;repo&gt;</code> in{' '}
          <code>bonus/analyzer/</code> first.
        </div>
      </div>
    )
  }
  if (!data || !route.dir) {
    return (
      <div className="page-container">
        <div className="muted">Loading codedrift…</div>
      </div>
    )
  }

  const dir = route.dir

  return (
    <div className={`app-shell ${route.tab === 'drift' ? 'locked' : ''}`}>
      <header className="topbar">
        <div className="top-left">
          <span className="brand">codedrift</span>
          <select
            className="repo-select"
            value={dir}
            onChange={(e) => go({ dir: e.target.value, tab: route.tab })}
            aria-label="Repository"
          >
            {index.map((r) => (
              <option key={r.dir} value={r.dir}>
                {r.repo}
              </option>
            ))}
          </select>
        </div>

        <nav className="segmented" role="tablist" aria-label="Views">
          {(
            [
              ['overview', 'Overview'],
              ['drift', 'Drift'],
              ['hotspots', 'Hotspots'],
              ['ai-risk', 'AI Risk'],
              ['timeline', 'Timeline'],
            ] as [PageTab, string][]
          ).map(([id, label]) => (
            <button key={id} role="tab" className={route.tab === id ? 'on' : ''} onClick={() => go({ dir, tab: id })}>
              {label}
            </button>
          ))}
        </nav>

        <div className="top-right">
          <a href={`${import.meta.env.BASE_URL}${dir}/drift_report.md`} target="_blank" rel="noreferrer" className="report-link">
            Report ↗
          </a>
        </div>
      </header>

      {route.tab === 'overview' && (
        <OverviewView
          data={data}
          onNavigate={(tab, storyId) => go({ dir, tab, storyId })}
          onCode={setCode}
        />
      )}

      {route.tab === 'drift' && (
        <main className="drift-explorer">
          <DriftMap
            modules={data.graph_diff.modules}
            edges={data.graph_diff.module_edges}
            stories={data.drift_stories}
            side={side}
            sides={sides}
            beforeDate={data.meta.before.commit_date}
            afterDate={data.meta.after.commit_date}
            mode={mapMode}
            edgeScope={edgeScope}
            polarityFilter={polarityFilter}
            selectedStory={selectedStory}
            onSide={setSide}
            onMode={setMapMode}
            onEdgeScope={setEdgeScope}
          />
          <DriftPanel
            stories={data.drift_stories}
            summary={data.drift_summary}
            selectedStory={selectedStory}
            polarityFilter={polarityFilter}
            meta={data.meta}
            onSelectStory={(id) => go({ dir, tab: 'drift', storyId: id ?? undefined })}
            onFilterPolarity={setPolarityFilter}
            onCode={setCode}
          />
        </main>
      )}

      {route.tab === 'hotspots' && <HotspotsView data={data} onCode={setCode} />}
      {route.tab === 'ai-risk' && <AiRiskView data={data} />}
      {route.tab === 'timeline' && <TimelineChart data={data} />}

      {code && <CodeDrawer dir={dir} meta={data.meta} code={code} onClose={() => setCode(null)} />}
    </div>
  )
}

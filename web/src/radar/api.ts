// Types and fetchers for the radar API (analyzer/src/radar/api.py).

export interface Snapshot {
  id: number
  sha: string
  date: number
  tier: string
  status?: string
  author: string
  message: string
}

export interface ViewInfo {
  name: string
  title: string
  question: string
  child: string | null
  version: number
}

export interface Meta {
  name: string
  repo: string
  snapshots: Snapshot[]
  views: ViewInfo[]
  jobs: Record<string, number>
  facts: { file_versions: number; commits: number }
}

export interface Unit {
  uid: string
  name: string
  kind: string
  purpose: string
  layer: number | null
  globs: string[]
  kloc: number
  kloc_eff: number | null
  absolute: number
  relative: number
  rank_abs: number | null
  rank_rel: number | null
  categories: Record<string, number>
  kinds: Record<string, number>
  test: { kloc?: number; absolute?: number; relative?: number }
  generated: { kloc?: number; files?: number; share?: number }
  langs: Record<string, number>
  files: number
  depth: DepthDecision | null
}

// Split this unit further? Decided by a human override, the deterministic floor/ceiling, the LLM, or a size default.
export interface DepthDecision {
  deeper: boolean
  source: 'human' | 'floor' | 'size' | 'llm' | 'default'
  reason: string
  kloc: number
  parts: number
  child: string | null
  override?: number
}

export interface Crumb {
  scope: string
  name: string
  label: string
}

export interface UnitEdge {
  from: string
  to: string
  weight: number
  types: Record<string, number>
  confidence: number
  undirected: boolean
  samples: [string, string, string, string][]
}

export interface Problem {
  id: number
  category: string
  kind: string
  severity: number
  units?: string[]
  files: string[]
  detail: Record<string, unknown>
  analyser: string
  level: string
}

export interface Scoring {
  k?: number
  weights: Record<string, number>
  normalisation?: { mode?: string; factors?: Record<string, number> }
}

export interface PartitionInfo {
  id: number
  version: number
  source: string
  style: string
  confidence: number
  validation: Record<string, unknown>
  active: boolean
  created: number
  author: string | null
  reason: string | null
}

export interface ViewData {
  view: { name: string; title: string; question: string; child: string | null; edges: string[]; analysers: string[]; scoring: Scoring; version: number }
  scope: string
  mode: string
  parent: { view: string; scope: string; uid: string; name: string } | null
  breadcrumb: Crumb[]
  depth: number
  label: string
  snapshot: Snapshot
  partition: PartitionInfo
  units: Unit[]
  edges: UnitEdge[]
  problems: Problem[]
  previous_snapshot: number | null
}

// [snapshot id, absolute, relative, rank_abs, rank_rel, kloc]
export type Point = [number, number, number, number | null, number | null, number]

export interface Series {
  snapshots: Snapshot[]
  units: { uid: string; name: string; kind: string; points: Point[] }[]
  events: { snapshot: number; from_partition: number; to_partition: number; relations: { old_uid: string; new_uid: string; overlap: number; relation: string }[] }[]
  mode: string
}

export interface UnitDetail {
  uid: string
  name: string
  kind: string
  globs: string[]
  purpose: string
  snapshot: Snapshot
  findings: Problem[]
  files: { path: string; lang: string; role: string; kind: string; ncloc: number; churn: number }[]
  file_count: number
}

export interface PartitionVersion extends PartitionInfo {
  snapshot: number | null
  input_hash: string
  units: { uid: string; name: string; kind: string; layer: number | null; purpose: string; globs: string[] }[]
  lineage: { old_partition: number; old_uid: string | null; new_uid: string | null; overlap: number; relation: string }[]
}

export interface Override {
  id: number
  view: string
  scope: string
  kind: string
  payload: Record<string, unknown>
  author: string
  reason: string
  created: number
  reverted: number | null
}

export interface ConfigData {
  config: { scoring: Scoring; [k: string]: unknown }
  version: number
  history: { version: number; created: number; author: string; reason: string }[]
}

export interface Calibration {
  error?: string
  units: string[]
  spearman_current: number | null
  spearman_absolute: number | null
  spearman_suggested: number | null
  metric: string
  current_weights: Record<string, number>
  suggested_weights: Record<string, number>
  fitted_kinds: string[]
  note: string
}

export interface Cochange {
  period: string
  start: number
  end: number
  commits: number
  skipped_large: number
  skipped: { bots: number; large: number; refactor: number }
  largest_skipped: { sha: string; files: number; reason: string; message: string }[]
  skip_refactors: boolean
  max_files: number
  files: { path: string; commits: number }[]
  pairs: [number, number, number][] // [file index, file index, commits that changed both]
  commit_files: number[][] // file indexes of every counted commit
}

export interface AuditRow {
  id: number
  ts: number
  author: string | null
  reason: string | null
  action: string
  payload: unknown
}

export interface RepoSummary {
  name: string
  url: string | null
  status: 'cloning' | 'queued' | 'analysing' | 'paused' | 'ready' | 'error'
  message: string
  snapshots_done: number
  snapshots_total: number
  jobs_queued: number
  running: { kind: string; payload: string } | null
  latest: { sha: string; date: number } | null
}

export interface ReposData {
  repos: RepoSummary[]
  llm: { model: string; calls: number; cached: number; cost_usd: number; budget_usd: number; available: boolean; errors: string[] }
  structure_paused: boolean
}

// every per-repository call goes to api/r/<repo>/...
let REPO = ''
export const setRepo = (r: string) => { REPO = r }
const R = () => `api/r/${encodeURIComponent(REPO)}/`

async function get<T>(url: string): Promise<T> {
  const r = await fetch(url)
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`)
  return r.json() as Promise<T>
}

async function send<T>(method: string, url: string, body: unknown): Promise<T> {
  const r = await fetch(url, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`)
  return r.json() as Promise<T>
}

const q = (o: Record<string, string | number | undefined | null>) =>
  new URLSearchParams(Object.entries(o).filter(([, v]) => v !== undefined && v !== null && v !== '').map(([k, v]) => [k, String(v)])).toString()

export const api = {
  repos: () => get<ReposData>('api/repos'),
  cochangeLouvain: (period: string, snapshot: number | undefined, maxFiles: number, skipRefactors: boolean, resolution: number) =>
    get<{ resolution: number; community: number[] }>(`${R()}cochange/louvain?${q({ period, snapshot, max_files: maxFiles, skip_refactors: skipRefactors ? 'true' : undefined, resolution })}`),
  cochange: (period: string, snapshot: number | undefined, maxFiles: number, skipRefactors: boolean) =>
    get<Cochange>(`${R()}cochange?${q({ period, snapshot, max_files: maxFiles, skip_refactors: skipRefactors ? 'true' : undefined })}`),
  setStructurePaused: (paused: boolean) => send<{ paused: boolean }>('POST', 'api/structure', { paused }),
  addRepo: (url: string) => send<RepoSummary>('POST', 'api/repos', { url }),
  meta: () => get<Meta>(`${R()}meta`),
  view: (view: string, scope: string, snapshot: number | undefined, mode: string) => get<ViewData>(`${R()}view?${q({ view, scope, snapshot, mode })}`),
  series: (view: string, scope: string, mode: string, start?: number, end?: number) => get<Series>(`${R()}series?${q({ view, scope, mode, start, end })}`),
  unit: (view: string, scope: string, uid: string, snapshot: number | undefined, mode: string) => get<UnitDetail>(`${R()}unit?${q({ view, scope, uid, snapshot, mode })}`),
  partition: (view: string, scope: string) => get<{ versions: PartitionVersion[]; overrides: Override[] }>(`${R()}partition?${q({ view, scope })}`),
  config: (view: string) => get<ConfigData>(`${R()}config/${view}`),
  audit: () => get<AuditRow[]>(`${R()}audit?limit=50`),
  source: (path: string, snapshot?: number) => fetch(`${R()}source?${q({ path, snapshot })}`).then((r) => (r.ok ? r.text() : Promise.reject(new Error(String(r.status))))),
  addOverride: (o: { view: string; scope: string; kind: string; payload: Record<string, unknown>; author: string; reason: string }) => send<{ id: number; job: number }>('POST', `${R()}override`, o),
  revertOverride: (id: number, author: string, reason: string) => send<{ job: number }>('POST', `${R()}override/${id}/revert`, { author, reason }),
  putConfig: (view: string, config: Record<string, unknown>, author: string, reason: string) => send<{ version: number; job: number }>('PUT', `${R()}config/${view}`, { config, author, reason }),
  calibrate: (view: string, scope: string, ranking: string[], metric: string) => send<Calibration>('POST', `${R()}calibrate`, { view, scope, ranking, metric }),
  resplit: (view: string, scope: string, author: string, reason: string) => send<{ job: number }>('POST', `${R()}resplit`, { view, scope, author, reason }),
  revertConfig: (view: string, version: number, author: string, reason: string) => send<{ version: number }>('POST', `${R()}config/${view}/revert/${version}`, { author, reason }),
}

export const VIEW = 'level'

export const DEPTH_SOURCE: Record<string, string> = {
  human: 'human edit',
  floor: 'too small',
  size: 'large',
  llm: 'LLM',
  default: 'size default',
}

export const CATEGORY: Record<string, string> = {
  C1: 'Dependency cycles',
  C2: 'Layer / rule violations',
  C3: 'Coupling',
  C4: 'Oversized modules',
  C5: 'Complexity concentration',
  C6: 'Duplication',
  C7: 'Dead modules',
  C8: 'Hotspots & change coupling',
}

export const KIND: Record<string, string> = {
  cycle: 'Cycle',
  layer_violation: 'Layer violation',
  forbidden_dependency: 'Forbidden direction',
  hub: 'Hub unit',
  high_coupling: 'High coupling',
  unstable_foundation: 'Unstable foundation',
  god_module: 'Oversized module',
  complexity: 'Complexity concentration',
  duplication_block: 'Duplicated block',
  duplication_across_units: 'Duplication across units',
  dead_module: 'Dead module',
  hotspot: 'Hotspot',
  change_coupling: 'Change coupling',
}

export const EDGE_TYPE: Record<string, string> = {
  code_import: 'Code import',
  build_dependency: 'Build dependency',
  api_call: 'API call',
  messaging: 'Messaging',
  shared_db: 'Shared database',
  manual: 'Manual edge',
}

export const fmtDate = (t: number) => new Date(t * 1000).toISOString().slice(0, 10)
export const fmt = (x: number | null | undefined, d = 1) => (x === null || x === undefined ? '–' : x.toFixed(d))

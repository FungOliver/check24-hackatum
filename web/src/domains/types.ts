export interface Commit { sha: string; date: number; subject: string }
export interface Evidence { a: string; b: string; line: number; import: boolean; cochanges: number; commits: Commit[] }
export interface IssueFile { path: string; module: string; loc: number; tags: string[]; imported_by: number; commits: number }

export interface Target { file: string; name: string; imports: number; public_api: boolean; from_files: string[] }
export interface Site { src: string; line: number; dst: string }
/** Import statements from one module to another (one statement = one file importing one file). */
export interface Direction {
  from: string
  to: string
  role?: 'main' | 'back'
  imports: number
  source_files: number
  target_files: number
  into_internal_files: number
  targets: Target[]
  sites: Site[]
}

export interface TargetAssessment {
  target: string
  assessment: 'easy_to_move' | 'needs_refactoring' | 'inherent_to_design'
  reason: string
  change: string
}
export const ASSESS: Record<TargetAssessment['assessment'], string> = {
  easy_to_move: 'Easy to move',
  needs_refactoring: 'Needs refactoring',
  inherent_to_design: 'Keep (by design)',
}
export interface DetailAnswer {
  summary: string
  expected_direction: string
  targets: TargetAssessment[]
  start_with: string
  steps: string[]
  done_when: string
  worth_it: string
  caveats: string
}

/** The reviewer agent read the code to test the first-pass claim. Evidence quotes are the real lines at the commit. */
export interface Review {
  decision: 'confirm' | 'revise' | 'discard' | 'unverified'
  reason: string
  evidence: { file: string; line: number; quote: string; shows: string }[]
  first_verdict: string | null
}

/** A highlighted line of a tour file. `text` is the line at the analysed commit, shown if the whole file cannot be loaded. */
export interface TourMark {
  line: number
  kind: 'import' | 'use' | 'evidence' | 'start'
  text: string
  target?: string
}
/** A comment under a problem line: by the model (one for each imported class that is part of the problem), the
 *  reviewer (a checked quote) or the plan (its first step, or the assessment of a class when no model answer is available). */
export interface TourNote {
  line: number
  text: string
  by: 'model' | 'review' | 'plan'
  target?: string
  assessment?: TargetAssessment['assessment']
}
/** One stop of the code tour: a file with problem lines. */
export interface TourFile {
  path: string
  module: string
  start?: boolean
  checked?: boolean
  marks: TourMark[]
  notes: TourNote[]
}

export interface ModuleGraph {
  nodes: { id: string; files: number; loc: number; highlight: boolean }[]
  /** `series`: import statements at each drift snapshot (oldest first, the last is HEAD). */
  edges: { from: string; to: string; imports: number; files: number; highlight: boolean; series?: number[] }[]
  /** Edges between the shown modules that had imports in a snapshot but have none at HEAD. */
  removed?: { from: string; to: string; highlight: boolean; series: number[] }[]
}
export interface FileGraph {
  nodes: { id: string; module: string; loc: number; highlight: boolean }[]
  edges: { from: string; to: string; line: number; cross: boolean; highlight: boolean }[]
}

export type Trend = 'new' | 'growing' | 'shrinking' | 'stable'

/** A commit that wrote import lines that are still in the code (git blame at HEAD). */
export interface OriginCommit {
  sha: string | null
  date: number
  subject: string
  pr: number | null
  imports: number
  /** The lines are older than the analysed history (shallow clone); `date` is the oldest commit available. */
  before_history: boolean
}

/** The issue's first direction at each drift snapshot, with folders and domains as at HEAD. */
export interface IssueDrift {
  series: number[]
  main_series: number[] | null
  status: Trend | null
  then?: number
  then_date?: number
  now?: number
  since?: number | null
  before_window?: boolean
  origin: OriginCommit[]
  blamed: number
}

export interface Snapshot {
  sha: string
  date: number
  files: number
  loc: number
  /** Share of the files whose folder maps to a module at HEAD. */
  placed: number
  imports: number
  /** Imports between modules of different domains, and those against the main direction of their module pair. */
  cross: number
  against: number
  share: number
  /** Module pairs of different domains that import each other (what the back detector reports). */
  mutual: number
}

export interface Resolved {
  from: string
  to: string
  peak: number
  peak_date: number
  main_at_peak: number
  main_now: number
  last_sha: string
  last_date: number
  gone_sha: string
  gone_date: number
  series: number[]
}

export interface Drift {
  months: number
  recent_months: number
  history_start: number
  shallow: boolean
  snapshots: Snapshot[]
  /** The largest resolved pairs (up to 5) and how many there are. */
  resolved: Resolved[]
  resolved_total: number
}

export interface Impact { score: number; files: number; changes: number; imports: number; internal: number; reason: string }

export interface Issue {
  rank: number
  id: string
  kind: 'misplaced' | 'scattered' | 'back'
  title: string
  modules: string[]
  verdict: 'likely_violation' | 'intended' | 'unclear' | null
  judged: boolean
  summary: string
  explanation: string | null
  suggested_fix: string | null
  detail: DetailAnswer | null
  review?: Review | null
  /** The step-through popup: the files with problem lines (missing in reports written before the annotate stage). */
  tour?: TourFile[]
  drift?: IssueDrift | null
  /** Why the issue ranks where it does: the files at either end of its imports, weighted by how often they changed. */
  impact?: Impact | null
  directions: Direction[]
  evidence: Evidence[]
  totals: { files: number; loc: number; by_module: { module: string; files: number; loc: number }[] }
  files: IssueFile[]
  module_graph: ModuleGraph
  file_graph: FileGraph
}

export interface Report {
  name: string
  url: string
  sha: string
  date: number
  stats: { files: number; commits: number; domains: number; modules: number; llm: { model: string; review?: { model?: string } }; reviewed?: number; discarded?: number
    clustering?: { mode: 'history' | 'static'; files: number; activity?: number; resolution?: number }
    window?: { human_commits: number; used_commits: number } }
  discarded?: { id: string; title: string; reason: string }[]
  drift?: Drift | null
  issues: Issue[]
  /** The repo map; missing in data written before it existed. */
  overview?: Overview
}

/** The largest folder modules of the whole repository and the strongest import links between them (no LLM).
 *  `issues`: ids of the top issues the module or link is part of. */
export interface Overview {
  nodes: { id: string; files: number; loc: number; issues: string[] }[]
  edges: { from: string; to: string; imports: number; files: number; issues: string[] }[]
  covered: { modules: number; files: number; loc: number }
  total: { modules: number; files: number; loc: number; links: number }
}

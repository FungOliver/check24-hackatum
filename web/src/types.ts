export interface RepoEntry {
  repo: string
  dir: string
  sha: string
  commit_date: string
  files: number
  loc: number
}

export interface ArchSide {
  modules: number
  module_dependencies: number
  largest_cycle: number
  largest_cycle_modules: string[]
  mutual_pairs: number
  foundation: string[]
}

export interface Meta {
  repo: string
  url: string
  sha: string
  commit_date: string
  window: { since: string; until: string; months: number }
  counts: Record<string, number>
  architecture: Record<string, ArchSide>
  llm: { calls: number; input_tokens: number; output_tokens: number; cost_usd: number; model?: string }
}

export interface ModuleNode {
  id: string
  name: string
  side: string
  files: number
  loc: number
  commits: number
  foundation: boolean
  has_api: boolean
  enforced: boolean
  fan_in: number
  fan_out: number
  pain: number
  purpose: string | null
}

export interface ModuleEdge {
  source: string
  target: string
  weight: number
  cycle: boolean
  cut: boolean
  upward: boolean
  boundary: number
  layer: number
}

export interface FileNode {
  path: string
  module: string
  sub: string | null
  loc: number
  decisions: number
  max_ccn: number
  commits: number
  bugfixes: number
  authors: number
  ai_commits: number
}

export interface Graph {
  modules: ModuleNode[]
  module_edges: ModuleEdge[]
  files: FileNode[]
  file_edges: [number, number, number][]
}

export interface Evidence {
  file: string
  start: number
  end: number
  note: string
  url: string
}

export interface Finding {
  id: string
  kind: string
  title: string
  severity: number
  facts: Record<string, unknown>
  evidence: Evidence[]
}

export interface Claim {
  claim: string
  file: string
  start: number
  end: number
  quote: string
  verified: boolean
}

export interface Judgment {
  assessment: string
  responsibilities: string[]
  root_cause: string
  suggestion: string
  claims: Claim[]
  model: string
}

export type Category = 'tangle' | 'hotspot' | 'hidden_coupling'

export interface Issue {
  id: string
  rank: number
  category: Category
  title: string
  pain: number
  commits: number
  modules: string[]
  edges: [string, string][]
  files: string[]
  file_count: number
  pain_breakdown: { file: string; commits: number; severity: number }[]
  findings: Finding[]
  judgment: Judgment | null
}

export interface CodeRef {
  file: string
  start: number
  end: number
  url: string
  note?: string
}

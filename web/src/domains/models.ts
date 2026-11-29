export interface ModelOption {
  id: string
  label: string
  hint: string
}

export const MODELS: ModelOption[] = [
  { id: 'claude-haiku-5-5', label: 'Haiku 5.5', hint: 'Fast & low cost' },
  { id: 'claude-sonnet-5-5', label: 'Sonnet 5.5', hint: 'Balanced' },
  { id: 'claude-opus-5-5', label: 'Opus 5.5', hint: 'Most thorough' },
]

export const DEFAULT_ANALYSIS_MODEL = 'claude-sonnet-5-5'
export const DEFAULT_CODEDRIFT_MODEL = 'claude-haiku-5-5'

export const isKnownModel = (id?: string | null): id is string => !!id && MODELS.some((m) => m.id === id)
export const modelLabel = (id?: string | null) => MODELS.find((m) => m.id === id)?.label ?? id ?? ''

export interface AnalysisJob {
  name: string
  model?: string
  file?: string
  state: 'queued' | 'running' | 'done' | 'error'
  stage: string
  stages: string[]
  error?: string
  started?: number
}

export const ANALYSIS_API = './api/domains/'

export const ANALYSIS_STAGE: Record<string, string> = {
  clone: 'Clone the repository',
  ingest: 'Read the commit history',
  parse: 'Read the source files',
  couple: 'Find the imports and the files that change together',
  cluster: 'Find the domains',
  detect: 'Find the candidate problems',
  judge: 'Judge each problem and check it in the code',
  annotate: 'Comment the problem lines in each file',
  drift: 'Trace each problem back through the history',
  report: 'Write the report',
}

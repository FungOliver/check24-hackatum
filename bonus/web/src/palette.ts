import type { Polarity, VerdictKind } from './types'

export const POLARITY_COLOR: Record<Polarity, string> = {
  healthy: '#248A3D',
  restructuring: '#5E5CE6',
  risky: '#D70015',
  neutral: '#0071E3',
}

export const POLARITY_BG: Record<Polarity, string> = {
  healthy: '#EAF7EE',
  restructuring: '#F0EFFE',
  risky: '#FDECEC',
  neutral: '#EDF5FF',
}

export const POLARITY_LABEL: Record<Polarity, string> = {
  healthy: 'Healthy',
  restructuring: 'Exposed by split',
  risky: 'Net-new risk',
  neutral: 'Clean growth',
}

export const VERDICT_META: Record<VerdictKind, { label: string; color: string; bg: string }> = {
  improved: { label: 'Better after AI', color: '#248A3D', bg: '#EAF7EE' },
  mixed_improving: { label: 'Modularizing · Net Improving', color: '#248A3D', bg: '#EAF7EE' },
  mixed_degrading: { label: 'Mixed · Rising Risk', color: '#B25000', bg: '#FFF4E5' },
  degraded: { label: 'Higher Risk after AI', color: '#D70015', bg: '#FDECEC' },
  insufficient_change: { label: 'Minimal Drift', color: '#6E6E73', bg: '#F2F2F7' },
}

export const KIND_LABEL: Record<string, string> = {
  cycle_broken: 'Cycle broken',
  cycle_introduced: 'Net-new cycle',
  cycle_exposed: 'Cycle exposed by split',
  upward_removed: 'Foundation leak fixed',
  upward_introduced: 'Net-new foundation leak',
  upward_exposed: 'Foundation leak exposed',
  boundary_improved: 'Boundary cleaned',
  boundary_worsened: 'Boundary leak',
  boundary_exposed: 'Boundary adopted / surfaced',
  layer_improved: 'Layering cleaned',
  layer_worsened: 'Layering violation',
  layer_exposed: 'Layering exposed',
  hidden_coupling_resolved: 'Hidden coupling resolved',
  hidden_coupling_emerged: 'Hidden coupling',
  clean_new_module: 'Clean new module',
  api_boundary_adopted: 'Public api/ adopted',
  clean_dependency_growth: 'Clean dependency',
}

export const INK = '#1D1D1F'
export const INK_2 = '#6E6E73'
export const INK_3 = '#86868B'
export const ACCENT = '#0071E3'
export const EDGE_GRAY = '#D2D2D7'
export const AI_COLOR = '#8944AB'
export const HOTSPOT_COLOR = '#C93400'

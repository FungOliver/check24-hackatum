import type { Polarity, VerdictKind } from './types'

// Colours from the domains pages (domains.css): green good, red risk, blue neutral; purple for "surfaced by a split".
export const POLARITY_COLOR: Record<Polarity, string> = {
  healthy: '#1b7a36',
  restructuring: '#5e5ce6',
  risky: '#c1001a',
  neutral: '#0071e3',
}

export const POLARITY_BG: Record<Polarity, string> = {
  healthy: '#e3f6e8',
  restructuring: '#efeefe',
  risky: '#ffe5e7',
  neutral: '#e5f0ff',
}

export const POLARITY_LABEL: Record<Polarity, string> = {
  healthy: 'Healthier',
  restructuring: 'Surfaced by a split',
  risky: 'New risk',
  neutral: 'Clean growth',
}

/** One sentence per kind of change, for the legend and the filters. */
export const POLARITY_HINT: Record<Polarity, string> = {
  healthy: 'A cycle broken, a leak fixed or a clean new module.',
  restructuring: 'An old dependency that became visible when a module was split. Not new code.',
  risky: 'A dependency cycle, leak or hidden coupling that did not exist before.',
  neutral: 'A new dependency that breaks no rule.',
}

export const VERDICT_META: Record<VerdictKind, { label: string; color: string; bg: string }> = {
  improved: { label: 'Better after AI', color: '#1b7a36', bg: '#e3f6e8' },
  mixed_improving: { label: 'Mixed, mostly better', color: '#1b7a36', bg: '#e3f6e8' },
  mixed_degrading: { label: 'Mixed, risk rising', color: '#8a5a00', bg: '#fff3d6' },
  degraded: { label: 'Worse after AI', color: '#c1001a', bg: '#ffe5e7' },
  insufficient_change: { label: 'Little change', color: '#6e6e73', bg: '#f5f5f7' },
}

export const KIND_LABEL: Record<string, string> = {
  cycle_broken: 'Cycle broken',
  cycle_introduced: 'New cycle',
  cycle_exposed: 'Cycle surfaced by a split',
  upward_removed: 'Base code no longer depends on a feature',
  upward_introduced: 'Base code now depends on a feature',
  upward_exposed: 'Base-code dependency surfaced by a split',
  boundary_improved: 'Boundary cleaned',
  boundary_worsened: 'Reaches into internals',
  boundary_exposed: 'Boundary adopted',
  layer_improved: 'Layering cleaned',
  layer_worsened: 'Lower layer calls upper layer',
  layer_exposed: 'Layering surfaced by a split',
  hidden_coupling_resolved: 'Hidden coupling resolved',
  hidden_coupling_emerged: 'Hidden coupling',
  clean_new_module: 'Clean new module',
  api_boundary_adopted: 'Public api/ package adopted',
  clean_dependency_growth: 'Clean dependency',
}

/** Plain names and one-line explanations for the scorecard metrics (keys from codedrift's drift.compute_scorecard). */
export const METRIC: Record<string, { label: string; hint: string }> = {
  file_edges_per_kloc: { label: 'File coupling', hint: 'File-to-file dependencies per 1,000 lines. Lower is less tangled.' },
  upward_refs_per_100kloc: { label: 'Base code using features', hint: 'Shared base modules that depend on feature modules, per 100,000 lines. Ideally zero.' },
  mutual_pairs_per_10_modules: { label: 'Mutual dependencies', hint: 'Module pairs that depend on each other, per 10 modules.' },
  bugfix_rate: { label: 'Bug-fix commits', hint: 'Share of the commits in the 12 months before the snapshot that fix a bug.' },
  largest_cycle_share: { label: 'Largest cycle', hint: 'Share of modules in the largest dependency cycle.' },
  layer_refs_per_100kloc: { label: 'Layering violations', hint: 'Lower layers that call upper layers, per 100,000 lines.' },
  decisions_per_kloc: { label: 'Branching', hint: 'Decision points (if, loop, case) per 1,000 lines: how complex the code is.' },
  high_ccn_fn_rate: { label: 'Very complex functions', hint: 'Share of functions with 15 or more decision points.' },
  top10_pain_per_100_commits: { label: 'Weight of the top 10 problems', hint: 'Size of the 10 worst problems per 100 commits.' },
  api_guarded_share: { label: 'Modules with a public api/', hint: 'Share of modules that offer a public api/ package to the others.' },
  api_guarded_modules: { label: 'Modules with a public api/', hint: 'Modules that offer a public api/ package to the others.' },
  api_compliance_rate: { label: 'Use of the public api/', hint: 'Share of references into such modules that go through their api/ package.' },
  comparable_boundary_refs_per_100kloc: { label: 'Reaching into internals', hint: 'References into another module’s internals, per 100,000 lines (modules comparable in both snapshots).' },
  loc: { label: 'Lines of code', hint: 'Lines of the compared source files.' },
  files: { label: 'Source files', hint: 'Files in the comparison.' },
  modules: { label: 'Modules', hint: 'Folder modules in the comparison.' },
  commits_12m: { label: 'Commits in 12 months', hint: 'Commits in the 12 months before the snapshot.' },
}

export const SIDE_LABEL: Record<string, string> = {
  java: 'Java',
  typescript: 'TypeScript',
  php: 'PHP',
  python: 'Python',
  server: 'Server',
  client: 'Client',
  backend: 'Backend',
  frontend: 'Frontend',
  shared: 'Shared',
}
export const sideLabel = (s: string) => SIDE_LABEL[s] ?? s.charAt(0).toUpperCase() + s.slice(1)

export const INK = '#1d1d1f'
export const SOFT = '#6e6e73'
export const EDGE_GREY = '#d2d2d7'
export const BLUE = '#0071e3'
export const HOTSPOT = '#c93400'

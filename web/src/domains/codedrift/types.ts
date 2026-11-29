// The data of web/public/domains-data/codedrift/<repo>/drift.json, written by codedrift (bonus/analyzer) via
// `domains codedrift <repo>`. Same shape as bonus/web/src/types.ts.
export type VerdictKind =
  | 'improved'
  | 'mixed_improving'
  | 'mixed_degrading'
  | 'degraded'
  | 'insufficient_change'

export type Polarity = 'healthy' | 'restructuring' | 'risky' | 'neutral'

export interface SnapshotMeta {
  sha: string
  commit_date: string
  window_months: number
  files: number
  loc: number
  commits: number
}

export interface DriftMeta {
  repo: string
  url: string
  cutoff: string
  generator: string
  before: SnapshotMeta
  after: SnapshotMeta
  warnings: string[]
  /** Set by `domains codedrift`: modules from a hand-written config (file) or from the folder modules (auto). */
  scope?: { config: 'auto' | 'file'; languages: string[]; sides: string[] }
  llm: {
    model: string | null
    calls: number
    input_tokens: number
    output_tokens: number
    cost_usd: number
    refusals: number
    claims_total: number
    claims_verified: number
  }
}

export interface Verdict {
  source: 'llm' | 'deterministic'
  model: string | null
  verdict: VerdictKind
  headline: string
  narrative: string
  top_improvements: string[]
  top_risks: string[]
  recommended_actions: string[]
}

export interface ScorecardMetric {
  key: string
  label: string
  format: 'count' | 'pct' | 'num'
  preference: 'neutral' | 'lower_better' | 'higher_better'
  featured: boolean
  before: number
  after: number
  delta: number
  pct_change: number | null
  direction: 'improved' | 'regressed' | 'neutral'
}

export interface ModuleSnapshotStats {
  files: number
  loc: number
  commits: number
  fan_in: number
  fan_out: number
  pain: number
  foundation: boolean
  has_api: boolean
}

export interface DiffModule {
  id: string
  name: string
  side: string
  status: 'added' | 'removed' | 'persisting'
  extracted_from: string | null
  foundation: boolean
  before: ModuleSnapshotStats | null
  after: ModuleSnapshotStats | null
  delta_loc: number
  delta_pain: number
  delta_fan_in: number
  delta_fan_out: number
}

export interface DiffEdge {
  source: string
  target: string
  side: string
  status: 'added' | 'removed' | 'strengthened' | 'weakened' | 'unchanged'
  before_weight: number
  after_weight: number
  delta_weight: number
  before_cycle: boolean
  after_cycle: boolean
  before_upward: boolean
  after_upward: boolean
  before_boundary: number
  after_boundary: number
  before_layer: number
  after_layer: number
  polarity: Polarity
}

export interface SnapshotEvidence {
  snapshot: 'before' | 'after'
  file: string
  start: number
  end: number
  note: string
  url: string
}

export interface CommitRef {
  sha: string
  short_sha: string
  date: string
  author: string
  subject: string
  ai: boolean
  ai_tool: string | null
  bugfix?: boolean
  url: string
}

export interface LlmClaim {
  claim: string
  snapshot: 'before' | 'after'
  file: string
  start: number
  end: number
  quote: string
  verified: boolean
}

export interface LlmIntent {
  intent: string
  drift_assessment: 'beneficial' | 'acceptable_tradeoff' | 'concerning'
  summary: string
  cited_commits: string[]
  claims: LlmClaim[]
  model: string
}

export interface SubEvent {
  id: string
  polarity: Polarity
  kind: string
  title: string
  before_refs: number
  after_refs: number
  provenance: {
    total: number
    net_new: number
    exposed_by_split: number
    preexisting: number
  }
}

export interface DriftStory {
  id: string
  polarity: Polarity
  kind: string
  title: string
  subtitle: string
  side: string
  modules: string[]
  edges: [string, string][]
  kinds: string[]
  before_refs: number
  after_refs: number
  net_new_refs: number
  exposed_refs: number
  split_origin: string | null
  impact_score: number
  sub_events: SubEvent[]
  evidence: SnapshotEvidence[]
  commits: CommitRef[]
  total_attributing_commits: number
  ai_attributing_commits: number
  llm_intent: LlmIntent | null
}

export interface HotspotStats {
  loc: number
  decisions: number
  max_ccn: number
  commits: number
  bugfixes: number
  pain: number
}

export interface HotspotItem {
  path: string
  before_path: string | null
  renamed: boolean
  module: string
  side: string
  after_rank?: number
  before_rank?: number | null
  reason?: 'new_file' | 'surged' | 'persisting'
  resolution?: 'deleted_or_decomposed' | 'refactored' | 'cooled'
  after: HotspotStats | null
  before: HotspotStats | null
  post_ai_commits?: number
  post_ai_share?: number
  top_functions: { name: string; start: number; end: number; ccn: number }[]
  url: string
}

export interface BacktestMetrics {
  k: number
  avg_bugfixes_predicted: number
  avg_bugfixes_baseline: number
  bugfix_lift: number | null
  avg_commits_predicted: number
  avg_commits_baseline: number
  commit_lift: number | null
  bugfix_capture_share: number
  precision_top_decile: number
  hits_top_decile: number
  baseline_top_decile: number
  p_value_top_decile: number
  precision_ge3_bugfixes: number
  hits_ge3_bugfixes: number
  baseline_ge3_bugfixes: number
  p_value_ge3_bugfixes: number
}

export interface BacktestAuditRow {
  rank: number
  before_path: string
  after_path: string | null
  status: 'active' | 'renamed' | 'deleted'
  module: string
  before_pain: number
  before_commits: number
  before_decisions: number
  post_commits_12m: number
  post_bugfixes_12m: number
  hit_top_decile: boolean
  hit_ge3: boolean
  url: string
}

export interface RateMetric {
  count: number
  eligible: number
  rate: number
  ci_low: number
  ci_high: number
}

export interface CohortMetrics {
  commits: number
  prod_commits: number
  rework_eligible_commits: number
  any_rework_30d: RateMetric
  bugfix_rework_30d: RateMetric
  cross_author_bugfix_rework_30d: RateMetric
  median_churn: number
  p90_churn: number
  median_added: number
  median_deleted: number
  median_files: number
  multi_module_rate: RateMetric
  test_touch_rate: RateMetric
  median_test_to_prod_ratio: number
  emerging_hotspot_touch_rate: RateMetric
  risky_drift_touch_rate: RateMetric
}

export interface MonthBucket {
  month: string
  period: 'before' | 'after'
  commits: number
  ai_commits: number
  ai_share: number
  bugfix_commits: number
  bugfix_share: number
  median_churn: number
  prod_commits: number
  test_touch_rate: number
  rework_eligible: number
  rework_30d_rate: number | null
  bugfix_rework_30d_rate: number | null
}

export interface DriftData {
  meta: DriftMeta
  verdict: Verdict
  scorecard: {
    metrics: ScorecardMetric[]
    raw_before: Record<string, number>
    raw_after: Record<string, number>
    comparable_api_modules: string[]
    sides: Record<
      string,
      {
        before: Record<string, unknown>
        after: Record<string, unknown>
        before_cycle_share: number
        after_cycle_share: number
      }
    >
  }
  graph_diff: {
    modules: DiffModule[]
    module_edges: DiffEdge[]
  }
  drift_summary: {
    healthy_count: number
    restructuring_count: number
    risky_count: number
    neutral_count: number
    healthy_stories: number
    restructuring_stories: number
    risky_stories: number
    neutral_stories: number
    healthy_impact: number
    restructuring_impact: number
    risky_impact: number
    neutral_impact: number
  }
  drift_stories: DriftStory[]
  hotspots: {
    emerging: HotspotItem[]
    persisting: HotspotItem[]
    resolved: HotspotItem[]
    counts: Record<string, number>
  }
  backtest: {
    universe_files: number
    total_post_bugfix_touches_12m: number
    decile_bugfix_threshold: number
    top_decile_file_count: number
    ge3_bugfix_file_count: number
    at_10: BacktestMetrics
    at_20: BacktestMetrics
    audit_table: BacktestAuditRow[]
  }
  ai_risk: {
    post_cutoff_total_commits: number
    matched_window_total_commits: number
    ai_share: number
    ai_share_matched: number
    low_sample_warning: boolean
    time_matched_window: {
      active: boolean
      since: string
      until: string
    }
    ai: CohortMetrics
    unmarked: CohortMetrics
    unmarked_all_post: CohortMetrics
    same_file_controlled: {
      shared_files: number
      mean_ai_rate: number | null
      mean_unmarked_rate: number | null
      mean_delta: number | null
      ai_observations: number
      unmarked_observations: number
    }
    by_tool: {
      tool: string
      commits: number
      share_of_ai: number
      bugfix_rework_30d_rate: number | null
      test_touch_rate: number | null
      median_churn: number
    }[]
    by_signal: Record<string, number>
    ai_heavy_hotspots: {
      path: string
      module: string
      status: string
      post_ai_commits: number
      total_commits: number
      post_ai_share: number
      bugfixes: number
      decisions: number
      pain: number
      url: string
      sample_ai_commits: CommitRef[]
    }[]
    sample_ai_commits: (CommitRef & {
      ai_signal: string | null
      churn: number
      touches_test: boolean
      bugfix_rework_30d: boolean | null
    })[]
    methodology_note: string
  }
  timeline: {
    cutoff_month: string
    months: MonthBucket[]
    summary: {
      before: Record<string, number | null>
      after: Record<string, number | null>
    }
  }
}

export interface CodeRef {
  snapshot: 'before' | 'after'
  file: string
  start: number
  end: number
  url: string
  note?: string
}

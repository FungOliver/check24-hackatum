import type { IssueDrift, Report } from './types'

// Helpers shared by the drift components (kept apart from them for fast refresh).
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const n = (v: number) => v.toLocaleString()
const plural = (v: number, w: string) => `${n(v)} ${w}${v === 1 ? '' : 's'}`

export const month = (t: number) => {
  const d = new Date(t * 1000)
  return `${MON[d.getUTCMonth()]} ${d.getUTCFullYear()}`
}

/** New or growing: the problems a team can still stop. */
export const worse = (d?: IssueDrift | null) => d?.status === 'new' || d?.status === 'growing'

export function trendSentence(d: IssueDrift): string {
  if (!d.status || d.now === undefined || d.then === undefined || !d.then_date) return ''
  const when = month(d.then_date)
  if (d.status === 'new') return `New: no import in ${when}, ${plural(d.now, 'import')} now.`
  if (d.status === 'growing') return `Growing: ${plural(d.then, 'import')} in ${when}, ${n(d.now)} now (+${n(d.now - d.then)}).`
  if (d.status === 'shrinking') return `Shrinking: ${plural(d.then, 'import')} in ${when}, ${n(d.now)} now (−${n(d.then - d.now)}).`
  return `Stable: ${plural(d.then, 'import')} in ${when}, ${n(d.now)} now.`
}

/** Snapshots to compare the module graph with: about 3, 6 and 12 months before HEAD, and the first one. */
export function compareOptions(report: Report): { index: number; label: string; month: string }[] {
  const s = report.drift?.snapshots
  if (!s || s.length < 2) return []
  const head = s[s.length - 1].date
  const out: { index: number; label: string; month: string }[] = []
  for (const m of [3, 6, 12]) {
    let k = -1
    s.forEach((x, i) => {
      if (i < s.length - 1 && x.date <= head - m * 30.44 * 86400) k = i
    })
    if (k >= 0 && !out.some((o) => o.index === k)) out.push({ index: k, label: `${m} months ago (${month(s[k].date)})`, month: month(s[k].date) })
  }
  if (!out.some((o) => o.index === 0)) out.push({ index: 0, label: `the start of the history (${month(s[0].date)})`, month: month(s[0].date) })
  return out
}

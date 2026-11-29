import { DEFAULT_CODEDRIFT_MODEL } from '../models'
import type { DriftData } from './types'

// Written on request by the analysis server (`domains serve`) or `uv run domains codedrift <repo>`.
export const DATA = './domains-data/codedrift/'
export const API = './api/domains/codedrift/'
export const DEFAULT_CUTOFF = '2025-03-01'

export interface Job {
  name: string
  dir?: string
  cutoff?: string
  model?: string
  state: 'queued' | 'running' | 'done' | 'error'
  stage: string
  stages: string[]
  error?: string
  started?: number
}

export const driftDir = (repo: string, cutoff?: string | null, model?: string | null) => {
  const c = cutoff?.slice(0, 10)
  const parts = [repo]
  if (c && c !== DEFAULT_CUTOFF) parts.push(c)
  if (model && model !== DEFAULT_CODEDRIFT_MODEL) parts.push(model)
  return parts.join('--')
}

/** The comparison of `repo` for `(cutoff, model)`, or null when it has not run yet (a static server answers a missing file with a page). */
export async function loadDrift(repo: string, cutoff?: string | null, model?: string | null, fresh = false): Promise<DriftData | null> {
  const qs = fresh ? `?t=${Date.now()}` : ''
  const r = await fetch(`${DATA}${encodeURIComponent(driftDir(repo, cutoff, model))}/drift.json${qs}`, fresh ? { cache: 'no-store' } : undefined)
  if (!r.ok) return null
  try {
    const d = (await r.json()) as DriftData
    return d && d.meta ? d : null
  } catch {
    return null
  }
}

/** A source file as of one snapshot, if the comparison bundled it. */
export async function loadSource(repo: string, snapshot: 'before' | 'after', file: string, cutoff?: string | null, model?: string | null): Promise<string | null> {
  const path = file.split('/').map(encodeURIComponent).join('/')
  const r = await fetch(`${DATA}${encodeURIComponent(driftDir(repo, cutoff, model))}/src/${snapshot}/${path}`)
  if (!r.ok) return null
  const text = await r.text()
  return /^\s*<!doctype html>/i.test(text) ? null : text
}

export const pct = (v: number | null | undefined, digits = 1) => (v === null || v === undefined ? '–' : `${(v * 100).toFixed(digits)}%`)
export const num = (v: number) => v.toLocaleString()
export const base = (p: string) => p.split('/').pop() ?? p
/** Module id without its side prefix ("server/exam" -> "exam"). */
export const modName = (id: string) => id.split('/').slice(1).join('/') || id
export const month = (iso: string) => new Date(iso + 'T00:00:00Z').toLocaleDateString(undefined, { year: 'numeric', month: 'long', timeZone: 'UTC' })
export const day = (iso: string) => new Date(iso + 'T00:00:00Z').toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric', timeZone: 'UTC' })

/** 'March 2025' when cutoff is the 1st of a month (or YYYY-MM), else 'Jun 15, 2025'. */
export const cutoffLabel = (iso: string) => {
  const s = iso.slice(0, 10)
  if (s.length === 7) return month(`${s}-01`)
  if (s.endsWith('-01')) return month(s)
  return day(s)
}

/** A clean YYYY-MM-01 cutoff date roughly `months` before `refIso` (or today UTC). */
export function monthsBackDate(months: number, refIso?: string): string {
  const ref = refIso ? new Date(refIso.slice(0, 10) + 'T00:00:00Z') : new Date()
  const baseMonth = ref.getUTCFullYear() * 12 + ref.getUTCMonth() + (ref.getUTCDate() >= 16 ? 1 : 0) - months
  const y = Math.floor(baseMonth / 12)
  const m = ((baseMonth % 12) + 12) % 12
  return `${y}-${String(m + 1).padStart(2, '0')}-01`
}

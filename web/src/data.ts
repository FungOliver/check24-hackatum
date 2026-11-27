import type { Graph, Issue, Meta, RepoEntry } from './types'

const base = import.meta.env.BASE_URL

async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(`${base}${path}`)
  if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`)
  return res.json() as Promise<T>
}

export const loadIndex = () => getJson<RepoEntry[]>('index.json')

export interface RepoData {
  meta: Meta
  graph: Graph
  issues: Issue[]
}

export async function loadRepo(dir: string): Promise<RepoData> {
  const [meta, graph, issues] = await Promise.all([
    getJson<Meta>(`${dir}/meta.json`),
    getJson<Graph>(`${dir}/graph.json`),
    getJson<Issue[]>(`${dir}/issues.json`),
  ])
  return { meta, graph, issues }
}

export async function loadSource(dir: string, file: string): Promise<string | null> {
  const res = await fetch(`${base}${dir}/src/${file}`)
  if (!res.ok) return null
  const text = await res.text()
  // Vite's dev server answers unknown paths with index.html; treat that as missing.
  return text.startsWith('<!doctype html>') ? null : text
}

// Colours from the validated reference palette (dataviz skill, references/palette.md).
import type { Category } from './types'

// Categorical slots 1-3 (validated all-pairs, light mode). Chips always carry a text label (contrast relief).
export const CATEGORY_COLOR: Record<Category, string> = {
  tangle: '#257de0',
  hotspot: '#f47230',
  hidden_coupling: '#00b894',
}

export const CATEGORY_LABEL: Record<Category, string> = {
  tangle: 'Tangle',
  hotspot: 'Hotspot',
  hidden_coupling: 'Hidden coupling',
}

// Sequential blue ramp, light -> dark, for module pain.
const BLUE_RAMP = ['#cce3fd', '#b6d5f8', '#9dc8f7', '#84b9f3', '#6aabf1', '#519ced', '#338ced', '#257de0', '#2370cd', '#1b64be', '#1757ac', '#0f4a96', '#0e3d7e']

export function painColor(value: number, max: number): string {
  if (max <= 0 || value <= 0) return '#eef3f9'
  const t = Math.sqrt(value / max) // sqrt so mid-range modules stay distinguishable
  return BLUE_RAMP[Math.min(BLUE_RAMP.length - 1, Math.round(t * (BLUE_RAMP.length - 1)))]
}

export const INK = '#191919'
export const INK_2 = '#666666'
export const EDGE_GRAY = '#b9bfc7'
export const CRITICAL = '#dc3c3d' // status colour: always paired with a "cut" label
export const COUPLING = CATEGORY_COLOR.hidden_coupling

export const KIND_LABEL: Record<string, string> = {
  cycle: 'Mutual dependency',
  upward: 'Foundation → feature',
  boundary: 'Boundary violation',
  layer: 'Layering violation',
  hidden_coupling: 'Hidden coupling',
  hotspot: 'Hotspot',
}

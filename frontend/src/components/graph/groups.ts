import type { GraphNode } from '../../lib/api'

export const groups = ['sanctioned', 'blocked', 'review', 'other'] as const

export const groupLabels: Record<GraphNode['group'], string> = {
  sanctioned: 'Sanctioned',
  blocked: 'Owned by sanctioned',
  review: 'Needs review',
  other: 'Other records',
}

export const groupTokens: Record<GraphNode['group'], string> = {
  sanctioned: '--blocked',
  blocked: '--review',
  review: '--accent-strong',
  other: '--node-other',
}

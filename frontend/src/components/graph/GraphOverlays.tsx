import { Maximize, Pause, Play, Search, Scan, X } from 'lucide-react'
import { motion } from 'motion/react'
import type { GraphNode } from '../../lib/api'

import { groups, groupLabels, groupTokens } from './groups'

export function GraphSearch({
  value,
  onChange,
  results,
  onSelect,
  searching,
}: {
  value: string
  onChange: (value: string) => void
  results: GraphNode[]
  onSelect: (node: GraphNode) => void
  searching: boolean
}) {
  return (
    <div className="graph-search">
      <div className="graph-search-input">
        <Search size={17} aria-hidden="true" />
        <input
          value={value}
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Escape') onChange('')
            if (event.key === 'Enter' && results.length && !searching) onSelect(results[0])
          }}
          placeholder="Find a company, person or vessel"
          aria-label="Find a company, person or vessel"
        />
        {value && (
          <button aria-label="Clear search" onClick={() => onChange('')}>
            <X size={15} />
          </button>
        )}
      </div>
      {value.trim().length >= 2 && (
        <div className="graph-results">
          {searching ? (
            <p>Searching…</p>
          ) : results.length === 0 ? (
            <p>No records found.</p>
          ) : (
            results.map((node) => (
              <button key={node.id} onClick={() => onSelect(node)}>
                <span>{node.label}</span>
                <small>
                  {node.kind} · {groupLabels[node.group]}
                </small>
              </button>
            ))
          )}
        </div>
      )}
    </div>
  )
}

export function GraphLegend({
  counts,
  hidden,
  toggle,
}: {
  counts: Record<GraphNode['group'], number>
  hidden: Set<GraphNode['group']>
  toggle: (group: GraphNode['group']) => void
}) {
  return (
    <div className="graph-legend" aria-label="Filter records by status">
      {groups.map((group) => (
        <button
          key={group}
          onClick={() => toggle(group)}
          aria-pressed={!hidden.has(group)}
          className={hidden.has(group) ? 'is-hidden' : ''}
        >
          <span className="graph-dot" style={{ background: `var(${groupTokens[group]})` }} />
          {groupLabels[group]} <span className="num text-faint">{counts[group].toLocaleString()}</span>
        </button>
      ))}
    </div>
  )
}

export function NodeCard({
  node,
  count,
  onClose,
  onAsk,
  onNetwork,
}: {
  node: GraphNode
  count: number
  onClose: () => void
  onAsk: () => void
  onNetwork: () => void
}) {
  return (
    <motion.section
      className="graph-card"
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{ duration: 0.2 }}
      aria-label="Selected record"
    >
      <button className="graph-card-close" aria-label="Close record" onClick={onClose}>
        <X size={17} />
      </button>
      <div className="eyebrow">{node.kind}</div>
      <h2>{node.label}</h2>
      <div className="graph-card-meta">
        <span className="graph-status" style={{ color: `var(${groupTokens[node.group]})` }}>
          <span className="graph-dot" style={{ background: 'currentColor' }} />
          {groupLabels[node.group]}
        </span>
        <span className="num">
          {count.toLocaleString()} direct {count === 1 ? 'link' : 'links'}
        </span>
      </div>
      <div className="graph-card-actions">
        <button className="graph-primary" onClick={onAsk}>
          Ask about this
        </button>
        <button className="graph-secondary" onClick={onNetwork}>
          Show its network
        </button>
      </div>
    </motion.section>
  )
}

export function GraphControls({
  paused,
  onPause,
  onFit,
  onFullscreen,
}: {
  paused: boolean
  onPause: () => void
  onFit: () => void
  onFullscreen: () => void
}) {
  return (
    <div className="graph-controls">
      <button title="Zoom to fit" aria-label="Zoom to fit" onClick={onFit}>
        <Scan size={17} />
      </button>
      <button
        title={paused ? 'Resume motion' : 'Pause motion'}
        aria-label={paused ? 'Resume motion' : 'Pause motion'}
        onClick={onPause}
      >
        {paused ? <Play size={17} /> : <Pause size={17} />}
      </button>
      <button title="Fullscreen" aria-label="Fullscreen" onClick={onFullscreen}>
        <Maximize size={17} />
      </button>
    </div>
  )
}

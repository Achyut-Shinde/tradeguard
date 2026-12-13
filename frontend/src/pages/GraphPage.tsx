import { useEffect, useMemo, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useNavigate, useSearchParams } from 'react-router'
import { ArrowLeft, X } from 'lucide-react'
import { api, type GraphNode } from '../lib/api'
import { Dots } from '../components/ui/Dots'
import { GraphControls, GraphLegend, GraphSearch, NodeCard } from '../components/graph/GraphOverlays'
import GraphCanvas, { type GraphHandle } from '../graph/GraphCanvas'
import '../components/graph/graph.css'

type Group = GraphNode['group']

export default function GraphPage() {
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const focusId = params.get('focus') || null
  const [previousFocus, setPreviousFocus] = useState(focusId)
  const [selectedId, setSelectedId] = useState(focusId)
  const [hidden, setHidden] = useState<Set<Group>>(() => new Set())
  const [search, setSearch] = useState('')
  const [debounced, setDebounced] = useState('')
  const [paused, setPaused] = useState(false)
  const [hint, setHint] = useState(() => localStorage.getItem('tg-graph-hint') !== 'dismissed')
  const [failure, setFailure] = useState<'webgl' | 'layout' | null>(null)
  const page = useRef<HTMLDivElement>(null)
  const graph = useRef<GraphHandle>(null)
  const activeQuery = useQuery({
    queryKey: focusId ? ['graph', 'focus', focusId] : ['graph', 'overview'],
    queryFn: focusId ? () => api.graphFocus(focusId) : api.graphOverview,
    staleTime: Infinity,
  })
  const searchQuery = useQuery({
    queryKey: ['graph', 'search', debounced],
    queryFn: () => api.graphSearch(debounced),
    enabled: debounced.length >= 2,
  })
  const data = activeQuery.data
  const { counts, records } = useMemo(() => {
    const counts: Record<Group, number> = { sanctioned: 0, blocked: 0, review: 0, other: 0 }
    const records = new Map<string, GraphNode>()
    for (const node of data?.nodes ?? []) {
      counts[node.group]++
      records.set(node.id, node)
    }
    return { counts, records }
  }, [data])
  const selected = selectedId ? records.get(selectedId) : undefined
  const direct = useMemo(() => {
    if (!selected || !data) return 0
    const neighbours = new Set<string>()
    for (const { source, target } of data.links) {
      if (source !== selected.id && target !== selected.id) continue
      const other = records.get(source === selected.id ? target : source)
      if (other && !hidden.has(other.group)) neighbours.add(other.id)
    }
    return neighbours.size
  }, [selected, data, records, hidden])

  useEffect(() => {
    const timer = setTimeout(() => setDebounced(search.trim()), 250)
    return () => clearTimeout(timer)
  }, [search])

  // Browser history can change the focus without going through showNetwork.
  if (previousFocus !== focusId) {
    setPreviousFocus(focusId)
    setSelectedId(focusId)
    setHidden(new Set())
  }

  useEffect(() => {
    graph.current?.setPaused(paused)
  }, [paused, failure])

  function showNetwork(id: string | null) {
    const next = new URLSearchParams(params)
    if (id) next.set('focus', id)
    else next.delete('focus')
    if (id === focusId) {
      setHidden(new Set())
      graph.current?.fitAll()
    } else setParams(next)
  }

  function select(node: GraphNode | null) {
    setSelectedId(node?.id ?? null)
    if (node) graph.current?.flyTo(node.id)
  }

  function choose(node: GraphNode) {
    setSearch('')
    setDebounced('')
    const existing = records.get(node.id)
    if (!existing) return showNetwork(node.id)
    if (hidden.has(existing.group)) toggle(existing.group)
    select(existing)
  }

  function toggle(group: Group) {
    const next = new Set(hidden)
    if (next.has(group)) next.delete(group)
    else next.add(group)
    if (selected?.group === group && next.has(group)) setSelectedId(null)
    setHidden(next)
  }

  const ready = data && !failure
  return (
    <div ref={page} className="graph-page">
      {!failure && (
        <GraphCanvas
          ref={graph}
          data={data}
          hidden={hidden}
          selected={selected}
          onSelect={select}
          onError={setFailure}
        />
      )}
      <div className="network-frame" aria-hidden="true">
        <i />
        <i />
        <i />
        <i />
      </div>
      <div className="graph-title">
        <h1>Ownership network</h1>
        <p>
          {(data?.nodes.length ?? 0).toLocaleString()} records · {(data?.links.length ?? 0).toLocaleString()}{' '}
          ownership links
        </p>
        {focusId && (
          <button className="graph-back" onClick={() => showNetwork(null)}>
            <ArrowLeft size={14} /> Back to full map
          </button>
        )}
      </div>
      <GraphSearch
        value={search}
        onChange={setSearch}
        results={debounced === search.trim() ? (searchQuery.data ?? []) : []}
        searching={debounced !== search.trim() || searchQuery.isFetching}
        onSelect={choose}
      />
      {failure === 'webgl' ? (
        <div className="graph-message" role="alert">
          This browser cannot display the network. WebGL 2 is required.
        </div>
      ) : failure || activeQuery.isError ? (
        <div className="graph-message" role="alert">
          The network could not be loaded.
          <button onClick={() => (failure ? setFailure(null) : void activeQuery.refetch())}>Retry</button>
        </div>
      ) : activeQuery.isLoading ? (
        <div className="graph-message" role="status">
          <Dots /> Mapping the network…
        </div>
      ) : null}
      {ready && (
        <>
          <GraphLegend counts={counts} hidden={hidden} toggle={toggle} />
          <GraphControls
            paused={paused}
            onPause={() => setPaused(!paused)}
            onFit={() => graph.current?.fitAll()}
            onFullscreen={() => {
              if (document.fullscreenElement) void document.exitFullscreen()
              else void page.current?.requestFullscreen?.()
            }}
          />
        </>
      )}
      {ready && selected && (
        <NodeCard
          node={selected}
          count={direct}
          onClose={() => setSelectedId(null)}
          onAsk={() =>
            navigate('/', {
              state: {
                prefill: `Tell me about ${selected.label}: who owns it and is it linked to sanctions?`,
              },
            })
          }
          onNetwork={() => showNetwork(selected.id)}
        />
      )}
      {ready && hint && !selected && (
        <div className="graph-hint">
          Drag to rotate · Scroll to zoom · Click a dot to focus
          <button
            aria-label="Dismiss hint"
            onClick={() => {
              localStorage.setItem('tg-graph-hint', 'dismissed')
              setHint(false)
            }}
          >
            <X size={14} />
          </button>
        </div>
      )}
    </div>
  )
}

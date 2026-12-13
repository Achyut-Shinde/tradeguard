import { useEffect, useImperativeHandle, useLayoutEffect, useRef, type Ref } from 'react'
import { Dots } from '../components/ui/Dots'
import { groupLabels } from '../components/graph/groups'
import type { GraphData, GraphNode } from '../lib/api'
import { GraphEngine } from './engine'
import { labelLimit } from './labels'
import { observeTheme, readPalette } from './theme'

export interface GraphHandle {
  flyTo: (id: string) => void
  fitAll: () => void
  setPaused: (value: boolean) => void
}

interface Props {
  ref: Ref<GraphHandle>
  data?: GraphData
  hidden: Set<GraphNode['group']>
  selected?: GraphNode
  onHover?: (node: GraphNode | null) => void
  onSelect: (node: GraphNode | null) => void
  onError: (reason: 'webgl' | 'layout') => void
}

export default function GraphCanvas({ ref, data, hidden, selected, onHover, onSelect, onError }: Props) {
  const host = useRef<HTMLDivElement>(null)
  const labels = useRef<HTMLDivElement>(null)
  const tooltip = useRef<HTMLDivElement>(null)
  const name = useRef<HTMLElement>(null)
  const detail = useRef<HTMLSpanElement>(null)
  const readout = useRef<HTMLDivElement>(null)
  const mapping = useRef<HTMLDivElement>(null)
  const engine = useRef<GraphEngine | null>(null)
  const current = useRef({ data, selected, onHover, onSelect, onError })
  const hovered = useRef<GraphNode | null>(null)

  useLayoutEffect(() => {
    current.current = { data, selected, onHover, onSelect, onError }
  })

  useImperativeHandle(
    ref,
    () => ({
      flyTo: (id) => engine.current?.flyTo(id),
      fitAll: () => engine.current?.fitAll(),
      setPaused: (value) => engine.current?.setPaused(value),
    }),
    [],
  )

  useEffect(() => {
    const container = host.current!
    const tip = tooltip.current!
    let graph: GraphEngine
    try {
      graph = new GraphEngine(container, readPalette(), {
        labels: labels.current!,
        onError: () => current.current.onError('layout'),
        onReady: () => {
          mapping.current!.hidden = true
        },
        onPointer(x, y) {
          const left = x > container.clientWidth / 2
          const above = y > container.clientHeight / 2
          tip.style.transform = `translate3d(${x + (left ? -14 : 14)}px,${y + (above ? -14 : 14)}px,0)
            translate(${left ? '-100%' : '0'}, ${above ? '-100%' : '0'})`
        },
        onHover(index) {
          const { data, selected, onHover } = current.current
          const node = index === null ? null : (data?.nodes[index] ?? null)
          hovered.current = node
          tip.hidden = !node
          if (node) {
            name.current!.textContent = node.label
            detail.current!.textContent = `${node.kind} · ${groupLabels[node.group]}`
          }
          readout.current!.textContent = node?.label ?? selected?.label ?? ''
          onHover?.(node)
        },
        onSelect(index) {
          const { data, onSelect } = current.current
          onSelect(index === null ? null : (data?.nodes[index] ?? null))
        },
      })
    } catch {
      current.current.onError('webgl')
      return
    }
    engine.current = graph
    const disconnect = observeTheme(graph)
    return () => {
      disconnect()
      graph.destroy()
      engine.current = null
    }
  }, [])

  useEffect(() => {
    engine.current?.setVisible(!!data)
    if (data) {
      mapping.current!.hidden = false
      engine.current?.setData(data)
    }
  }, [data])

  useEffect(() => {
    engine.current?.setFilter(hidden)
  }, [hidden])

  useEffect(() => {
    engine.current?.setSelection(selected?.id ?? null)
    readout.current!.textContent = hovered.current?.label ?? selected?.label ?? ''
  }, [selected, data])

  return (
    <div
      className="network-canvas"
      ref={host}
      aria-hidden="true"
      style={{ visibility: data ? 'visible' : 'hidden' }}
    >
      <div className="graph-message" ref={mapping}>
        <Dots /> Mapping the network…
      </div>
      <div className="network-labels" ref={labels}>
        {Array.from({ length: labelLimit }, (_, i) => (
          <span key={i} />
        ))}
      </div>
      <div ref={tooltip} className="scene-tooltip" hidden>
        <strong ref={name} />
        <span ref={detail} />
      </div>
      <div ref={readout} className="network-readout" />
    </div>
  )
}

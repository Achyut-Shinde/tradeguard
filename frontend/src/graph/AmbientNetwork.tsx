import { useEffect, useMemo, useRef } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../lib/api'
import { GraphEngine } from './engine'
import { observeTheme, readPalette } from './theme'

export interface AmbientNetworkProps {
  className?: string
}

export default function AmbientNetwork({ className }: AmbientNetworkProps) {
  const host = useRef<HTMLDivElement>(null)
  const { data } = useQuery({
    queryKey: ['graph', 'overview'],
    queryFn: api.graphOverview,
    staleTime: Infinity,
  })
  const subset = useMemo(() => {
    if (!data) return
    const nodes = [...data.nodes].sort((a, b) => b.weight - a.weight).slice(0, 900)
    const ids = new Set(nodes.map((node) => node.id))
    const links = data.links.filter((link) => ids.has(link.source) && ids.has(link.target))
    return { nodes, links }
  }, [data])

  useEffect(() => {
    if (!subset?.nodes.length) return
    const container = host.current!
    let engine: GraphEngine
    try {
      engine = new GraphEngine(container, readPalette(true), { ambient: true })
    } catch {
      // The chat must remain usable without WebGL.
      return
    }
    const disconnect = observeTheme(engine, true)
    const observer = new IntersectionObserver(([entry]) => engine.setVisible(entry.isIntersecting))
    engine.setVisible(false)
    engine.setData(subset)
    observer.observe(container)
    return () => {
      disconnect()
      observer.disconnect()
      engine.destroy()
    }
  }, [subset])

  return (
    <div
      ref={host}
      className={className}
      aria-hidden="true"
      style={{ pointerEvents: 'none', overflow: 'hidden' }}
    />
  )
}

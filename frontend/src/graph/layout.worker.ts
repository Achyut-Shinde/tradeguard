import {
  forceLink,
  forceManyBody,
  forceSimulation,
  forceX,
  forceY,
  forceZ,
  type ForceSimulation,
} from 'd3-force-3d'
import type { GraphNode } from '../lib/api'

type Seed = Pick<GraphNode, 'id' | 'weight'>
type Particle = Seed & {
  x: number
  y: number
  z: number
  fx?: number
  fy?: number
  fz?: number
}

export type LayoutRequest =
  | { type: 'init'; nodes: Seed[]; links: Int32Array }
  | { type: 'pin'; index: number; x: number; y: number; z: number }
  | { type: 'unpin'; index: number }
  | { type: 'reheat' }
  | { type: 'suspend'; value: boolean }

export type LayoutFrame = { type: 'positions' | 'done'; positions: Float32Array }

let simulation: ForceSimulation<Particle>
let suspended = false
let scheduled = false
let ticks = 0

function seed(nodes: Seed[]) {
  // A repeatable direction per index, independent of labels and input coordinates.
  const radius = 1.3 * Math.sqrt(nodes.length)
  let state = 42
  function random() {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0
    return state / 4294967296
  }
  return nodes.map((node): Particle => {
    const z = 2 * random() - 1
    const angle = 2 * Math.PI * random()
    const r = radius * Math.sqrt(1 - z * z)
    return { ...node, x: r * Math.cos(angle), y: r * Math.sin(angle), z: radius * z }
  })
}

// Manual ticks avoid waiting for a display refresh between iterations. Yield to
// the message queue between ticks so a drag never waits for an entire layout.
const channel = new MessageChannel()
function schedule() {
  if (scheduled) return
  scheduled = true
  channel.port2.postMessage(null)
}
channel.port1.onmessage = () => {
  scheduled = false
  if (suspended) return
  simulation.tick()
  const done = simulation.alpha() <= 0.02
  ticks++
  if (done || ticks % 4 === 0) {
    const nodes = simulation.nodes()
    const positions = new Float32Array(nodes.length * 3)
    nodes.forEach(({ x, y, z }, i) => {
      positions[i * 3] = x
      positions[i * 3 + 1] = y
      positions[i * 3 + 2] = z
    })
    const frame: LayoutFrame = { type: done ? 'done' : 'positions', positions }
    self.postMessage(frame, { transfer: [positions.buffer] })
  }
  if (!done) schedule()
}

self.onmessage = ({ data }: MessageEvent<LayoutRequest>) => {
  if (data.type === 'suspend') {
    suspended = data.value
    if (!suspended && simulation.alpha() > 0.02) schedule()
    return
  }
  if (data.type === 'init') {
    ticks = 0
    const links = []
    for (let i = 0; i < data.links.length; i += 2) {
      links.push({ source: data.links[i], target: data.links[i + 1] })
    }
    simulation = forceSimulation(seed(data.nodes), 3)
      .stop()
      .alphaDecay(0.028)
      .velocityDecay(0.35)
      .force('charge', forceManyBody<Particle>().strength(-26).distanceMax(260))
      .force('link', forceLink<Particle>(links).distance(14).strength(0.9))
      .force('x', forceX<Particle>(0).strength(0.045))
      .force('y', forceY<Particle>(0).strength(0.045))
      .force('z', forceZ<Particle>(0).strength(0.045))
  } else {
    if (data.type !== 'reheat') {
      const node = simulation.nodes()[data.index]
      if (!node) return
      node.fx = data.type === 'pin' ? data.x : undefined
      node.fy = data.type === 'pin' ? data.y : undefined
      node.fz = data.type === 'pin' ? data.z : undefined
    }
    simulation.alpha(Math.max(simulation.alpha(), 0.08))
  }
  schedule()
}

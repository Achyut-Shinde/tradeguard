import * as THREE from 'three'
import type { GraphData, GraphNode } from '../lib/api'
import {
  animationUniforms,
  beadMaterial,
  haloMaterial,
  haloTexture,
  pulseMaterial,
  threadMaterial,
} from './materials'

export type Group = GraphNode['group']
export interface Palette {
  background: string
  line: string
  accent: string
  colors: Record<Group, string>
  dark: boolean
}

function attribute(count: number, size = 3) {
  return new THREE.BufferAttribute(new Float32Array(count * size), size).setUsage(THREE.DynamicDrawUsage)
}

// Store edge offsets in compressed sparse rows. This preserves direction for
// the pulses and lets us visit a hub's edges without scanning the whole map.
function indexGraph(data: GraphData) {
  const ids = new Map(data.nodes.map((node, i) => [node.id, i]))
  const offsets = new Int32Array(data.nodes.length + 1)
  const pairs = []
  for (const { source, target } of data.links) {
    const a = ids.get(source)
    const b = ids.get(target)
    if (a === undefined || b === undefined) continue
    offsets[a + 1]++
    offsets[b + 1]++
    pairs.push(a, b)
  }
  let maxDegree = 0
  for (let i = 1; i < offsets.length; i++) {
    maxDegree = Math.max(maxDegree, offsets[i])
    offsets[i] += offsets[i - 1]
  }
  const edges = new Int32Array(pairs.length)
  const cursor = offsets.slice()
  pairs.forEach((node, i) => {
    edges[cursor[node]++] = i
  })
  return { ids, offsets, edges, pairs: new Int32Array(pairs), maxDegree }
}

// Instances are uniformly scaled spheres with no parent transform. Use the
// analytic intersection instead of dispatching thousands of triangle tests.
class Beads extends THREE.InstancedMesh<THREE.IcosahedronGeometry, THREE.ShaderMaterial> {
  private sphere = new THREE.Sphere()
  private hit = new THREE.Vector3()

  override raycast(raycaster: THREE.Raycaster, hits: THREE.Intersection[]) {
    const matrices = this.instanceMatrix.array
    const { ray, near, far } = raycaster
    let closest = far
    let index = -1
    for (let i = 0; i < this.count; i++) {
      this.sphere.radius = matrices[i * 16]
      if (!this.sphere.radius) continue
      this.sphere.center.fromArray(matrices, i * 16 + 12)
      if (!ray.intersectSphere(this.sphere, this.hit)) continue
      const distance = ray.origin.distanceTo(this.hit)
      if (distance >= near && distance < closest) {
        closest = distance
        index = i
      }
    }
    if (index >= 0) {
      hits.push({ distance: closest, point: ray.at(closest, this.hit), object: this, instanceId: index })
    }
  }
}

export class Network extends THREE.Group {
  readonly nodes: GraphNode[]
  readonly graph: ReturnType<typeof indexGraph>
  readonly uniforms = animationUniforms()
  readonly beads: Beads
  readonly positions: Float32Array
  readonly phases: Float32Array
  readonly sizes: Float32Array
  readonly ranked: number[]

  private readonly sprite = haloTexture()
  private readonly halos = new THREE.Points(
    new THREE.BufferGeometry(),
    haloMaterial(this.uniforms, this.sprite),
  )
  private readonly links = new THREE.LineSegments(new THREE.BufferGeometry(), threadMaterial(this.uniforms))
  private readonly highlight = new THREE.LineSegments(
    new THREE.BufferGeometry(),
    threadMaterial(this.uniforms, true),
  )
  private readonly pulses = new THREE.Points(new THREE.BufferGeometry(), pulseMaterial(this.uniforms))
  private readonly neighbours: Uint8Array
  private readonly colors = new Map<Group, THREE.Color>()
  private readonly background = new THREE.Color()
  private readonly line = new THREE.Color()
  private focus: number | null = null

  constructor(data: GraphData) {
    super()
    this.nodes = data.nodes
    this.graph = indexGraph(data)
    const { pairs, maxDegree } = this.graph
    const n = this.nodes.length
    this.neighbours = new Uint8Array(n)
    this.ranked = this.nodes.map((_, i) => i).sort((a, b) => this.nodes[b].weight - this.nodes[a].weight)
    this.phases = Float32Array.from(this.nodes, (_, i) => (i * 2.399963) % (2 * Math.PI))
    this.positions = new Float32Array(n * 3)
    this.sizes = new Float32Array(n)

    const geometry = new THREE.IcosahedronGeometry(1, 2)
    geometry.setAttribute('phase', new THREE.InstancedBufferAttribute(this.phases, 1))
    this.beads = new Beads(geometry, beadMaterial(this.uniforms), n)
    this.beads.instanceMatrix.setUsage(THREE.DynamicDrawUsage)
    const colors = new Float32Array(n * 3)
    this.beads.instanceColor = new THREE.InstancedBufferAttribute(colors, 3).setUsage(THREE.DynamicDrawUsage)

    // Indexed lines, halos and the accent layer share a single position upload.
    const position = new THREE.BufferAttribute(this.positions, 3).setUsage(THREE.DynamicDrawUsage)
    const phase = new THREE.BufferAttribute(this.phases, 1)
    for (const layer of [this.links, this.halos, this.highlight]) {
      layer.geometry.setAttribute('position', position)
      layer.geometry.setAttribute('phase', phase)
    }
    this.halos.geometry.setAttribute('radius', new THREE.BufferAttribute(this.sizes, 1))
    this.halos.geometry.setAttribute('color', new THREE.BufferAttribute(colors, 3))
    this.links.geometry.setAttribute('color', attribute(n))
    this.links.geometry.setIndex(new THREE.BufferAttribute(new Uint32Array(pairs.length), 1))
    this.highlight.geometry.setIndex(new THREE.BufferAttribute(new Uint32Array(maxDegree * 2), 1))
    this.pulses.geometry.setAttribute('position', attribute(maxDegree))
    this.pulses.geometry.setAttribute('destination', attribute(maxDegree))
    this.pulses.geometry.setAttribute('phase', attribute(maxDegree, 1))
    this.pulses.geometry.setAttribute('endPhase', attribute(maxDegree, 1))
    this.add(this.beads, this.links, this.halos, this.highlight, this.pulses)
    this.children.forEach((layer, order) => {
      layer.frustumCulled = false
      layer.renderOrder = order
    })
  }

  setTheme(palette: Palette) {
    this.background.set(palette.background)
    this.line.set(palette.line)
    this.uniforms.accent.value.set(palette.accent)
    this.halos.visible = palette.dark
    this.highlight.material.color.set(palette.accent)
    this.links.material.opacity = palette.dark ? 0.28 : 0.4
    for (const group of Object.keys(palette.colors) as Group[]) {
      this.colors.set(group, new THREE.Color(palette.colors[group]))
    }
    this.updateColors()
  }

  setFilter(hidden: ReadonlySet<Group>) {
    const matrices = this.beads.instanceMatrix.array
    this.nodes.forEach(({ group, weight }, i) => {
      const size = hidden.has(group) ? 0 : 1.6 + Math.sqrt(Math.max(0, weight)) * 0.9
      this.sizes[i] = size
      matrices[i * 16] = matrices[i * 16 + 5] = matrices[i * 16 + 10] = size
    })
    this.beads.instanceMatrix.needsUpdate = true
    this.halos.geometry.attributes.radius.needsUpdate = true
    const { pairs } = this.graph
    const geometry = this.links.geometry
    const index = geometry.index!
    let count = 0
    for (let i = 0; i < pairs.length; i += 2) {
      if (!this.sizes[pairs[i]] || !this.sizes[pairs[i + 1]]) continue
      index.array[count++] = pairs[i]
      index.array[count++] = pairs[i + 1]
    }
    index.needsUpdate = true
    geometry.setDrawRange(0, count)
    this.setFocus(this.focus)
  }

  adjacent(index: number, visit: (other: number, edge: number) => void) {
    const { offsets, edges, pairs } = this.graph
    for (let i = offsets[index]; i < offsets[index + 1]; i++) {
      const endpoint = edges[i]
      const other = pairs[endpoint ^ 1]
      if (this.sizes[other]) visit(other, endpoint & ~1)
    }
  }

  setFocus(index: number | null) {
    this.focus = index !== null && this.sizes[index] ? index : null
    this.neighbours.fill(0)
    const indices = this.highlight.geometry.index!
    const pulse = this.pulses.geometry.attributes
    let count = 0
    if (this.focus !== null) {
      this.neighbours[this.focus] = 1
      this.adjacent(this.focus, (other, edge) => {
        this.neighbours[other] = 1
        const a = this.graph.pairs[edge]
        const b = this.graph.pairs[edge + 1]
        indices.array[2 * count] = a
        indices.array[2 * count + 1] = b
        pulse.phase.setX(count, this.phases[a])
        pulse.endPhase.setX(count, this.phases[b])
        count++
      })
    }
    indices.needsUpdate = true
    pulse.phase.needsUpdate = true
    pulse.endPhase.needsUpdate = true
    this.highlight.visible = this.pulses.visible = count > 0
    this.highlight.geometry.setDrawRange(0, count * 2)
    this.pulses.geometry.setDrawRange(0, count)
    this.updateEndpoints()
    this.updateColors()
  }

  private updateColors() {
    const lineColor = this.links.geometry.attributes.color
    const color = new THREE.Color()
    const line = this.line.clone().lerp(this.background, this.focus === null ? 0 : 0.87)
    this.nodes.forEach(({ group }, i) => {
      color.copy(this.colors.get(group)!)
      if (i === this.focus) color.copy(this.uniforms.accent.value)
      else if (this.focus !== null && !this.neighbours[i]) color.lerp(this.background, 0.96)
      this.beads.setColorAt(i, color)
      lineColor.setXYZ(i, line.r, line.g, line.b)
    })
    this.beads.instanceColor!.needsUpdate = true
    this.halos.geometry.attributes.color.needsUpdate = true
    lineColor.needsUpdate = true
  }

  private updateEndpoints() {
    if (!this.pulses.visible) return
    const endpoints = this.highlight.geometry.index!.array
    const { position, destination } = this.pulses.geometry.attributes
    for (let i = 0; i < this.pulses.geometry.drawRange.count; i++) {
      const a = endpoints[i * 2] * 3
      const b = endpoints[i * 2 + 1] * 3
      position.setXYZ(i, this.positions[a], this.positions[a + 1], this.positions[a + 2])
      destination.setXYZ(i, this.positions[b], this.positions[b + 1], this.positions[b + 2])
    }
    position.needsUpdate = true
    destination.needsUpdate = true
  }

  syncPositions() {
    const matrices = this.beads.instanceMatrix.array
    for (let i = 0; i < this.nodes.length; i++) {
      const offset = i * 16 + 12
      matrices[offset] = this.positions[3 * i]
      matrices[offset + 1] = this.positions[3 * i + 1]
      matrices[offset + 2] = this.positions[3 * i + 2]
    }
    this.beads.instanceMatrix.needsUpdate = true
    this.links.geometry.attributes.position.needsUpdate = true
    this.updateEndpoints()
  }

  dispose() {
    for (const layer of [this.beads, this.links, this.halos, this.highlight, this.pulses]) {
      layer.geometry.dispose()
      layer.material.dispose()
    }
    this.beads.dispose()
    this.sprite.dispose()
    this.removeFromParent()
  }
}

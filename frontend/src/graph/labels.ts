import * as THREE from 'three'
import type { Network } from './network'

export const labelLimit = 14

export class Labels {
  private elements: HTMLElement[]
  private indices: number[] = []
  private point = new THREE.Vector3()
  private boxes: { x: number; y: number; width: number }[] = []
  private widths: number[] = []

  constructor(layer: HTMLElement) {
    this.elements = Array.from(layer.children) as HTMLElement[]
  }

  assign(network: Network, selected: number | null) {
    const { nodes, ranked, sizes } = network
    if (selected !== null && sizes[selected]) {
      const nearby = new Set<number>()
      network.adjacent(selected, (other) => {
        if (other !== selected) nearby.add(other)
      })
      const strongest = Array.from(nearby).sort((a, b) => nodes[b].weight - nodes[a].weight)
      this.indices = [selected, ...strongest.slice(0, 8)]
    } else {
      this.indices = ranked.filter((index) => sizes[index]).slice(0, labelLimit)
    }
    this.elements.forEach((el, i) => {
      const index = this.indices[i]
      const text = nodes[index]?.label ?? ''
      el.textContent = text.length > 30 ? text.slice(0, 29) + '…' : text
      el.classList.toggle('is-selected', index === selected)
      el.style.opacity = '0'
      // Approximate text extents to keep projection free of layout reads.
      this.widths[i] = Math.min(200, el.textContent.length * 6.6 + 14)
    })
  }

  project(
    network: Network,
    camera: THREE.PerspectiveCamera,
    width: number,
    height: number,
    distance: number,
  ) {
    const { positions, phases, sizes, uniforms } = network
    const focal = camera.projectionMatrix.elements[5] * height * 0.5
    this.boxes.length = 0
    this.indices.forEach((index, i) => {
      const el = this.elements[i]
      const t = phases[index] + uniforms.time.value * 0.6
      const amount = uniforms.amplitude.value
      const point = this.point.fromArray(positions, index * 3)
      point.x += amount * Math.sin(t)
      point.y += amount * Math.sin(t + 2.1)
      point.z += amount * Math.sin(t + 4.2)
      point.applyMatrix4(camera.matrixWorldInverse)
      const depth = -point.z
      point.applyMatrix4(camera.projectionMatrix)
      const x = ((point.x + 1) * width) / 2
      const y = ((1 - point.y) * height) / 2 - (sizes[index] * focal) / depth - 6
      const w = this.widths[i]
      if (
        depth <= camera.near ||
        depth > camera.far ||
        x < 0 ||
        x > width ||
        y < 16 ||
        y > height ||
        this.boxes.some((box) => Math.abs(y - box.y) < 21 && Math.abs(x - box.x) < (w + box.width) / 2)
      ) {
        el.style.opacity = '0'
        return
      }
      const opacity = THREE.MathUtils.clamp(1.5 - (depth / distance) * 0.76, 0, 1)
      if (opacity > 0) this.boxes.push({ x, y, width: w })
      el.style.transform = `translate3d(${x}px,${y}px,0) translate(-50%,-100%)`
      el.style.opacity = opacity.toFixed(2)
    })
  }
}

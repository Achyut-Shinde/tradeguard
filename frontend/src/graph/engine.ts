import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import type { GraphData } from '../lib/api'
import type { LayoutFrame, LayoutRequest } from './layout.worker'
import { Labels } from './labels'
import { Network, type Group, type Palette } from './network'
import { GraphPointer } from './pointer'

interface Options {
  ambient?: boolean
  labels?: HTMLElement
  onHover?: (index: number | null) => void
  onPointer?: (x: number, y: number) => void
  onSelect?: (index: number | null) => void
  onError?: () => void
  onReady?: () => void
}

interface Flight {
  index: number | null
  elapsed: number
  from: THREE.Vector3
  target: THREE.Vector3
  direction: THREE.Vector3
}

function easeInOutCubic(t: number) {
  return t < 0.5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2
}

export class GraphEngine {
  private readonly renderer = new THREE.WebGLRenderer({
    antialias: true,
    powerPreference: 'high-performance',
    alpha: false,
  })
  private readonly scene = new THREE.Scene()
  private readonly camera = new THREE.PerspectiveCamera(45, 1, 0.5, 20000)
  private readonly fog = new THREE.FogExp2(new THREE.Color())
  private readonly controls?: OrbitControls
  private readonly pointer?: GraphPointer
  private readonly labels?: Labels
  private readonly resize: ResizeObserver
  private readonly options: Options
  private readonly events = new AbortController()
  private readonly reduced = matchMedia('(prefers-reduced-motion: reduce)')
  private readonly bounds = new THREE.Box3()
  private readonly center = new THREE.Vector3()
  private readonly measuredCenter = new THREE.Vector3()
  private readonly scratch = new THREE.Vector3()
  private readonly parallax = new THREE.Vector2()
  private readonly offset = new THREE.Vector2()
  private readonly container: HTMLElement

  private network?: Network
  private worker?: Worker
  private palette: Palette
  private hidden: ReadonlySet<Group> = new Set()
  private selected: number | null = null
  private hovered: number | null = null
  private flight?: Flight
  private tracking: number | null = null
  private width = 1
  private height = 1
  private radius = 100
  private distance = 300
  private angle = 0
  private lastTime = 0
  private idleUntil = 0
  private intro = 0
  private framing = true
  private paused = false
  private visible = true
  private dirty = true
  private layout?: Float32Array
  private settled = false
  private interpolating = false

  constructor(container: HTMLElement, palette: Palette, options: Options = {}) {
    this.container = container
    this.options = options
    this.palette = palette
    this.scene.fog = this.fog
    this.camera.position.z = this.distance
    const canvas = this.renderer.domElement
    canvas.style.display = 'block'
    container.prepend(canvas)
    if (options.labels) this.labels = new Labels(options.labels)
    const { signal } = this.events
    if (options.ambient) {
      window.addEventListener('pointermove', this.onParallax, { signal, passive: true })
    } else {
      const controls = new OrbitControls(this.camera, canvas)
      this.controls = controls
      controls.enableDamping = true
      controls.dampingFactor = 0.07
      controls.rotateSpeed = 0.6
      controls.zoomSpeed = 0.9
      controls.autoRotateSpeed = 0.4
      controls.minDistance = 12
      controls.maxDistance = 5000
      controls.addEventListener('start', this.interact)
      controls.addEventListener('end', this.onEnd)
      controls.addEventListener('change', this.invalidate)
      this.pointer = new GraphPointer(canvas, {
        camera: this.camera,
        controls,
        network: () => this.network,
        interact: this.interact,
        hover: this.hover,
        select: (index) => options.onSelect?.(index),
        pin: this.pin,
      })
    }
    this.setTheme(palette)
    this.resize = new ResizeObserver(this.size)
    this.resize.observe(container)
    this.size()
    document.addEventListener('visibilitychange', this.visibility, { signal })
    this.reduced.addEventListener('change', this.invalidate, { signal })
    this.visibility()
  }

  private size = () => {
    this.width = Math.max(1, this.container.clientWidth)
    this.height = Math.max(1, this.container.clientHeight)
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
    this.renderer.setSize(this.width, this.height)
    this.camera.aspect = this.width / this.height
    this.camera.updateProjectionMatrix()
    if (this.network) this.updateDistance()
    this.dirty = true
  }

  private invalidate = () => {
    this.dirty = true
  }

  private suspendLayout() {
    const freeze = this.paused && !!this.network?.visible
    this.post({ type: 'suspend', value: document.hidden || !this.visible || freeze })
  }

  private visibility = () => {
    const suspended = document.hidden || !this.visible
    this.lastTime = 0
    this.dirty = true
    this.suspendLayout()
    this.renderer.setAnimationLoop(suspended ? null : this.frame)
  }

  setVisible(value: boolean) {
    if (this.visible === value) return
    this.visible = value
    this.visibility()
  }

  setPaused(value: boolean) {
    this.paused = value
    this.suspendLayout()
    this.dirty = true
    if (!value) this.idleUntil = 0
  }

  setTheme(palette: Palette) {
    this.palette = palette
    this.scene.background = new THREE.Color(palette.background)
    this.fog.color.set(palette.background)
    this.network?.setTheme(palette)
    this.dirty = true
  }

  private post(message: LayoutRequest) {
    this.worker?.postMessage(message)
  }

  setData(data: GraphData) {
    this.pointer?.reset()
    this.worker?.terminate()
    this.network?.dispose()
    this.flight = undefined
    this.layout = undefined
    this.selected = this.tracking = null
    this.framing = true
    this.settled = false
    this.interpolating = false
    this.intro = 0
    this.center.setScalar(0)
    const network = new Network(data)
    this.network = network
    network.visible = false
    this.scene.add(network)
    network.setTheme(this.palette)
    network.setFilter(this.hidden)
    this.labels?.assign(network, null)
    this.radius = Math.max(12, 7 * Math.sqrt(data.nodes.length))
    this.updateDistance()
    this.dirty = true

    const worker = new Worker(new URL('./layout.worker.ts', import.meta.url), { type: 'module' })
    this.worker = worker
    worker.onmessage = ({ data }: MessageEvent<LayoutFrame>) => {
      if (this.worker !== worker) return
      this.layout = data.positions
      this.settled = data.type === 'done'
      this.interpolating = true
      this.dirty = true
    }
    worker.onerror = () => this.options.onError?.()
    this.post({
      type: 'init',
      nodes: data.nodes.map(({ id, weight }) => ({ id, weight })),
      links: network.graph.pairs,
    })
    this.suspendLayout()
  }

  setFilter(hidden: ReadonlySet<Group>) {
    this.hidden = hidden
    const network = this.network
    if (!network) return
    this.pointer?.reset()
    network.setFilter(hidden)
    this.labels?.assign(network, this.selected)
    this.dirty = true
  }

  setSelection(id: string | null) {
    const network = this.network
    if (!network) return
    const index = id === null ? null : (network.graph.ids.get(id) ?? null)
    if (index === this.selected) return
    this.selected = index
    if (index === null) {
      this.tracking = null
      if (this.flight?.index != null) this.flight = undefined
    }
    network.setFocus(this.hovered ?? index)
    this.labels?.assign(network, index)
    this.dirty = true
  }

  private hover = (index: number | null, x: number, y: number) => {
    if (index !== null) {
      this.options.onPointer?.(x, y)
      this.idleUntil = performance.now() + 5000
    }
    if (this.hovered === index) return
    this.hovered = index
    this.network?.setFocus(index ?? this.selected)
    this.options.onHover?.(index)
    this.dirty = true
  }

  private pin = (index: number, point: THREE.Vector3 | null) => {
    if (!this.network || !this.layout) return
    this.settled = false
    if (point) {
      const { x, y, z } = point
      point.toArray(this.layout, index * 3)
      point.toArray(this.network.positions, index * 3)
      this.network.syncPositions()
      this.post({ type: 'pin', index, x, y, z })
    } else {
      this.post({ type: 'unpin', index })
    }
    this.dirty = true
  }

  private onParallax = (event: PointerEvent) => {
    if (this.reduced.matches || !this.visible) return
    this.parallax.set(
      (event.clientX / window.innerWidth) * 2 - 1,
      1 - (event.clientY / window.innerHeight) * 2,
    )
  }

  private onEnd = () => {
    this.idleUntil = performance.now() + 5000
  }

  private interact = () => {
    this.onEnd()
    if (this.controls) this.controls.autoRotate = false
    this.flight = undefined
    this.tracking = null
    if (this.network?.visible) this.framing = false
    this.dirty = true
  }

  flyTo(id: string) {
    const index = this.network?.graph.ids.get(id)
    if (index !== undefined) this.startFlight(index)
  }

  fitAll() {
    if (this.network) this.startFlight(null)
  }

  private startFlight(index: number | null) {
    if (!this.controls) return
    this.pointer?.clearHover()
    this.interact()
    this.framing = false
    this.flight = {
      index,
      elapsed: 0,
      from: this.camera.position.clone(),
      target: this.controls.target.clone(),
      direction: this.camera.position.clone().sub(this.controls.target).normalize(),
    }
    if (index === null && this.network?.visible) this.measure(this.network)
  }

  private updateDistance() {
    const halfFov = THREE.MathUtils.degToRad(this.camera.fov / 2)
    const angle = Math.atan(Math.tan(halfFov) * Math.min(1, this.camera.aspect))
    this.distance = (this.radius * (this.options.ambient ? 0.86 : 1.08)) / Math.sin(angle)
    if (this.controls) this.controls.maxDistance = Math.max(1200, this.distance * 4)
    this.fog.density = ((this.options.ambient ? 0.001 : 0.00035) * 350) / this.radius
    if (this.network) {
      this.network.uniforms.pixelScale.value =
        (this.height * this.renderer.getPixelRatio()) / (2 * Math.tan(halfFov))
    }
  }

  private measure(network: Network, positions = network.positions, blend = 1) {
    const { sizes } = network
    this.bounds.makeEmpty()
    for (let i = 0; i < sizes.length; i++) {
      if (sizes[i]) this.bounds.expandByPoint(this.scratch.fromArray(positions, i * 3))
    }
    if (this.bounds.isEmpty()) return
    this.bounds.getCenter(this.measuredCenter)
    this.center.lerp(this.measuredCenter, blend)
    let radius = 14
    for (let i = 0; i < sizes.length; i++) {
      if (!sizes[i]) continue
      const point = this.scratch.fromArray(positions, i * 3)
      radius = Math.max(radius, this.measuredCenter.distanceTo(point) + sizes[i])
    }
    this.radius = THREE.MathUtils.lerp(this.radius, radius, blend)
    this.updateDistance()
  }

  private moveCamera(network: Network, dt: number, motion: boolean) {
    const controls = this.controls
    if (!controls) {
      if (motion) {
        this.angle += (dt * 0.25 * Math.PI) / 30
        this.offset.lerp(this.parallax, 1 - Math.exp(-dt * 3))
      }
      const angle = this.angle + this.offset.x * 0.04
      this.camera.position
        .set(Math.sin(angle), this.offset.y * 0.04, Math.cos(angle))
        .multiplyScalar(this.distance)
        .add(this.center)
      this.camera.lookAt(this.center)
      return
    }

    const flight = this.flight
    if (flight) {
      flight.elapsed += dt
      const t = this.reduced.matches ? 1 : easeInOutCubic(Math.min(1, flight.elapsed / 1.1))
      const { index } = flight
      const target = index === null ? this.center : this.scratch.fromArray(network.positions, index * 3)
      const distance =
        index === null ? this.distance : Math.min(this.distance, Math.max(125, network.sizes[index] * 10))
      controls.target.lerpVectors(flight.target, target, t)
      this.camera.position
        .copy(flight.direction)
        .multiplyScalar(distance)
        .add(target)
        .lerp(flight.from, 1 - t)
      if (t >= 1) {
        this.flight = undefined
        this.tracking = index
      }
    } else if (this.tracking !== null && this.interpolating && !this.paused) {
      const delta = this.scratch.fromArray(network.positions, this.tracking * 3).sub(controls.target)
      this.camera.position.add(delta)
      controls.target.add(delta)
    } else if (this.framing && this.intro <= 2.5) {
      const progress = 1 - (1 - this.intro / 2.5) ** 3
      controls.target.copy(this.center)
      this.camera.position.copy(this.center)
      this.camera.position.z += this.distance * (0.48 + 0.52 * progress)
    }
    controls.autoRotate =
      motion && !flight && !this.pointer?.active && this.intro >= 2.5 && performance.now() >= this.idleUntil
    if (controls.autoRotate && this.hovered !== null) this.pointer?.clearHover()
    if (controls.enabled) controls.update(dt)
  }

  private updateLayout(network: Network, dt: number, motion: boolean) {
    const layout = this.layout!
    const first = !network.visible
    network.visible = true
    this.intro = motion ? Math.min(2.5, this.intro + dt) : 2.5
    // Ease between worker snapshots. On a slow CPU one snapshot can span
    // many display frames. Finish the intro independently of the final tick.
    const expand = 1 - (1 - Math.min(1, this.intro / 1.8)) ** 3
    const blend = motion && !first ? 1 - Math.exp(-dt * 15) : 1
    const dragged = this.pointer?.dragged
    let moving = false
    const { positions } = network
    for (let i = 0; i < positions.length; i++) {
      if (dragged != null && Math.floor(i / 3) === dragged) continue
      const goal = layout[i] * expand
      const delta = goal - positions[i]
      if (Math.abs(delta) > 0.01 && blend < 1) {
        positions[i] += delta * blend
        moving = true
      } else positions[i] = goal
    }
    this.interpolating = moving || expand < 1
    network.syncPositions()
    if (first || this.framing || this.flight?.index === null) {
      this.measure(network, layout, first || !motion ? 1 : 1 - Math.exp(-dt * 5))
    }
  }

  projectLabels() {
    if (this.network) {
      this.labels?.project(this.network, this.camera, this.width, this.height, this.distance)
    }
  }

  private frame = (now: number) => {
    const dt = this.lastTime ? Math.min(0.1, (now - this.lastTime) / 1000) : 1 / 60
    this.lastTime = now
    const network = this.network
    if (!network || !this.layout) return
    const first = !network.visible
    const motion = !this.paused && !this.reduced.matches
    // A static first view (including decorative reduced-motion mode) only
    // needs the final snapshot. Pausing mid-layout preserves the current pose.
    if (!motion && !this.settled && !network.visible) return
    if ((!this.paused || !network.visible) && (this.interpolating || this.intro < 2.5)) {
      this.updateLayout(network, dt, motion)
      this.dirty = true
    }
    if (!this.dirty && !motion && !this.flight && !this.controls) return
    this.moveCamera(network, dt, motion)
    if (this.intro >= 2.5) this.framing = false
    this.camera.updateMatrixWorld()
    this.pointer?.flush()

    if (motion) {
      const { time, amplitude } = network.uniforms
      time.value += dt
      amplitude.value = THREE.MathUtils.damp(amplitude.value, this.settled ? 0.45 : 0, 4, dt)
    }
    // Damping invalidates through OrbitControls' change event. With motion
    // paused we can still pick and navigate without submitting idle GPU work.
    if (!this.dirty && !motion && !this.flight) return
    this.dirty = false
    this.projectLabels()
    this.renderer.render(this.scene, this.camera)
    if (first) this.options.onReady?.()
  }

  destroy() {
    this.renderer.setAnimationLoop(null)
    this.events.abort()
    this.resize.disconnect()
    this.pointer?.destroy()
    this.controls?.removeEventListener('start', this.interact)
    this.controls?.removeEventListener('end', this.onEnd)
    this.controls?.removeEventListener('change', this.invalidate)
    this.controls?.dispose()
    this.worker?.terminate()
    this.network?.dispose()
    this.renderer.dispose()
    this.renderer.domElement.remove()
  }
}
